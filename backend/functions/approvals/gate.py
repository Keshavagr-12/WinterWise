"""Step Functions ApprovalGateFunction (.waitForTaskToken server-side token store)."""

from __future__ import annotations

import hashlib
import time
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from backend.functions.audit.router import record_audit_event
from backend.shared.database import Repository, get_repository
from backend.shared.validation import utc_now_iso


def register_pending_approval(repo: Repository, event: dict[str, Any]) -> dict[str, Any]:
    """
    Persist server-side Step Functions taskToken securely without exposing it in public GETs.
    """
    tenant_id = event["tenantId"]
    campaign_id = event["campaignId"]
    plan_id = event["planId"]
    recovery_run_id = event["recoveryRunId"]
    disruption_id = event["disruptionId"]
    source_version = int(event["sourceVersion"])
    feasible_cands = list(event.get("feasibleCandidateIds", []))
    ttl_seconds = int(event.get("ttlSeconds", 3600))
    task_token = event["taskToken"]
    correlation_id = event.get("correlationId", f"corr-{uuid4().hex[:8]}")

    now_epoch = int(time.time())
    expires_epoch = now_epoch + ttl_seconds
    expires_iso = datetime.fromtimestamp(expires_epoch, tz=timezone.utc).isoformat()
    now_iso = utc_now_iso()
    approval_id = f"appr-{uuid4().hex[:10]}"
    token_hash = hashlib.sha256(task_token.encode("utf-8")).hexdigest()

    pk_plan = f"TENANT#{tenant_id}#CAMP#{campaign_id}#PLAN#{plan_id}"
    sk = f"APPR#{recovery_run_id}"

    item = {
        "PK": pk_plan,
        "SK": sk,
        "GSI1PK": f"TENANT#{tenant_id}#CAMP#{campaign_id}#APPR#PENDING",
        "GSI1SK": f"EXPIRES#{expires_iso}#RUN#{recovery_run_id}",
        "entityType": "APPROVAL_DECISION",
        "approvalId": approval_id,
        "recoveryRunId": recovery_run_id,
        "disruptionId": disruption_id,
        "planId": plan_id,
        "campaignId": campaign_id,
        "tenantId": tenant_id,
        "sourceVersion": source_version,
        "allowedCandidateIds": feasible_cands,
        "initiatorSub": event.get("initiatorSub") or event.get("actorSub") or "",
        "status": "PENDING",
        "taskToken": task_token,
        "tokenHash": token_hash,
        "approvalExpiresAtEpoch": expires_epoch,
        "expiresAt": expires_iso,
        "createdAt": now_iso,
        "correlationId": correlation_id,
    }
    repo.put_item(item)

    # Also store approvalId lookup pointer for POST /approvals/{id}/approve|reject
    repo.put_item(
        {
            "PK": f"TENANT#{tenant_id}#APPR_INDEX#{approval_id}",
            "SK": "REF",
            "approvalId": approval_id,
            "planPk": pk_plan,
            "planSk": sk,
            "campaignId": campaign_id,
            "planId": plan_id,
            "recoveryRunId": recovery_run_id,
            "expiresAtEpoch": expires_epoch + 86400,
        }
    )

    record_audit_event(
        repo,
        tenant_id=tenant_id,
        campaign_id=campaign_id,
        actor="SYSTEM",
        actor_role="StepFunctions",
        event_type="ApprovalRequested",
        stage="HUMAN_APPROVAL",
        correlation_id=correlation_id,
        after_ref=f"APPR#{approval_id}#PENDING",
        source_version=source_version,
        details={
            "planId": plan_id,
            "recoveryRunId": recovery_run_id,
            "approvalId": approval_id,
            "feasibleCandidateIds": feasible_cands,
            "expiresAt": expires_iso,
        },
    )
    return {
        "approvalId": approval_id,
        "status": "PENDING",
        "expiresAt": expires_iso,
    }


def lambda_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    """AWS Lambda handler invoked via lambda:invoke.waitForTaskToken."""
    repo = get_repository()
    return register_pending_approval(repo, event)
