"""FastAPI routes for FOG MODE Indian Railways search, live status, timetables, and connections."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from backend.functions.audit.router import record_audit_event
from backend.functions.recovery.workflow_runner import start_recovery_workflow
from backend.shared.auth import AuthContext, Permission, require_permission
from backend.shared.database import Repository, get_repository
from backend.shared.errors import NotFoundError, ValidationDomainError, get_request_id, success_response
from backend.shared.security import authorize_campaign_access
from railway.models.schemas import ConnectionEvaluateRequest, FreshnessState, TimetableImportRequest
from railway.services.disruption_service import list_recorded_rail_disruptions
from railway.services.railway_service import RailwayService
from railway.services.timetable_service import (
    import_reference_timetable,
    list_timetable_versions,
    rollback_timetable_version,
)

router = APIRouter(prefix="/railway", tags=["FOG MODE — Indian Railways"])


class RouteSearchPayload(BaseModel):
    from_station: str = Field(min_length=2, max_length=10, alias="fromStation")
    to_station: str = Field(min_length=2, max_length=10, alias="toStation")
    journey_date: str | None = Field(default=None, alias="journeyDate")

    model_config = {"populate_by_name": True}


class ApplyRailDisruptionPayload(BaseModel):
    campaign_id: str = Field(min_length=2, alias="campaignId")
    plan_id: str = Field(min_length=2, alias="planId")
    train_number: str = Field(min_length=4, max_length=6, alias="trainNumber")
    journey_date: str = Field(min_length=10, max_length=10, alias="journeyDate")

    model_config = {"populate_by_name": True}


def get_railway_service() -> RailwayService:
    return RailwayService()


@router.get("/providers/health")
def railway_providers_health(
    request: Request,
    _ctx: AuthContext = Depends(require_permission(Permission.RAILWAY_READ)),
    svc: RailwayService = Depends(get_railway_service),
):
    return success_response(
        data={"providers": svc.get_providers_health()},
        message="Railway provider health status retrieved",
        request_id=get_request_id(request),
    )


@router.get("/trains/search")
def search_trains(
    request: Request,
    q: str = Query(min_length=2, max_length=60),
    ctx: AuthContext = Depends(require_permission(Permission.RAILWAY_READ)),
    repo: Repository = Depends(get_repository),
    svc: RailwayService = Depends(get_railway_service),
):
    return success_response(
        data=svc.search_trains(repo, ctx.tenant_id, q),
        message="Train search completed",
        request_id=get_request_id(request),
    )


@router.get("/stations/search")
def search_stations(
    request: Request,
    q: str = Query(min_length=2, max_length=60),
    ctx: AuthContext = Depends(require_permission(Permission.RAILWAY_READ)),
    repo: Repository = Depends(get_repository),
    svc: RailwayService = Depends(get_railway_service),
):
    return success_response(
        data=svc.search_stations(repo, ctx.tenant_id, q),
        message="Station search completed",
        request_id=get_request_id(request),
    )


@router.get("/trains/{train_number}/schedule")
def get_train_schedule(
    request: Request,
    train_number: str,
    ctx: AuthContext = Depends(require_permission(Permission.RAILWAY_READ)),
    repo: Repository = Depends(get_repository),
    svc: RailwayService = Depends(get_railway_service),
):
    sched = svc.get_train_schedule(repo, ctx.tenant_id, train_number)
    if sched is None:
        raise NotFoundError(
            f"Schedule for train '{train_number}' unavailable (no active provider or imported timetable)",
            code="SCHEDULE_UNAVAILABLE",
        )
    return success_response(
        data=sched.model_dump(by_alias=True),
        message="Train schedule retrieved",
        request_id=get_request_id(request),
    )


@router.get("/trains/{train_number}/live")
def get_train_live(
    request: Request,
    train_number: str,
    journeyDate: str = Query(min_length=10, max_length=10),
    campaignId: str | None = Query(default=None),
    ctx: AuthContext = Depends(require_permission(Permission.RAILWAY_READ)),
    repo: Repository = Depends(get_repository),
    svc: RailwayService = Depends(get_railway_service),
):
    res = svc.get_train_running_status(
        repo, ctx.tenant_id, train_number, journeyDate, campaign_id=campaignId
    )
    return success_response(
        data=res.model_dump(by_alias=True),
        message="Train running status evaluated",
        request_id=get_request_id(request),
    )


@router.get("/stations/{station_code}/board")
def get_station_board(
    request: Request,
    station_code: str,
    windowHours: int = Query(default=8, ge=1, le=24),
    _ctx: AuthContext = Depends(require_permission(Permission.RAILWAY_READ)),
    svc: RailwayService = Depends(get_railway_service),
):
    res = svc.get_station_board(station_code, window_hours=windowHours)
    return success_response(
        data=res.model_dump(by_alias=True),
        message="Station board evaluated",
        request_id=get_request_id(request),
    )


@router.post("/routes/search")
def search_routes(
    request: Request,
    payload: RouteSearchPayload,
    ctx: AuthContext = Depends(require_permission(Permission.RAILWAY_READ)),
    repo: Repository = Depends(get_repository),
    svc: RailwayService = Depends(get_railway_service),
):
    res = svc.search_routes(
        repo, ctx.tenant_id, payload.from_station, payload.to_station, payload.journey_date
    )
    return success_response(
        data=res.model_dump(by_alias=True),
        message="Trains between stations evaluated",
        request_id=get_request_id(request),
    )


@router.post("/connections/evaluate")
def evaluate_connection(
    request: Request,
    payload: ConnectionEvaluateRequest,
    campaignId: str | None = Query(default=None),
    ctx: AuthContext = Depends(require_permission(Permission.RAILWAY_READ)),
    repo: Repository = Depends(get_repository),
    svc: RailwayService = Depends(get_railway_service),
):
    res = svc.evaluate_connection(repo, ctx.tenant_id, payload, campaign_id=campaignId)
    return success_response(
        data=res.model_dump(by_alias=True),
        message="Two-leg connection feasibility evaluated",
        request_id=get_request_id(request),
    )


@router.post("/reference/timetables/import")
def import_timetable_dataset(
    request: Request,
    payload: TimetableImportRequest,
    ctx: AuthContext = Depends(require_permission(Permission.RAILWAY_IMPORT_TIMETABLE)),
    repo: Repository = Depends(get_repository),
):
    req_id = get_request_id(request)
    res = import_reference_timetable(repo, ctx.tenant_id, ctx.sub, payload)
    record_audit_event(
        repo,
        tenant_id=ctx.tenant_id,
        campaign_id="RAILWAY_REFERENCE",
        actor=ctx.sub,
        actor_role=",".join(sorted(ctx.roles)),
        event_type="ReferenceTimetableImported",
        stage="RAILWAY",
        correlation_id=req_id,
        after_ref=f"TIMETABLE#{payload.dataset_version}",
        details={
            "publisher": payload.publisher,
            "licence": payload.licence,
            "trainCount": res["trainCount"],
        },
    )
    return success_response(
        data=res,
        message="Reference timetable validated and activated (labelled REFERENCE only)",
        request_id=req_id,
        status_code=201,
    )


@router.get("/reference/timetables")
def list_timetables(
    request: Request,
    ctx: AuthContext = Depends(require_permission(Permission.RAILWAY_READ)),
    repo: Repository = Depends(get_repository),
):
    return success_response(
        data=list_timetable_versions(repo, ctx.tenant_id),
        message="Reference timetable versions retrieved",
        request_id=get_request_id(request),
    )


@router.post("/reference/timetables/{version_id}/rollback")
def rollback_timetable(
    request: Request,
    version_id: str,
    ctx: AuthContext = Depends(require_permission(Permission.RAILWAY_IMPORT_TIMETABLE)),
    repo: Repository = Depends(get_repository),
):
    res = rollback_timetable_version(repo, ctx.tenant_id, version_id, ctx.sub)
    return success_response(
        data=res,
        message="Reference timetable version rolled back",
        request_id=get_request_id(request),
    )


@router.get("/disruptions")
def list_rail_disruptions(
    request: Request,
    campaignId: str | None = Query(default=None),
    ctx: AuthContext = Depends(require_permission(Permission.RAILWAY_READ)),
    repo: Repository = Depends(get_repository),
):
    return success_response(
        data={"items": list_recorded_rail_disruptions(repo, ctx.tenant_id, campaignId)},
        message="Recorded railway disruption events retrieved",
        request_id=get_request_id(request),
    )


@router.post("/disruptions/apply-to-campaign")
def apply_railway_disruption_to_campaign(
    request: Request,
    payload: ApplyRailDisruptionPayload,
    ctx: AuthContext = Depends(require_permission(Permission.DISRUPTION_REPORT)),
    repo: Repository = Depends(get_repository),
    svc: RailwayService = Depends(get_railway_service),
):
    """
    Fetch live train status from active provider, verify freshness, identify impacted campaign
    volunteers riding that train, and trigger WINTERWISE self-repairing recovery workflow.
    Rejects UNAVAILABLE/STALE railway observations cleanly without fabricating delays.
    """
    authorize_campaign_access(repo, ctx, payload.campaign_id)
    req_id = get_request_id(request)
    status = svc.get_train_running_status(
        repo,
        ctx.tenant_id,
        payload.train_number,
        payload.journey_date,
        campaign_id=payload.campaign_id,
    )
    if status.provenance.freshness not in {FreshnessState.LIVE, FreshnessState.RECENT}:
        raise ValidationDomainError(
            f"Live railway observation for train {payload.train_number} is "
            f"{status.provenance.freshness.value}; cannot trigger automatic RAILWAY_LIVE recovery."
        )

    delay_min = 240 if status.cancelled else int(status.delay_minutes or 0)
    if delay_min <= 0 and not status.cancelled:
        return success_response(
            data={"triggered": False, "trainStatus": status.model_dump(by_alias=True)},
            message="Train operating on time; no recovery workflow required",
            request_id=req_id,
        )

    vols, _ = repo.query(
        f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}#TYPE#VOL",
        index_name="GSI1",
    )
    affected = [
        v["volunteerId"] for v in vols if str(v.get("assignedTrainNumber") or "") == payload.train_number
    ]
    if not affected:
        return success_response(
            data={"triggered": False, "trainStatus": status.model_dump(by_alias=True)},
            message=f"No campaign volunteers assigned to train {payload.train_number}",
            request_id=req_id,
        )

    pk_plan = f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}#PLAN#{payload.plan_id}"
    if repo.get_item(pk_plan, "META") is None:
        raise NotFoundError(f"Plan '{payload.plan_id}' not found")

    from uuid import uuid4

    from backend.shared.validation import utc_now_iso

    disr_id = f"disr-rail-{uuid4().hex[:8]}"
    now = utc_now_iso()
    disr_item = {
        "PK": pk_plan,
        "SK": f"DISR#{now}#{disr_id}",
        "entityType": "DISRUPTION_EVENT",
        "disruptionId": disr_id,
        "tenantId": ctx.tenant_id,
        "campaignId": payload.campaign_id,
        "planId": payload.plan_id,
        "eventType": "TRAIN_DELAY",
        "affectedEntityId": affected[0],
        "affectedVolunteerIds": affected,
        "trainNumber": payload.train_number,
        "severity": "CRITICAL" if (status.cancelled or delay_min >= 45) else "HIGH",
        "delayMinutes": delay_min,
        "source": "RAILWAY_LIVE",
        "providerId": status.provenance.provider_id,
        "sourceObservationAtUtc": status.provenance.source_observation_at_utc,
        "createdAt": now,
    }
    repo.put_item(disr_item)
    repo.update_item(pk=pk_plan, sk="META", updates={"status": "DISRUPTED", "updatedAt": now})
    wf = start_recovery_workflow(
        repo=repo,
        tenant_id=ctx.tenant_id,
        campaign_id=payload.campaign_id,
        plan_id=payload.plan_id,
        disruption_id=disr_id,
        correlation_id=req_id,
        initiator_sub=ctx.sub,
    )
    return success_response(
        data={"triggered": True, "disruption": disr_item, "workflow": wf},
        message="Live railway disruption triggered WINTERWISE self-repairing recovery",
        request_id=req_id,
        status_code=202,
    )
