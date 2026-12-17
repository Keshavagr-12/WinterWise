"""Shelter management endpoints."""

from uuid import uuid4

from fastapi import APIRouter, Depends, Query, Request

from backend.functions.audit.router import record_audit_event
from backend.shared.auth import AuthContext, Permission, require_permission
from backend.shared.database import ConditionalCheckFailedError, Repository, get_repository
from backend.shared.errors import ConflictError, NotFoundError, get_request_id, success_response
from backend.shared.security import authorize_campaign_access, authorize_facility_scope
from backend.shared.validation import (
    ShelterCreateRequest,
    ShelterDemandUpdateRequest,
    compute_shelter_priority_score,
    compute_shelter_shortage,
    utc_now_iso,
)

router = APIRouter(tags=["Shelters"])


@router.post("/shelters")
def create_shelter(
    request: Request,
    payload: ShelterCreateRequest,
    ctx: AuthContext = Depends(require_permission(Permission.SHELTER_MANAGE)),
    repo: Repository = Depends(get_repository),
):
    """Register a shelter within an authorized campaign."""
    authorize_campaign_access(repo, ctx, payload.campaign_id)
    req_id = get_request_id(request)
    now = utc_now_iso()
    sid = f"shl-{uuid4().hex[:8]}"
    shortage, overstock = compute_shelter_shortage(payload.required_blankets, payload.current_stock)
    prio = compute_shelter_priority_score(payload.urgency, shortage, payload.deadline_minutes)

    item = {
        "PK": f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}",
        "SK": f"SHELTER#{sid}",
        "GSI1PK": f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}#TYPE#SHELTER",
        "GSI1SK": f"SHELTER#{sid}",
        "entityType": "SHELTER",
        "shelterId": sid,
        "campaignId": payload.campaign_id,
        "tenantId": ctx.tenant_id,
        "name": payload.name,
        "location": payload.location,
        "lat": payload.lat,
        "lng": payload.lng,
        "beneficiaries": payload.beneficiaries,
        "requiredBlankets": payload.required_blankets,
        "currentStock": payload.current_stock,
        "minimumStockLevel": payload.minimum_stock_level,
        "shortage": shortage,
        "overstock": overstock,
        "urgency": payload.urgency.value,
        "priorityScore": prio,
        "accessibilityNeeds": payload.accessibility_needs,
        "deadlineMinutes": payload.deadline_minutes,
        "deliveryStatus": "PENDING",
        "contactHandle": payload.contact_handle,
        "dataSource": payload.data_source.value,
        "ownerSub": ctx.sub,
        "synthetic": False,
        "version": 1,
        "createdAt": now,
        "updatedAt": now,
    }
    repo.put_item(item, condition_expression="attribute_not_exists(PK) AND attribute_not_exists(SK)")
    record_audit_event(
        repo,
        tenant_id=ctx.tenant_id,
        campaign_id=payload.campaign_id,
        actor=ctx.sub,
        actor_role="Coordinator",
        event_type="ShelterRegistered",
        stage="SETUP",
        correlation_id=req_id,
        after_ref=f"SHELTER#{sid}#v1",
        source_version=1,
        details={"shelterId": sid, "shortage": shortage, "priorityScore": prio},
    )
    return success_response(
        data={"shelter": item},
        message="Shelter registered",
        request_id=req_id,
        status_code=201,
    )


@router.get("/shelters")
def list_shelters(
    request: Request,
    campaignId: str = Query(min_length=2),
    ctx: AuthContext = Depends(require_permission(Permission.CAMPAIGN_READ)),
    repo: Repository = Depends(get_repository),
):
    """List campaign shelters sorted by priorityScore descending."""
    authorize_campaign_access(repo, ctx, campaignId)
    items, _ = repo.query(
        pk_value=f"TENANT#{ctx.tenant_id}#CAMP#{campaignId}#TYPE#SHELTER",
        index_name="GSI1",
    )
    items.sort(key=lambda s: float(s.get("priorityScore", 0.0)), reverse=True)
    return success_response(
        data={"items": items},
        message="Shelters retrieved",
        request_id=get_request_id(request),
    )


@router.post("/shelters/{shelter_id}/demand")
def update_shelter_demand(
    request: Request,
    shelter_id: str,
    payload: ShelterDemandUpdateRequest,
    ctx: AuthContext = Depends(require_permission(Permission.SHELTER_MANAGE)),
    repo: Repository = Depends(get_repository),
):
    """Update shelter stock/demand with facility scope check, data provenance, and version locking."""
    authorize_campaign_access(repo, ctx, payload.campaign_id)
    authorize_facility_scope(ctx, shelter_id)
    req_id = get_request_id(request)
    pk_camp = f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}"
    cur = repo.get_item(pk_camp, f"SHELTER#{shelter_id}", consistent_read=True)
    if cur is None:
        raise NotFoundError(f"Shelter '{shelter_id}' not found")
    cur_ver = int(cur.get("version", 1))
    if cur_ver != payload.expected_version:
        raise ConflictError("Shelter version conflict", code="VERSION_CONFLICT")

    shortage, overstock = compute_shelter_shortage(payload.required_blankets, payload.current_stock)
    prio = compute_shelter_priority_score(payload.urgency, shortage, payload.deadline_minutes)
    now = utc_now_iso()
    try:
        updated = repo.update_item(
            pk=pk_camp,
            sk=f"SHELTER#{shelter_id}",
            updates={
                "requiredBlankets": payload.required_blankets,
                "currentStock": payload.current_stock,
                "minimumStockLevel": payload.minimum_stock_level,
                "shortage": shortage,
                "overstock": overstock,
                "urgency": payload.urgency.value,
                "priorityScore": prio,
                "deadlineMinutes": payload.deadline_minutes,
                "dataSource": payload.data_source.value,
                "version": cur_ver + 1,
                "updatedAt": now,
            },
            condition_fn=lambda item: item is not None and int(item.get("version", 0)) == cur_ver,
            condition_expression="version = :expVer",
            expr_attr_values={":expVer": cur_ver},
        )
    except ConditionalCheckFailedError as exc:
        raise ConflictError("Concurrent shelter demand update detected", code="VERSION_CONFLICT") from exc

    record_audit_event(
        repo,
        tenant_id=ctx.tenant_id,
        campaign_id=payload.campaign_id,
        actor=ctx.sub,
        actor_role=",".join(sorted(ctx.roles)),
        event_type="ShelterDemandUpdated",
        stage="INVENTORY",
        correlation_id=req_id,
        before_ref=f"SHELTER#{shelter_id}#v{cur_ver}",
        after_ref=f"SHELTER#{shelter_id}#v{cur_ver + 1}",
        source_version=cur_ver + 1,
        details={"shortage": shortage, "dataSource": payload.data_source.value},
    )
    return success_response(
        data={"shelter": updated},
        message="Shelter demand and stock updated",
        request_id=req_id,
    )
