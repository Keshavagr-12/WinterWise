"""Volunteer management endpoints."""

from uuid import uuid4

from fastapi import APIRouter, Depends, Query, Request

from backend.functions.audit.router import record_audit_event
from backend.shared.auth import AuthContext, Permission, require_permission
from backend.shared.database import Repository, get_repository
from backend.shared.errors import get_request_id, success_response
from backend.shared.security import authorize_campaign_access
from backend.shared.validation import VolunteerCreateRequest, utc_now_iso

router = APIRouter(tags=["Volunteers"])


@router.post("/volunteers")
def create_volunteer(
    request: Request,
    payload: VolunteerCreateRequest,
    ctx: AuthContext = Depends(require_permission(Permission.VOLUNTEER_MANAGE)),
    repo: Repository = Depends(get_repository),
):
    """Register a volunteer within an authorized campaign."""
    authorize_campaign_access(repo, ctx, payload.campaign_id)
    req_id = get_request_id(request)
    now = utc_now_iso()
    vid = f"vol-{uuid4().hex[:8]}"
    item = {
        "PK": f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}",
        "SK": f"VOL#{vid}",
        "GSI1PK": f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}#TYPE#VOL",
        "GSI1SK": f"VOL#{vid}",
        "entityType": "VOLUNTEER",
        "volunteerId": vid,
        "campaignId": payload.campaign_id,
        "tenantId": ctx.tenant_id,
        "nameHandle": payload.name_handle,
        "startLocation": payload.start_location,
        "transportMode": payload.transport_mode,
        "carryingCapacity": payload.carrying_capacity,
        "maxTripsDay": payload.max_trips_day,
        "availabilitySlots": sorted(set(payload.availability_slots)),
        "cognitoSub": payload.cognito_sub,
        "assignedTrainNumber": payload.assigned_train_number,
        "boardingStationCode": (
            payload.boarding_station_code.upper() if payload.boarding_station_code else None
        ),
        "skills": payload.skills,
        "verificationStatus": "VERIFIED",
        "status": "AVAILABLE",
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
        event_type="VolunteerRegistered",
        stage="SETUP",
        correlation_id=req_id,
        after_ref=f"VOL#{vid}#v1",
        source_version=1,
        details={"volunteerId": vid, "transportMode": payload.transport_mode},
    )
    return success_response(
        data={"volunteer": item},
        message="Volunteer registered",
        request_id=req_id,
        status_code=201,
    )


@router.get("/volunteers")
def list_volunteers(
    request: Request,
    campaignId: str = Query(min_length=2),
    ctx: AuthContext = Depends(require_permission(Permission.CAMPAIGN_READ)),
    repo: Repository = Depends(get_repository),
):
    """List volunteers in the campaign."""
    authorize_campaign_access(repo, ctx, campaignId)
    items, _ = repo.query(
        pk_value=f"TENANT#{ctx.tenant_id}#CAMP#{campaignId}#TYPE#VOL",
        index_name="GSI1",
    )
    return success_response(
        data={"items": items},
        message="Volunteers retrieved",
        request_id=get_request_id(request),
    )
