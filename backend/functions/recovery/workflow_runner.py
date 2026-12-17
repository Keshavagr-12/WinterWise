"""Recovery Workflow runner supporting local Step Functions execution & AWS SFN start."""

from __future__ import annotations

import threading
from typing import Any
from uuid import uuid4

from backend.functions.approvals.gate import register_pending_approval
from backend.functions.approvals.revalidate import revalidate_before_apply
from backend.functions.audit.outbox_relay import get_artifact_store
from backend.functions.audit.outbox_relay import lambda_handler as outbox_handler
from backend.functions.audit.router import record_audit_event
from backend.functions.impact.handler import run_ripple_analysis_task
from backend.functions.notifications.handler import (
    get_notification_publisher,
    send_idempotent_notification,
)
from backend.functions.planning.load_state import load_operational_state
from backend.functions.planning.problem_builder import build_problem_from_records
from backend.functions.recovery.apply import (
    VerificationInvalidWorkflowError,
    VersionConflictWorkflowError,
    apply_approved_recovery,
)
from backend.shared.config import get_settings
from backend.shared.database import Repository
from backend.shared.events import get_event_bus
from backend.shared.validation import utc_now_iso
from optimizer.models.domain import DeliveryAssignment
from optimizer.recovery_engine.engine import generate_recovery_candidates
from optimizer.scenario_engine.simulator import apply_disruption_to_records_copy
from optimizer.verifier.verifier import verify_plan_independently

_LOCAL_EXECUTIONS_LOCK = threading.RLock()
_LOCAL_EXECUTIONS: dict[str, dict[str, Any]] = {}


def reset_local_executions() -> None:
    with _LOCAL_EXECUTIONS_LOCK:
        _LOCAL_EXECUTIONS.clear()


def get_local_execution(execution_arn: str) -> dict[str, Any] | None:
    with _LOCAL_EXECUTIONS_LOCK:
        return _LOCAL_EXECUTIONS.get(execution_arn)


def _run_recovery_step(repo: Repository, state: dict[str, Any]) -> dict[str, Any]:
    tid = state["tenantId"]
    cid = state["campaignId"]
    pid = state["planId"]
    disr_id = state["disruptionId"]
    op_state = state["operationalState"]
    src_ver = int(op_state["sourceVersion"])
    disruption = op_state["disruption"]

    sim_records, slot_delays = apply_disruption_to_records_copy(
        records=op_state["records"],
        disruption=disruption,
    )
    problem = build_problem_from_records(
        campaign_id=cid,
        records=sim_records,
        source_version=src_ver,
        strict_demand=False,
        slot_delays=slot_delays,
    )
    baseline = [DeliveryAssignment(**a) for a in op_state["assignments"]]
    rec_out = generate_recovery_candidates(
        problem=problem,
        source_plan_id=pid,
        baseline_assignments=baseline,
        disruption_summary=f"{disruption.get('eventType')} on {disruption.get('affectedEntityId')}",
    )

    pk_plan = f"TENANT#{tid}#CAMP#{cid}#PLAN#{pid}"
    cand_ids: list[str] = []
    for cand in rec_out.candidates:
        cand_ids.append(cand.candidate_id)
        repo.put_item(
            {
                "PK": pk_plan,
                "SK": f"REC#{rec_out.recovery_run_id}#{cand.candidate_id}",
                "entityType": "RECOVERY_CANDIDATE",
                "tenantId": tid,
                "campaignId": cid,
                "planId": pid,
                "disruptionId": disr_id,
                **cand.model_dump(),
                "createdAt": utc_now_iso(),
            }
        )

    return {
        "recoveryRunId": rec_out.recovery_run_id,
        "candidateIds": cand_ids,
        "status": rec_out.status,
        "infeasibilityDiagnostics": (
            rec_out.infeasibility_diagnostics.model_dump()
            if rec_out.infeasibility_diagnostics
            else None
        ),
        "_simProblem": problem.model_dump(),
    }


def _run_verifier_step(
    repo: Repository,
    state: dict[str, Any],
) -> dict[str, Any]:
    tid = state["tenantId"]
    cid = state["campaignId"]
    pid = state["planId"]
    run_id = state["recovery"]["recoveryRunId"]
    cand_ids = state["recovery"]["candidateIds"]
    pk_plan = f"TENANT#{tid}#CAMP#{cid}#PLAN#{pid}"

    from optimizer.models.domain import OptimizationProblem

    problem = OptimizationProblem(**state["recovery"]["_simProblem"])
    feasible_ids: list[str] = []
    reports: dict[str, Any] = {}
    for cand_id in cand_ids:
        cand_item = repo.get_item(pk_plan, f"REC#{run_id}#{cand_id}", consistent_read=True)
        if not cand_item:
            continue
        assignments = [DeliveryAssignment(**a) for a in cand_item.get("assignments", [])]
        proxy = type(
            "CandProxy",
            (),
            {"candidate_id": cand_id, "status": cand_item.get("status", "FEASIBLE"), "assignments": assignments},
        )()
        report = verify_plan_independently(problem, proxy, strict_deadlines=False)  # type: ignore[arg-type]
        rep_dict = report.model_dump()
        reports[cand_id] = rep_dict
        repo.put_item(
            {
                "PK": pk_plan,
                "SK": f"VERIF#{run_id}#{cand_id}",
                "entityType": "VERIFICATION_REPORT",
                "tenantId": tid,
                "campaignId": cid,
                "planId": pid,
                "recoveryRunId": run_id,
                **rep_dict,
            }
        )
        if report.status in {"VALID", "VALID_WITH_WARNINGS"}:
            feasible_ids.append(cand_id)

    return {
        "feasibleCount": len(feasible_ids),
        "feasibleCandidateIds": feasible_ids,
        "reports": reports,
    }


def _advance_from_load_state(
    repo: Repository,
    exec_arn: str,
    ctx_state: dict[str, Any],
) -> dict[str, Any]:
    """Execute States 4 -> 8/9 (pause at HumanApprovalTask or Escalate if infeasible)."""
    ctx_state["currentStep"] = "LoadOperationalState"
    ctx_state["operationalState"] = load_operational_state(repo, ctx_state)

    ctx_state["currentStep"] = "AnalyzeRippleImpact"
    ctx_state["ripple"] = run_ripple_analysis_task(repo, ctx_state)

    ctx_state["currentStep"] = "GenerateRecoveryOptions"
    ctx_state["recovery"] = _run_recovery_step(repo, ctx_state)

    ctx_state["currentStep"] = "IndependentVerification"
    ctx_state["verification"] = _run_verifier_step(repo, ctx_state)

    if ctx_state["verification"]["feasibleCount"] <= 0:
        ctx_state["currentStep"] = "EscalateToCoordinator"
        send_idempotent_notification(
            repo=repo,
            publisher=get_notification_publisher(),
            tenant_id=ctx_state["tenantId"],
            campaign_id=ctx_state["campaignId"],
            plan_id=ctx_state["planId"],
            notification_type="RECOVERY_INFEASIBLE_ESCALATION",
            target_version=ctx_state["operationalState"]["sourceVersion"],
            correlation_id=ctx_state["correlationId"],
            payload={
                "diagnostics": ctx_state["recovery"]["infeasibilityDiagnostics"],
                "disruptionId": ctx_state["disruptionId"],
            },
        )
        record_audit_event(
            repo,
            tenant_id=ctx_state["tenantId"],
            campaign_id=ctx_state["campaignId"],
            actor="SYSTEM",
            actor_role="StepFunctions",
            event_type="RecoveryEscalatedInfeasible",
            stage="ESCALATION",
            correlation_id=ctx_state["correlationId"],
            source_version=ctx_state["operationalState"]["sourceVersion"],
            result="ESCALATED",
            details={
                "planId": ctx_state["planId"],
                "diagnostics": ctx_state["recovery"]["infeasibilityDiagnostics"],
            },
        )
        ctx_state["status"] = "ESCALATED_INFEASIBLE"
        with _LOCAL_EXECUTIONS_LOCK:
            _LOCAL_EXECUTIONS[exec_arn] = ctx_state
        return ctx_state

    # Step 9: HumanApprovalTask (.waitForTaskToken)
    task_token = f"local-tok-{uuid4().hex}"
    ctx_state["currentStep"] = "HumanApprovalTask"
    gate_res = register_pending_approval(
        repo,
        {
            "tenantId": ctx_state["tenantId"],
            "campaignId": ctx_state["campaignId"],
            "planId": ctx_state["planId"],
            "disruptionId": ctx_state["disruptionId"],
            "recoveryRunId": ctx_state["recovery"]["recoveryRunId"],
            "sourceVersion": ctx_state["operationalState"]["sourceVersion"],
            "feasibleCandidateIds": ctx_state["verification"]["feasibleCandidateIds"],
            "ttlSeconds": 3600,
            "correlationId": ctx_state["correlationId"],
            "initiatorSub": ctx_state.get("initiatorSub", ""),
            "taskToken": task_token,
        },
    )
    ctx_state["taskToken"] = task_token
    ctx_state["approvalId"] = gate_res["approvalId"]
    ctx_state["recoveryRunId"] = ctx_state["recovery"]["recoveryRunId"]
    ctx_state["status"] = "AWAITING_APPROVAL"
    with _LOCAL_EXECUTIONS_LOCK:
        _LOCAL_EXECUTIONS[exec_arn] = ctx_state
    return ctx_state


def start_recovery_workflow(
    repo: Repository,
    tenant_id: str,
    campaign_id: str,
    plan_id: str,
    disruption_id: str,
    correlation_id: str,
    initiator_sub: str = "",
) -> dict[str, Any]:
    """Start Step Functions workflow (AWS StartExecution in aws mode, local state machine in local mode)."""
    settings = get_settings()
    if settings.winterwise_env == "aws" and settings.recovery_sm_arn:
        import json

        import boto3

        sfn = boto3.client("stepfunctions", region_name=settings.aws_region)
        resp = sfn.start_execution(
            stateMachineArn=settings.recovery_sm_arn,
            input=json.dumps(
                {
                    "tenantId": tenant_id,
                    "campaignId": campaign_id,
                    "planId": plan_id,
                    "disruptionId": disruption_id,
                    "correlationId": correlation_id,
                    "initiatorSub": initiator_sub,
                }
            ),
        )
        return {"executionArn": resp["executionArn"], "status": "RUNNING"}

    exec_arn = f"arn:aws:states:local:execution:winterwise:{uuid4().hex[:12]}"
    ctx_state = {
        "executionArn": exec_arn,
        "tenantId": tenant_id,
        "campaignId": campaign_id,
        "planId": plan_id,
        "disruptionId": disruption_id,
        "correlationId": correlation_id,
        "initiatorSub": initiator_sub,
        "revalidationAttempt": 0,
        "status": "RUNNING",
    }
    return _advance_from_load_state(repo, exec_arn, ctx_state)


def resume_local_after_approval(
    repo: Repository,
    task_token: str,
    decision: str,
    approval_payload: dict[str, Any],
) -> dict[str, Any]:
    """Resume local Step Functions execution after SendTaskSuccess or SendTaskFailure."""
    with _LOCAL_EXECUTIONS_LOCK:
        exec_state = next(
            (v for v in _LOCAL_EXECUTIONS.values() if v.get("taskToken") == task_token),
            None,
        )
    if exec_state is None:
        return {"status": "RESUMED_EXTERNALLY"}

    exec_arn = exec_state["executionArn"]
    if decision == "REJECT":
        exec_state["currentStep"] = "RecordRejection"
        record_audit_event(
            repo,
            tenant_id=exec_state["tenantId"],
            campaign_id=exec_state["campaignId"],
            actor=approval_payload.get("coordinatorSub", "coordinator"),
            actor_role="Coordinator",
            event_type="RecoveryRejected",
            stage="HUMAN_APPROVAL",
            correlation_id=exec_state["correlationId"],
            source_version=exec_state["operationalState"]["sourceVersion"],
            result="REJECTED",
            details={
                "planId": exec_state["planId"],
                "approvalId": approval_payload.get("approvalId"),
                "comment": approval_payload.get("comment", ""),
            },
        )
        exec_state["status"] = "REJECTED"
        with _LOCAL_EXECUTIONS_LOCK:
            _LOCAL_EXECUTIONS[exec_arn] = exec_state
        return exec_state

    # Step 10: RevalidateStateVersion
    exec_state["approval"] = approval_payload
    exec_state["currentStep"] = "RevalidateStateVersion"
    reval = revalidate_before_apply(
        repo,
        {
            "tenantId": exec_state["tenantId"],
            "campaignId": exec_state["campaignId"],
            "planId": exec_state["planId"],
            "capturedSourceVersion": exec_state["operationalState"]["sourceVersion"],
            "selectedCandidateId": approval_payload["selectedCandidateId"],
            "approvalId": approval_payload["approvalId"],
            "recoveryRunId": exec_state["recoveryRunId"],
        },
    )
    exec_state["revalidation"] = reval

    if not reval["isValid"]:
        return _handle_stale_budget(repo, exec_arn, exec_state)

    # Step 12: ApplyRecovery
    exec_state["currentStep"] = "ApplyRecovery"
    try:
        applied = apply_approved_recovery(
            repo=repo,
            store=get_artifact_store(),
            event_bus=get_event_bus(),
            event={
                "tenantId": exec_state["tenantId"],
                "campaignId": exec_state["campaignId"],
                "planId": exec_state["planId"],
                "disruptionId": exec_state["disruptionId"],
                "recoveryRunId": exec_state["recoveryRunId"],
                "expectedSourceVersion": exec_state["operationalState"]["sourceVersion"],
                "selectedCandidateId": approval_payload["selectedCandidateId"],
                "approvalId": approval_payload["approvalId"],
                "coordinatorSub": approval_payload["coordinatorSub"],
                "correlationId": exec_state["correlationId"],
            },
        )
    except (VersionConflictWorkflowError, VerificationInvalidWorkflowError) as exc:
        exec_state["revalidation"] = {"isValid": False, "reasons": [str(exc)]}
        return _handle_stale_budget(repo, exec_arn, exec_state)

    exec_state["applied"] = applied
    exec_state["currentStep"] = "UpdateAuditAndReplay"
    outbox_handler(
        {
            "mode": "FLUSH_SINGLE_PLAN",
            "tenantId": exec_state["tenantId"],
            "campaignId": exec_state["campaignId"],
            "planId": exec_state["planId"],
            "outboxId": applied["outboxId"],
        }
    )

    exec_state["currentStep"] = "NotifyStakeholders"
    notif = send_idempotent_notification(
        repo=repo,
        publisher=get_notification_publisher(),
        tenant_id=exec_state["tenantId"],
        campaign_id=exec_state["campaignId"],
        plan_id=exec_state["planId"],
        notification_type="PLAN_APPLIED",
        target_version=applied["appliedVersion"],
        correlation_id=exec_state["correlationId"],
        payload=applied,
    )
    exec_state["notification"] = notif
    exec_state["status"] = "SUCCEEDED"
    with _LOCAL_EXECUTIONS_LOCK:
        _LOCAL_EXECUTIONS[exec_arn] = exec_state
    return exec_state


def _handle_stale_budget(
    repo: Repository,
    exec_arn: str,
    exec_state: dict[str, Any],
) -> dict[str, Any]:
    """Centralized CheckRevalidationBudget (< 3) enforcing bounded stale-state regeneration."""
    if int(exec_state.get("revalidationAttempt", 0)) < 3:
        exec_state["revalidationAttempt"] = int(exec_state.get("revalidationAttempt", 0)) + 1
        exec_state["currentStep"] = "IncrementRevalidationAttempt"
        record_audit_event(
            repo,
            tenant_id=exec_state["tenantId"],
            campaign_id=exec_state["campaignId"],
            actor="SYSTEM",
            actor_role="StepFunctions",
            event_type="StaleStateRegenerationTriggered",
            stage="REVALIDATION",
            correlation_id=exec_state["correlationId"],
            source_version=exec_state["operationalState"]["sourceVersion"],
            result="REGENERATING",
            details={
                "planId": exec_state["planId"],
                "attempt": exec_state["revalidationAttempt"],
                "reasons": exec_state.get("revalidation", {}).get("reasons", []),
            },
        )
        return _advance_from_load_state(repo, exec_arn, exec_state)

    exec_state["currentStep"] = "EscalateStaleLimitReached"
    send_idempotent_notification(
        repo=repo,
        publisher=get_notification_publisher(),
        tenant_id=exec_state["tenantId"],
        campaign_id=exec_state["campaignId"],
        plan_id=exec_state["planId"],
        notification_type="STALE_STATE_ESCALATION",
        target_version=exec_state["revalidationAttempt"],
        correlation_id=exec_state["correlationId"],
        payload={
            "planId": exec_state["planId"],
            "revalidationAttempt": exec_state["revalidationAttempt"],
            "reasons": exec_state.get("revalidation", {}).get("reasons", []),
        },
    )
    exec_state["status"] = "ESCALATED_STALE_LIMIT"
    with _LOCAL_EXECUTIONS_LOCK:
        _LOCAL_EXECUTIONS[exec_arn] = exec_state
    return exec_state
