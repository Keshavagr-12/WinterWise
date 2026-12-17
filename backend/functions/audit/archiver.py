"""AuditArchiverFunction: EventBridge append-only audit archiver & S3 snapshot writer."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from backend.functions.audit.outbox_relay import get_artifact_store
from backend.functions.audit.router import record_audit_event
from backend.shared.database import get_repository
from backend.shared.validation import redact_sensitive_fields


def lambda_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    """Handle EventBridge winterwise.* events or Step Functions RecordRejection."""
    repo = get_repository()
    store = get_artifact_store()

    detail = event.get("detail") if "detail" in event else event
    tid = detail.get("tenantId", "default")
    cid = detail.get("campaignId", "default")
    corr_id = detail.get("correlationId", f"corr-{uuid4().hex[:8]}")
    ev_type = event.get("detail-type") or detail.get("eventType") or "DomainEvent"

    audit = record_audit_event(
        repo,
        tenant_id=tid,
        campaign_id=cid,
        actor=detail.get("coordinatorSub", "SYSTEM"),
        actor_role="SystemEvent",
        event_type=ev_type,
        stage=detail.get("stage", "WORKFLOW"),
        correlation_id=corr_id,
        source_version=detail.get("sourceVersion"),
        result=detail.get("result", "RECORDED"),
        details=redact_sensitive_fields(detail),
    )

    s3_key = f"tenants/{tid}/campaigns/{cid}/replays/{audit['eventId']}_{ev_type}.json"
    try:
        store.put_json(s3_key, audit)
    except Exception:
        pass
    return {"archived": True, "eventId": audit["eventId"]}
