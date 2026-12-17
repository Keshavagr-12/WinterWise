"""Break My Plan scenarios & Fog Mode disruption endpoints."""

from __future__ import annotations

import time
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, Request

from backend.functions.audit.router import record_audit_event
from backend.functions.planning.problem_builder import load_campaign_records
from backend.functions.recovery.workflow_runner import start_recovery_workflow
from backend.shared.auth import AuthContext, Permission, require_permission
from backend.shared.database import Repository, get_repository
from backend.shared.errors import (
    ConflictError,
    NotFoundError,
    ValidationDomainError,
    get_request_id,
    success_response,
)
from backend.shared.events import get_event_bus
from backend.shared.idempotency import compute_idempotency_key_hash, compute_request_hash
from backend.shared.security import authorize_campaign_access
from backend.shared.validation import (
    DisruptionCreateRequest,
    ScenarioCreateRequest,
    ScenarioSimulateRequest,
    utc_now_iso,
)
from optimizer.scenario_engine.simulator import run_isolated_simulation

router = APIRouter(tags=["Scenarios & Disruptions"])


@router.post("/scenarios")
def create_scenario(
    request: Request,
    payload: ScenarioCreateRequest,
    ctx: AuthContext = Depends(require_permission(Permission.SCENARIO_SIMULATE)),
    repo: Repository = Depends(get_repository),
):
    """Create an isolated Break My Plan scenario referencing a plan version."""
    authorize_campaign_access(repo, ctx, payload.campaign_id)
    req_id = get_request_id(request)
    pk_plan = f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}#PLAN#{payload.base_plan_id}"
    plan_meta = repo.get_item(pk_plan, "META")
    if plan_meta is None:
        raise NotFoundError(f"Base plan '{payload.base_plan_id}' not found")

    sid = f"scen-{uuid4().hex[:8]}"
    now = utc_now_iso()
    scen_item = {
        "PK": f"TENANT#{ctx.tenant_id}#SCEN#{sid}",
        "SK": "META",
        "GSI1PK": f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}#TYPE#SCENARIO",
        "GSI1SK": f"SCEN#{sid}",
        "entityType": "SCENARIO",
        "scenarioId": sid,
        "campaignId": payload.campaign_id,
        "tenantId": ctx.tenant_id,
        "basePlanId": payload.base_plan_id,
        "sourcePlanVersion": int(plan_meta.get("activeVersion", 1)),
        "name": payload.name,
        "description": payload.description,
        "isolated": True,
        "expiresAtEpoch": int(time.time()) + 14 * 86400,
        "createdAt": now,
        "createdBy": ctx.sub,
    }
    repo.put_item(scen_item, condition_expression="attribute_not_exists(PK)")
    record_audit_event(
        repo,
        tenant_id=ctx.tenant_id,
        campaign_id=payload.campaign_id,
        actor=ctx.sub,
        actor_role="Coordinator",
        event_type="ScenarioCreated",
        stage="WHAT_IF",
        correlation_id=req_id,
        after_ref=f"SCEN#{sid}",
        source_version=int(plan_meta.get("activeVersion", 1)),
        details={"scenarioId": sid, "basePlanId": payload.base_plan_id, "isolated": True},
    )
    return success_response(
        data={"scenario": scen_item},
        message="Isolated scenario created",
        request_id=req_id,
        status_code=201,
    )


@router.post("/scenarios/{scenario_id}/disruptions")
def add_disruption(
    request: Request,
    scenario_id: str,
    payload: DisruptionCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(require_permission(Permission.DISRUPTION_REPORT)),
    repo: Repository = Depends(get_repository),
):
    """
    Record a Fog Mode disruption (source='SIMULATED').
    When triggerLiveRecovery=true (or scenario_id is a live planId), starts Step Functions recovery.
    """
    authorize_campaign_access(repo, ctx, payload.campaign_id)
    req_id = get_request_id(request)

    if idempotency_key:
        khash = compute_idempotency_key_hash(f"DISR:{ctx.tenant_id}:{scenario_id}", idempotency_key)
        ipk = f"TENANT#{ctx.tenant_id}#IDEMP#{khash}"
        rhash = compute_request_hash(payload.model_dump(by_alias=True))
        prev = repo.get_item(ipk, "REQ", consistent_read=True)
        if prev is not None:
            if prev.get("requestHash") != rhash:
                raise ConflictError("Idempotency-Key payload mismatch", code="IDEMPOTENCY_CONFLICT")
            return success_response(
                data=prev["responseData"],
                message="Idempotent disruption replay returned",
                request_id=req_id,
                status_code=202,
            )
    else:
        ipk = None
        rhash = ""

    disr_id = f"disr-{uuid4().hex[:8]}"
    now = utc_now_iso()
    disruption = {
        "disruptionId": disr_id,
        "tenantId": ctx.tenant_id,
        "campaignId": payload.campaign_id,
        "scenarioId": scenario_id,
        "eventType": payload.event_type.value,
        "affectedEntityId": payload.affected_entity_id,
        "severity": payload.severity.value,
        "delayMinutes": payload.delay_minutes,
        "source": "SIMULATED",
        "timestamp": now,
        "observedAt": now,
        "idempotencyKey": idempotency_key or req_id,
        "correlationId": req_id,
        "schemaVersion": "1.0",
    }

    scen_pk = f"TENANT#{ctx.tenant_id}#SCEN#{scenario_id}"
    scen_meta = repo.get_item(scen_pk, "META")
    workflow_result = None

    if scen_meta is not None and not payload.trigger_live_recovery:
        seq = int(time.time() * 1000)
        repo.put_item(
            {
                "PK": scen_pk,
                "SK": f"EVT#{seq:015d}",
                "entityType": "SCENARIO_EVENT",
                "scenarioId": scenario_id,
                "disruption": disruption,
                "expiresAtEpoch": int(time.time()) + 14 * 86400,
                "createdAt": now,
            }
        )
        base_plan_id = scen_meta["basePlanId"]
    else:
        base_plan_id = scen_meta["basePlanId"] if scen_meta else scenario_id
        pk_plan = f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}#PLAN#{base_plan_id}"
        plan_meta = repo.get_item(pk_plan, "META", consistent_read=True)
        if plan_meta is None:
            raise NotFoundError(f"Scenario or Plan '{scenario_id}' not found")

        repo.put_item(
            {
                "PK": pk_plan,
                "SK": f"DISR#{now}#{disr_id}",
                "entityType": "DISRUPTION_EVENT",
                **disruption,
            }
        )
        repo.update_item(
            pk=pk_plan,
            sk="META",
            updates={"status": "DISRUPTED", "updatedAt": now},
        )
        get_event_bus().publish(
            source="winterwise.disruptions",
            detail_type="DisruptionDetected",
            detail=disruption,
        )
        record_audit_event(
            repo,
            tenant_id=ctx.tenant_id,
            campaign_id=payload.campaign_id,
            actor=ctx.sub,
            actor_role="Coordinator",
            event_type="DisruptionDetected",
            stage="DISRUPTION",
            correlation_id=req_id,
            after_ref=f"DISR#{disr_id}",
            source_version=int(plan_meta.get("activeVersion", 1)),
            details={"planId": base_plan_id, **disruption},
        )
        workflow_result = start_recovery_workflow(
            repo=repo,
            tenant_id=ctx.tenant_id,
            campaign_id=payload.campaign_id,
            plan_id=base_plan_id,
            disruption_id=disr_id,
            correlation_id=req_id,
            initiator_sub=ctx.sub,
        )

    resp_data = {
        "disruption": disruption,
        "planId": base_plan_id,
        "workflow": (
            {
                "executionArn": workflow_result.get("executionArn"),
                "status": workflow_result.get("status"),
                "currentStep": workflow_result.get("currentStep"),
                "approvalId": workflow_result.get("approvalId"),
                "recoveryRunId": workflow_result.get("recoveryRunId"),
            }
            if workflow_result
            else None
        ),
    }
    if ipk is not None:
        repo.put_item(
            {
                "PK": ipk,
                "SK": "REQ",
                "requestHash": rhash,
                "responseData": resp_data,
                "expiresAtEpoch": int(time.time()) + 86400,
            }
        )

    return success_response(
        data=resp_data,
        message="Fog Mode disruption processed",
        request_id=req_id,
        status_code=202,
    )


@router.post("/scenarios/{scenario_id}/simulate")
def simulate_scenario(
    request: Request,
    scenario_id: str,
    payload: ScenarioSimulateRequest,
    ctx: AuthContext = Depends(require_permission(Permission.SCENARIO_SIMULATE)),
    repo: Repository = Depends(get_repository),
):
    """Execute isolated Break My Plan simulation without mutating live operational state."""
    authorize_campaign_access(repo, ctx, payload.campaign_id)
    req_id = get_request_id(request)
    scen_pk = f"TENANT#{ctx.tenant_id}#SCEN#{scenario_id}"
    scen_meta = repo.get_item(scen_pk, "META")
    if scen_meta is None:
        raise NotFoundError(f"Scenario '{scenario_id}' not found")

    base_plan_id = scen_meta["basePlanId"]
    pk_plan = f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}#PLAN#{base_plan_id}"
    plan_meta = repo.get_item(pk_plan, "META")
    if plan_meta is None:
        raise NotFoundError(f"Base plan '{base_plan_id}' not found")

    base_ver = int(scen_meta.get("sourcePlanVersion", plan_meta.get("activeVersion", 1)))
    ver_item = repo.get_item(pk_plan, f"VER#v{base_ver:04d}")
    base_asgs = ver_item.get("assignments", []) if ver_item else []

    events, _ = repo.query(scen_pk, sk_prefix="EVT#", scan_forward=False)
    if events:
        disruption = dict(events[0]["disruption"])
        if payload.delay_minutes:
            disruption["delayMinutes"] = payload.delay_minutes
    elif payload.unavailable_volunteer_ids:
        disruption = {
            "disruptionId": f"disr-sim-{uuid4().hex[:6]}",
            "eventType": "TRAIN_DELAY",
            "affectedEntityId": payload.unavailable_volunteer_ids[0],
            "delayMinutes": payload.delay_minutes,
            "source": "SIMULATED",
        }
    elif payload.disabled_route_ids:
        disruption = {
            "disruptionId": f"disr-sim-{uuid4().hex[:6]}",
            "eventType": "ROAD_CLOSURE",
            "affectedEntityId": payload.disabled_route_ids[0],
            "delayMinutes": payload.delay_minutes,
            "source": "SIMULATED",
        }
    else:
        raise ValidationDomainError("Scenario has no disruption events or simulation overrides")

    records = load_campaign_records(repo, ctx.tenant_id, payload.campaign_id)
    sim_output = run_isolated_simulation(
        campaign_id=payload.campaign_id,
        live_records=records,
        base_plan_id=base_plan_id,
        base_version=base_ver,
        base_assignments=base_asgs,
        disruption=disruption,
        overrides=payload.model_dump(by_alias=True),
    )

    seq = int(time.time() * 1000)
    sim_id = f"sim-{uuid4().hex[:8]}"
    repo.put_item(
        {
            "PK": scen_pk,
            "SK": f"EVT#{seq:015d}",
            "entityType": "SCENARIO_SIMULATION",
            "simulationId": sim_id,
            "scenarioId": scenario_id,
            "disruption": disruption,
            "impact": sim_output["ripple"],
            "recovery": sim_output["recovery"],
            "verifications": sim_output["verifications"],
            "expiresAtEpoch": int(time.time()) + 14 * 86400,
            "createdAt": utc_now_iso(),
        }
    )

    return success_response(
        data={"simulationId": sim_id, **sim_output},
        message="Isolated What-If simulation completed",
        request_id=req_id,
    )
