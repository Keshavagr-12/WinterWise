"""Atomic, idempotent PlanApplyFunction with Transactional Outbox & Audit."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from backend.functions.audit.outbox_relay import (
    ArtifactStore,
    flush_outbox_item,
    get_artifact_store,
)
from backend.functions.audit.router import build_audit_item
from backend.shared.database import (
    Repository,
    TransactionCanceledDomainError,
    TxOperation,
    get_repository,
)
from backend.shared.events import EventBus, get_event_bus
from backend.shared.idempotency import compute_application_id
from backend.shared.validation import utc_now_iso


class VersionConflictWorkflowError(RuntimeError):
    """Named error matching Step Functions Catch VersionConflict."""


class VerificationInvalidWorkflowError(RuntimeError):
    """Named error matching Step Functions Catch VerificationInvalid."""


def apply_approved_recovery(
    repo: Repository,
    store: ArtifactStore,
    event_bus: EventBus,
    event: dict[str, Any],
) -> dict[str, Any]:
    """
    Conditionally validate verification, approval, and plan version; atomically apply
    recovery plan v+1, append AuditEvent, and enqueue Transactional Outbox S3 write.
    """
    tid = event["tenantId"]
    cid = event["campaignId"]
    pid = event["planId"]
    disr_id = event["disruptionId"]
    run_id = event["recoveryRunId"]
    exp_ver = int(event["expectedSourceVersion"])
    cand_id = event["selectedCandidateId"]
    appr_id = event["approvalId"]
    coord_sub = event["coordinatorSub"]
    corr_id = event.get("correlationId", f"corr-{uuid4().hex[:8]}")

    app_id = compute_application_id(tid, pid, run_id, cand_id, exp_ver)
    idemp_pk = f"TENANT#{tid}#IDEMP#APPLY#{app_id}"
    existing = repo.get_item(idemp_pk, "REQ", consistent_read=True)
    if existing is not None and existing.get("status") == "APPLIED":
        return existing["appliedResult"]

    pk_plan = f"TENANT#{tid}#CAMP#{cid}#PLAN#{pid}"
    meta = repo.get_item(pk_plan, "META", consistent_read=True)
    cand = repo.get_item(pk_plan, f"REC#{run_id}#{cand_id}", consistent_read=True)
    verif = repo.get_item(pk_plan, f"VERIF#{run_id}#{cand_id}", consistent_read=True)
    appr = repo.get_item(pk_plan, f"APPR#{run_id}", consistent_read=True)

    verif_src_ver = int(verif.get("sourceVersion", verif.get("source_version", -1))) if verif else -1
    if verif is None or verif.get("status") not in {"VALID", "VALID_WITH_WARNINGS"}:
        raise VerificationInvalidWorkflowError("Independent verification failed or missing")
    if verif_src_ver != exp_ver:
        raise VersionConflictWorkflowError("Verification sourceVersion mismatch")
    if appr is None or appr.get("status") != "APPROVED":
        raise VersionConflictWorkflowError("Approval is not in APPROVED state")
    if appr.get("selectedCandidateId") != cand_id or appr.get("approvalId") != appr_id:
        raise VersionConflictWorkflowError("Approved candidate mismatch")
    if meta is None or int(meta.get("activeVersion", -1)) != exp_ver:
        raise VersionConflictWorkflowError("Plan activeVersion changed prior to apply")
    if cand is None:
        raise VerificationInvalidWorkflowError("Recovery candidate missing")

    next_ver = exp_ver + 1
    next_ver_sk = f"VER#v{next_ver:04d}"
    now = utc_now_iso()
    outbox_id = f"obx-{uuid4().hex[:8]}"
    s3_key = f"tenants/{tid}/campaigns/{cid}/plans/{pid}/versions/v{next_ver:04d}.json"

    new_ver_item = {
        "PK": pk_plan,
        "SK": next_ver_sk,
        "entityType": "PLAN_VERSION",
        "planId": pid,
        "campaignId": cid,
        "tenantId": tid,
        "version": next_ver,
        "previousVersion": exp_ver,
        "appliedFromRecoveryRunId": run_id,
        "appliedCandidateId": cand_id,
        "approvalId": appr_id,
        "approvedBy": coord_sub,
        "applicationId": app_id,
        "solverStatus": cand.get("status", "FEASIBLE"),
        "objectiveScore": cand.get("objectiveScore", 0.0),
        "assignments": cand.get("assignments", []),
        "metrics": cand.get("metrics", {}),
        "changes": cand.get("changes", []),
        "verification": verif,
        "createdAt": now,
    }

    audit_item = build_audit_item(
        tenant_id=tid,
        campaign_id=cid,
        actor=coord_sub,
        actor_role="Coordinator",
        event_type="PlanApplied",
        stage="APPLY_RECOVERY",
        correlation_id=corr_id,
        before_ref=f"PLAN#{pid}#v{exp_ver}",
        after_ref=f"PLAN#{pid}#v{next_ver}",
        source_version=next_ver,
        details={
            "planId": pid,
            "disruptionId": disr_id,
            "recoveryRunId": run_id,
            "selectedCandidateId": cand_id,
            "approvalId": appr_id,
            "applicationId": app_id,
        },
    )

    outbox_item = {
        "PK": f"TENANT#{tid}#CAMP#{cid}",
        "SK": f"OUTBOX#{now}#{outbox_id}",
        "GSI1PK": "OUTBOX_STATUS#PENDING",
        "GSI1SK": f"CREATED#{now}#TENANT#{tid}#{outbox_id}",
        "entityType": "OUTBOX",
        "outboxId": outbox_id,
        "tenantId": tid,
        "campaignId": cid,
        "planId": pid,
        "status": "PENDING",
        "s3Key": s3_key,
        "payload": {
            "planVersion": new_ver_item,
            "auditEvent": audit_item,
        },
        "attempts": 0,
        "createdAt": now,
    }

    applied_result = {
        "applicationId": app_id,
        "planId": pid,
        "previousVersion": exp_ver,
        "appliedVersion": next_ver,
        "selectedCandidateId": cand_id,
        "outboxId": outbox_id,
        "s3Key": s3_key,
        "appliedAt": now,
    }

    idemp_item = {
        "PK": idemp_pk,
        "SK": "REQ",
        "status": "APPLIED",
        "appliedResult": applied_result,
        "createdAt": now,
    }

    tx_ops = [
        TxOperation(
            op="ConditionCheck",
            pk=pk_plan,
            sk=f"VERIF#{run_id}#{cand_id}",
            condition=lambda cur: (
                cur is not None
                and cur.get("status") in {"VALID", "VALID_WITH_WARNINGS"}
                and int(cur.get("sourceVersion", cur.get("source_version", -1))) == exp_ver
            ),
            condition_expression="(#st = :v1 OR #st = :v2) AND sourceVersion = :expVer",
            expr_attr_names={"#st": "status"},
            expr_attr_values={":v1": "VALID", ":v2": "VALID_WITH_WARNINGS", ":expVer": exp_ver},
        ),
        TxOperation(
            op="ConditionCheck",
            pk=pk_plan,
            sk=f"APPR#{run_id}",
            condition=lambda cur: (
                cur is not None
                and cur.get("status") == "APPROVED"
                and cur.get("selectedCandidateId") == cand_id
                and int(cur.get("sourceVersion", -1)) == exp_ver
            ),
            condition_expression="#st = :appr AND selectedCandidateId = :cid AND sourceVersion = :expVer",
            expr_attr_names={"#st": "status"},
            expr_attr_values={":appr": "APPROVED", ":cid": cand_id, ":expVer": exp_ver},
        ),
        TxOperation(
            op="Put",
            pk=idemp_pk,
            sk="REQ",
            item=idemp_item,
            condition_expression="attribute_not_exists(PK)",
        ),
        TxOperation(
            op="Update",
            pk=pk_plan,
            sk="META",
            updates={
                "activeVersion": next_ver,
                "status": "ACTIVE",
                "metrics": cand.get("metrics", {}),
                "lastApplicationId": app_id,
                "updatedAt": now,
            },
            condition=lambda cur: cur is not None and int(cur.get("activeVersion", -1)) == exp_ver,
            condition_expression="activeVersion = :expVer",
            expr_attr_values={":expVer": exp_ver},
        ),
        TxOperation(
            op="Put",
            pk=pk_plan,
            sk=next_ver_sk,
            item=new_ver_item,
            condition_expression="attribute_not_exists(PK)",
        ),
        TxOperation(
            op="Put",
            pk=audit_item["PK"],
            sk=audit_item["SK"],
            item=audit_item,
            condition_expression="attribute_not_exists(PK)",
        ),
        TxOperation(
            op="Put",
            pk=outbox_item["PK"],
            sk=outbox_item["SK"],
            item=outbox_item,
            condition_expression="attribute_not_exists(PK)",
        ),
    ]

    try:
        repo.transact_write(tx_ops)
    except TransactionCanceledDomainError as exc:
        raced = repo.get_item(idemp_pk, "REQ", consistent_read=True)
        if raced is not None and raced.get("status") == "APPLIED":
            return raced["appliedResult"]
        raise VersionConflictWorkflowError(f"Transaction canceled: {exc.reasons}") from exc

    # Best-effort immediate S3 flush; if this fails, OutboxRelay recovers safely from PENDING
    try:
        flush_outbox_item(repo, store, outbox_item)
    except Exception:
        pass

    event_bus.publish(
        source="winterwise.plan",
        detail_type="PlanApplied",
        detail={
            "tenantId": tid,
            "campaignId": cid,
            "planId": pid,
            "appliedVersion": next_ver,
            "applicationId": app_id,
            "correlationId": corr_id,
        },
    )
    return applied_result


def lambda_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    repo = get_repository()
    store = get_artifact_store()
    bus = get_event_bus()
    return apply_approved_recovery(repo, store, bus, event)
