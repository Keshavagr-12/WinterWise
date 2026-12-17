"""Append-only audit event writer and replay timeline query service."""

import time
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, Query, Request

from backend.shared.auth import AuthContext, Permission, require_permission
from backend.shared.database import Repository, get_repository
from backend.shared.errors import get_request_id, success_response
from backend.shared.security import authorize_campaign_access
from backend.shared.validation import redact_sensitive_fields, utc_now_iso

router = APIRouter(tags=["Audit"])


def build_audit_item(
    tenant_id: str,
    campaign_id: str,
    actor: str,
    actor_role: str,
    event_type: str,
    stage: str,
    correlation_id: str,
    before_ref: str | None = None,
    after_ref: str | None = None,
    source_version: int | None = None,
    result: str = "SUCCESS",
    details: dict[str, Any] | None = None,
    event_id: str | None = None,
) -> dict[str, Any]:
    """Construct an immutable append-only AuditEvent DynamoDB item."""
    epoch_ms = int(time.time() * 1000)
    eid = event_id or f"aud-{uuid4().hex[:10]}"
    sk = f"AUDIT#{epoch_ms:015d}#{stage}#{eid}"
    now = utc_now_iso()
    return {
        "PK": f"TENANT#{tenant_id}#CAMP#{campaign_id}",
        "SK": sk,
        "GSI1PK": f"TENANT#{tenant_id}#CAMP#{campaign_id}#TYPE#AUDIT",
        "GSI1SK": sk,
        "GSI2PK": f"TENANT#{tenant_id}#CORR#{correlation_id}",
        "GSI2SK": f"TS#{now}#{eid}",
        "entityType": "AUDIT_EVENT",
        "eventId": eid,
        "tenantId": tenant_id,
        "campaignId": campaign_id,
        "actor": actor,
        "actorRole": actor_role,
        "eventType": event_type,
        "stage": stage,
        "timestamp": now,
        "correlationId": correlation_id,
        "beforeRef": before_ref,
        "afterRef": after_ref,
        "sourceVersion": source_version,
        "result": result,
        "details": redact_sensitive_fields(details or {}),
    }


def record_audit_event(repo: Repository, **kwargs: Any) -> dict[str, Any]:
    """Persist an append-only audit event using conditional PutItem."""
    item = build_audit_item(**kwargs)
    return repo.put_item(
        item,
        condition_expression="attribute_not_exists(PK) AND attribute_not_exists(SK)",
    )


@router.get("/audit")
def list_audit_events(
    request: Request,
    campaignId: str = Query(min_length=2),
    planId: str | None = Query(default=None),
    mode: str = Query(default="audit"),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    ctx: AuthContext = Depends(require_permission(Permission.AUDIT_READ)),
    repo: Repository = Depends(get_repository),
):
    """Return chronological append-only audit history and replay metadata."""
    authorize_campaign_access(repo, ctx, campaignId)
    items, next_cursor = repo.query(
        pk_value=f"TENANT#{ctx.tenant_id}#CAMP#{campaignId}",
        sk_prefix="AUDIT#",
        limit=limit,
        cursor=cursor,
        scan_forward=True,
    )
    sanitized = [redact_sensitive_fields(it) for it in items]
    if planId:
        sanitized = [
            it
            for it in sanitized
            if it.get("details", {}).get("planId") in (None, planId)
            or planId in str(it.get("beforeRef") or "")
            or planId in str(it.get("afterRef") or "")
        ]

    payload: dict[str, Any] = {
        "campaignId": campaignId,
        "mode": mode,
        "events": sanitized,
        "nextCursor": next_cursor,
    }
    if mode == "replay":
        versions, _ = repo.query(
            pk_value=f"TENANT#{ctx.tenant_id}#CAMP#{campaignId}#PLAN#{planId}" if planId else "",
            sk_prefix="VER#",
        ) if planId else ([], None)
        payload["planVersions"] = [redact_sensitive_fields(v) for v in versions]

    return success_response(
        data=payload,
        message="Audit history retrieved",
        request_id=get_request_id(request),
    )


@router.get("/notifications")
def list_notifications(
    request: Request,
    campaignId: str = Query(min_length=2),
    ctx: AuthContext = Depends(require_permission(Permission.CAMPAIGN_READ)),
    repo: Repository = Depends(get_repository),
):
    """Return real persisted operational notifications (NOTIF# records; zero synthetic alerts)."""
    authorize_campaign_access(repo, ctx, campaignId)
    items, _ = repo.query(
        pk_value=f"TENANT#{ctx.tenant_id}#CAMP#{campaignId}",
        sk_prefix="NOTIF#",
        scan_forward=False,
    )
    sanitized = [redact_sensitive_fields(it) for it in items]
    return success_response(
        data={"items": sanitized},
        message="Operational notifications retrieved",
        request_id=get_request_id(request),
    )
