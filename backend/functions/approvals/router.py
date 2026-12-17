"""Human approval & rejection callback endpoints (Coordinator only)."""

from __future__ import annotations

import json
import time
from typing import Any

from fastapi import APIRouter, Depends, Request

from backend.functions.recovery.workflow_runner import resume_local_after_approval
from backend.shared.auth import AuthContext, Permission, require_permission
from backend.shared.config import get_settings
from backend.shared.database import ConditionalCheckFailedError, Repository, get_repository
from backend.shared.errors import (
    ConflictError,
    GoneError,
    NotFoundError,
    ValidationDomainError,
    get_request_id,
    success_response,
)
from backend.shared.security import authorize_campaign_access, enforce_separation_of_duties
from backend.shared.validation import (
    ApprovalApproveRequest,
    ApprovalRejectRequest,
    redact_sensitive_fields,
    utc_now_iso,
)

router = APIRouter(tags=["Approvals"])


def _lookup_approval(
    repo: Repository, tenant_id: str, approval_id: str, campaign_id: str, plan_id: str
) -> tuple[str, str, dict[str, Any]]:
    idx = repo.get_item(f"TENANT#{tenant_id}#APPR_INDEX#{approval_id}", "REF", consistent_read=True)
    if idx is not None:
        if idx.get("campaignId") != campaign_id or idx.get("planId") != plan_id:
            raise NotFoundError(f"Approval '{approval_id}' not found in campaign/plan")
        item = repo.get_item(idx["planPk"], idx["planSk"], consistent_read=True)
        if item is not None:
            return idx["planPk"], idx["planSk"], item

    pk_plan = f"TENANT#{tenant_id}#CAMP#{campaign_id}#PLAN#{plan_id}"
    apprs, _ = repo.query(pk_plan, sk_prefix="APPR#")
    for a in apprs:
        if a.get("approvalId") == approval_id:
            return pk_plan, a["SK"], a
    raise NotFoundError(f"Approval '{approval_id}' not found")


def _send_sfn_callback(task_token: str, decision: str, output_payload: dict[str, Any]) -> None:
    cfg = get_settings()
    if cfg.winterwise_env == "aws":
        import boto3
        from botocore.exceptions import ClientError

        sfn = boto3.client("stepfunctions", region_name=cfg.aws_region)
        try:
            if decision == "APPROVE":
                sfn.send_task_success(
                    taskToken=task_token,
                    output=json.dumps(output_payload),
                )
            else:
                sfn.send_task_failure(
                    taskToken=task_token,
                    error="HumanRejected",
                    cause=output_payload.get("comment", "Coordinator rejected recovery"),
                )
        except ClientError as exc:
            code = exc.response["Error"]["Code"]
            if code in {"TaskTimedOut", "TaskDoesNotExist", "InvalidToken"}:
                raise GoneError("Approval task token expired or no longer active") from exc
            raise


@router.post("/approvals/{approval_id}/approve")
def approve_recovery(
    request: Request,
    approval_id: str,
    payload: ApprovalApproveRequest,
    ctx: AuthContext = Depends(require_permission(Permission.RECOVERY_APPROVE)),
    repo: Repository = Depends(get_repository),
):
    """Approve a verified recovery candidate atomically and trigger Step Functions resume."""
    campaign = authorize_campaign_access(repo, ctx, payload.campaign_id)
    req_id = get_request_id(request)
    pk_plan, sk, appr = _lookup_approval(
        repo, ctx.tenant_id, approval_id, payload.campaign_id, payload.plan_id
    )
    enforce_separation_of_duties(
        ctx,
        initiator_sub=appr.get("initiatorSub"),
        settings=get_settings(),
        campaign=campaign,
    )

    now_epoch = int(time.time())
    if int(appr.get("approvalExpiresAtEpoch", 0)) <= now_epoch:
        repo.update_item(pk_plan, sk, updates={"status": "EXPIRED"})
        raise GoneError("Approval window expired; regenerate recovery options", code="APPROVAL_EXPIRED")

    if payload.selected_candidate_id not in appr.get("allowedCandidateIds", []):
        raise ValidationDomainError(
            f"Candidate '{payload.selected_candidate_id}' is not verified/eligible for approval",
            code="INVALID_CANDIDATE",
        )

    # Confirm candidate verification certificate is VALID or VALID_WITH_WARNINGS
    verif = repo.get_item(
        pk_plan, f"VERIF#{appr['recoveryRunId']}#{payload.selected_candidate_id}", consistent_read=True
    )
    if verif is None or verif.get("status") not in {"VALID", "VALID_WITH_WARNINGS"}:
        raise ValidationDomainError("Cannot approve unverified or INVALID candidate", code="VERIFICATION_FAILED")

    now_iso = utc_now_iso()
    try:
        updated_appr = repo.update_item(
            pk=pk_plan,
            sk=sk,
            updates={
                "status": "APPROVED",
                "selectedCandidateId": payload.selected_candidate_id,
                "coordinatorSub": ctx.sub,
                "comment": payload.comment,
                "consumedAt": now_iso,
                "decidedAt": now_iso,
                "GSI1PK": f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}#APPR#APPROVED",
            },
            condition_fn=lambda cur: (
                cur is not None
                and cur.get("status") == "PENDING"
                and cur.get("consumedAt") is None
                and int(cur.get("approvalExpiresAtEpoch", 0)) > now_epoch
            ),
            condition_expression=(
                "#st = :pending AND attribute_not_exists(consumedAt) AND approvalExpiresAtEpoch > :now"
            ),
            expr_attr_names={"#st": "status"},
            expr_attr_values={":pending": "PENDING", ":now": now_epoch},
        )
    except ConditionalCheckFailedError as exc:
        raise ConflictError("Approval already consumed or no longer pending", code="DUPLICATE_APPROVAL") from exc

    callback_payload = {
        "approvalId": approval_id,
        "selectedCandidateId": payload.selected_candidate_id,
        "coordinatorSub": ctx.sub,
        "decidedAt": now_iso,
    }
    task_token = appr["taskToken"]
    _send_sfn_callback(task_token, "APPROVE", callback_payload)
    wf_state = resume_local_after_approval(repo, task_token, "APPROVE", callback_payload)

    return success_response(
        data={
            "approval": redact_sensitive_fields(updated_appr),
            "workflow": {
                "status": wf_state.get("status"),
                "currentStep": wf_state.get("currentStep"),
                "revalidationAttempt": wf_state.get("revalidationAttempt"),
                "applied": wf_state.get("applied"),
                "revalidation": wf_state.get("revalidation"),
            },
        },
        message="Recovery approved and workflow resumed",
        request_id=req_id,
    )


@router.post("/approvals/{approval_id}/reject")
def reject_recovery(
    request: Request,
    approval_id: str,
    payload: ApprovalRejectRequest,
    ctx: AuthContext = Depends(require_permission(Permission.RECOVERY_APPROVE)),
    repo: Repository = Depends(get_repository),
):
    """Reject recovery options atomically with rationale; zero operational state mutation."""
    authorize_campaign_access(repo, ctx, payload.campaign_id)
    req_id = get_request_id(request)
    pk_plan, sk, appr = _lookup_approval(
        repo, ctx.tenant_id, approval_id, payload.campaign_id, payload.plan_id
    )

    now_epoch = int(time.time())
    if int(appr.get("approvalExpiresAtEpoch", 0)) <= now_epoch:
        repo.update_item(pk_plan, sk, updates={"status": "EXPIRED"})
        raise GoneError("Approval window already expired", code="APPROVAL_EXPIRED")

    now_iso = utc_now_iso()
    try:
        updated_appr = repo.update_item(
            pk=pk_plan,
            sk=sk,
            updates={
                "status": "REJECTED",
                "coordinatorSub": ctx.sub,
                "comment": payload.comment,
                "consumedAt": now_iso,
                "decidedAt": now_iso,
                "GSI1PK": f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}#APPR#REJECTED",
            },
            condition_fn=lambda cur: (
                cur is not None
                and cur.get("status") == "PENDING"
                and cur.get("consumedAt") is None
            ),
            condition_expression="#st = :pending AND attribute_not_exists(consumedAt)",
            expr_attr_names={"#st": "status"},
            expr_attr_values={":pending": "PENDING"},
        )
    except ConditionalCheckFailedError as exc:
        raise ConflictError("Approval already consumed or no longer pending", code="DUPLICATE_APPROVAL") from exc

    callback_payload = {
        "approvalId": approval_id,
        "coordinatorSub": ctx.sub,
        "comment": payload.comment,
        "decidedAt": now_iso,
    }
    task_token = appr["taskToken"]
    _send_sfn_callback(task_token, "REJECT", callback_payload)
    wf_state = resume_local_after_approval(repo, task_token, "REJECT", callback_payload)

    return success_response(
        data={
            "approval": redact_sensitive_fields(updated_appr),
            "mutatedOperationalState": False,
            "workflowStatus": wf_state.get("status"),
        },
        message="Recovery rejected; operational state preserved",
        request_id=req_id,
    )
