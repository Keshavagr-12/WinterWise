"""Planning & Digital Twin endpoints (POST /plans/generate, GET /plans/{id})."""

from uuid import uuid4

from fastapi import APIRouter, Depends, Query, Request

from backend.functions.audit.router import build_audit_item
from backend.functions.planning.digital_twin import build_operational_digital_twin
from backend.functions.planning.problem_builder import (
    build_problem_from_records,
    load_campaign_records,
)
from backend.shared.auth import AuthContext, Permission, require_permission
from backend.shared.database import Repository, TxOperation, get_repository
from backend.shared.errors import (
    NotFoundError,
    ValidationDomainError,
    get_request_id,
    success_response,
)
from backend.shared.security import authorize_campaign_access
from backend.shared.validation import (
    PlanGenerateRequest,
    RouteCreateRequest,
    redact_sensitive_fields,
    utc_now_iso,
)
from optimizer.initial_planner.planner import solve_initial_plan
from optimizer.verifier.verifier import verify_plan_independently

router = APIRouter(tags=["Planning"])


@router.post("/plans/generate")
def generate_initial_plan(
    request: Request,
    payload: PlanGenerateRequest,
    ctx: AuthContext = Depends(require_permission(Permission.PLAN_GENERATE)),
    repo: Repository = Depends(get_repository),
):
    """Run OR-Tools initial distribution planner + Independent Verifier and persist Plan v1."""
    authorize_campaign_access(repo, ctx, payload.campaign_id)
    req_id = get_request_id(request)
    records = load_campaign_records(repo, ctx.tenant_id, payload.campaign_id)
    if not records["centres"]:
        raise ValidationDomainError(
            "Cannot generate plan: register at least one Collection Centre first",
            code="MISSING_CENTRES",
        )
    if not records["shelters"]:
        raise ValidationDomainError(
            "Cannot generate plan: register at least one Shelter with demand first",
            code="MISSING_SHELTERS",
        )
    if not records["volunteers"]:
        raise ValidationDomainError(
            "Cannot generate plan: register at least one available Volunteer first",
            code="MISSING_VOLUNTEERS",
        )
    enabled_routes = [r for r in records["routes"] if r.get("enabled", True)]
    if not enabled_routes:
        raise ValidationDomainError(
            "Cannot generate plan: register at least one Centre-to-Shelter Route first",
            code="MISSING_ROUTES",
        )

    plan_id = f"plan-{uuid4().hex[:8]}"
    problem = build_problem_from_records(
        campaign_id=payload.campaign_id,
        records=records,
        source_version=1,
        strict_demand=payload.strict_demand,
        horizon_minutes=payload.horizon_minutes,
    )

    result = solve_initial_plan(problem, plan_id=plan_id)
    if result.status not in {"OPTIMAL", "FEASIBLE"}:
        diag = result.infeasibility
        recs = "; ".join(diag.recommended_additional_resources) if diag else "Check constraints"
        raise ValidationDomainError(
            f"Initial planning infeasible ({result.status}): "
            f"{diag.reason if diag else 'Check constraints'} — {recs}",
            code="PLAN_INFEASIBLE",
        )

    verification = verify_plan_independently(problem, result, strict_deadlines=False)
    if verification.status == "INVALID":
        raise ValidationDomainError(
            f"Independent Verifier rejected initial plan: {verification.failed_constraints}",
            code="VERIFICATION_FAILED",
        )

    now = utc_now_iso()
    assignments_dicts = [a.model_dump() for a in result.assignments]
    twin = build_operational_digital_twin(
        campaign_id=payload.campaign_id,
        centres=records["centres"],
        shelters=records["shelters"],
        volunteers=records["volunteers"],
        routes=records["routes"],
        assignments=assignments_dicts,
        bundles=records["bundles"],
        version=1,
        updated_at=now,
    )

    pk_plan = f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}#PLAN#{plan_id}"
    plan_meta = {
        "PK": pk_plan,
        "SK": "META",
        "GSI1PK": f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}#TYPE#PLAN",
        "GSI1SK": f"PLAN#{plan_id}",
        "entityType": "OPERATIONAL_PLAN",
        "planId": plan_id,
        "campaignId": payload.campaign_id,
        "tenantId": ctx.tenant_id,
        "activeVersion": 1,
        "status": "ACTIVE",
        "solverStatus": result.status,
        "verificationStatus": verification.status,
        "metrics": result.metrics.model_dump() if result.metrics else {},
        "createdAt": now,
        "updatedAt": now,
        "createdBy": ctx.sub,
    }
    plan_ver = {
        "PK": pk_plan,
        "SK": "VER#v0001",
        "entityType": "PLAN_VERSION",
        "planId": plan_id,
        "campaignId": payload.campaign_id,
        "tenantId": ctx.tenant_id,
        "version": 1,
        "solverStatus": result.status,
        "objectiveScore": result.objective_score,
        "assignments": assignments_dicts,
        "metrics": result.metrics.model_dump() if result.metrics else {},
        "verification": verification.model_dump(),
        "digitalTwinSummary": {
            "nodeCount": twin["nodeCount"],
            "edgeCount": twin["edgeCount"],
        },
        "createdAt": now,
    }
    outbox_id = f"obx-{uuid4().hex[:8]}"
    outbox_item = {
        "PK": f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}",
        "SK": f"OUTBOX#{now}#{outbox_id}",
        "GSI1PK": "OUTBOX_STATUS#PENDING",
        "GSI1SK": f"CREATED#{now}#TENANT#{ctx.tenant_id}#{outbox_id}",
        "entityType": "OUTBOX",
        "outboxId": outbox_id,
        "tenantId": ctx.tenant_id,
        "campaignId": payload.campaign_id,
        "planId": plan_id,
        "status": "PENDING",
        "s3Key": (
            f"tenants/{ctx.tenant_id}/campaigns/{payload.campaign_id}"
            f"/plans/{plan_id}/versions/v0001.json"
        ),
        "payload": plan_ver,
        "attempts": 0,
        "createdAt": now,
    }
    audit_item = build_audit_item(
        tenant_id=ctx.tenant_id,
        campaign_id=payload.campaign_id,
        actor=ctx.sub,
        actor_role="Coordinator",
        event_type="InitialPlanCreated",
        stage="INITIAL_PLAN",
        correlation_id=req_id,
        after_ref=f"PLAN#{plan_id}#v1",
        source_version=1,
        details={
            "planId": plan_id,
            "solverStatus": result.status,
            "verificationStatus": verification.status,
            "totalDelivered": result.metrics.total_delivered if result.metrics else 0,
        },
    )

    repo.transact_write(
        [
            TxOperation(
                op="Put", pk=pk_plan, sk="META", item=plan_meta,
                condition_expression="attribute_not_exists(PK)",
            ),
            TxOperation(
                op="Put", pk=pk_plan, sk="VER#v0001", item=plan_ver,
                condition_expression="attribute_not_exists(PK)",
            ),
            TxOperation(
                op="Put", pk=outbox_item["PK"], sk=outbox_item["SK"], item=outbox_item,
                condition_expression="attribute_not_exists(PK)",
            ),
            TxOperation(
                op="Put", pk=audit_item["PK"], sk=audit_item["SK"], item=audit_item,
                condition_expression="attribute_not_exists(PK)",
            ),
        ]
    )

    return success_response(
        data={
            "plan": plan_meta,
            "versionSnapshot": plan_ver,
            "digitalTwin": twin,
            "verification": verification.model_dump(),
        },
        message="Initial distribution plan generated and verified",
        request_id=req_id,
        status_code=201,
    )


@router.get("/plans")
def list_plans(
    request: Request,
    campaignId: str = Query(min_length=2),
    ctx: AuthContext = Depends(require_permission(Permission.CAMPAIGN_READ)),
    repo: Repository = Depends(get_repository),
):
    """List operational plans for a campaign sorted newest-first."""
    authorize_campaign_access(repo, ctx, campaignId)
    plans, _ = repo.query(
        pk_value=f"TENANT#{ctx.tenant_id}#CAMP#{campaignId}#TYPE#PLAN",
        index_name="GSI1",
    )
    plans.sort(key=lambda p: str(p.get("updatedAt") or p.get("createdAt") or ""), reverse=True)
    return success_response(
        data={"items": plans},
        message="Operational plans retrieved",
        request_id=get_request_id(request),
    )


@router.get("/plans/{plan_id}")
def get_plan(
    request: Request,
    plan_id: str,
    campaignId: str = Query(min_length=2),
    ctx: AuthContext = Depends(require_permission(Permission.CAMPAIGN_READ)),
    repo: Repository = Depends(get_repository),
):
    """Return active operational plan, derived Digital Twin, disruptions, and pending approval."""
    authorize_campaign_access(repo, ctx, campaignId)
    pk_plan = f"TENANT#{ctx.tenant_id}#CAMP#{campaignId}#PLAN#{plan_id}"
    meta = repo.get_item(pk_plan, "META")
    if meta is None:
        raise NotFoundError(f"Plan '{plan_id}' not found")

    active_ver = int(meta.get("activeVersion", 1))
    ver_sk = f"VER#v{active_ver:04d}"
    snapshot = repo.get_item(pk_plan, ver_sk)
    disruptions, _ = repo.query(pk_plan, sk_prefix="DISR#")
    approvals, _ = repo.query(pk_plan, sk_prefix="APPR#")
    pending_approvals = [
        redact_sensitive_fields(a)
        for a in approvals
        if a.get("status") == "PENDING"
    ]

    records = load_campaign_records(repo, ctx.tenant_id, campaignId)
    twin = build_operational_digital_twin(
        campaign_id=campaignId,
        centres=records["centres"],
        shelters=records["shelters"],
        volunteers=records["volunteers"],
        routes=records["routes"],
        assignments=snapshot.get("assignments", []) if snapshot else [],
        bundles=records["bundles"],
        version=active_ver,
        updated_at=meta.get("updatedAt", ""),
    )

    return success_response(
        data={
            "plan": meta,
            "currentSnapshot": snapshot,
            "digitalTwin": twin,
            "disruptions": disruptions,
            "pendingApprovals": pending_approvals,
        },
        message="Operational plan retrieved",
        request_id=get_request_id(request),
    )


@router.post("/routes")
def create_route(
    request: Request,
    payload: RouteCreateRequest,
    ctx: AuthContext = Depends(require_permission(Permission.PLAN_GENERATE)),
    repo: Repository = Depends(get_repository),
):
    """Register a centre-to-shelter logistics corridor for deterministic optimization."""
    authorize_campaign_access(repo, ctx, payload.campaign_id)
    req_id = get_request_id(request)
    pk_camp = f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}"
    if repo.get_item(pk_camp, f"CENTRE#{payload.centre_id}") is None:
        raise NotFoundError(f"Collection centre '{payload.centre_id}' not found")
    if repo.get_item(pk_camp, f"SHELTER#{payload.shelter_id}") is None:
        raise NotFoundError(f"Shelter '{payload.shelter_id}' not found")

    rid = f"rte-{uuid4().hex[:8]}"
    now = utc_now_iso()
    item = {
        "PK": pk_camp,
        "SK": f"ROUTE#{rid}",
        "GSI1PK": f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}#TYPE#ROUTE",
        "GSI1SK": f"ROUTE#{rid}",
        "entityType": "ROUTE",
        "routeId": rid,
        "centreId": payload.centre_id,
        "shelterId": payload.shelter_id,
        "vehicleId": payload.vehicle_id,
        "vehicleCapacity": payload.vehicle_capacity,
        "travelMinutes": payload.travel_minutes,
        "enabled": True,
        "campaignId": payload.campaign_id,
        "tenantId": ctx.tenant_id,
        "createdAt": now,
        "updatedAt": now,
    }
    repo.put_item(item, condition_expression="attribute_not_exists(PK) AND attribute_not_exists(SK)")
    return success_response(
        data={"route": item},
        message="Delivery route registered",
        request_id=req_id,
        status_code=201,
    )


@router.get("/routes")
def list_routes(
    request: Request,
    campaignId: str = Query(min_length=2),
    ctx: AuthContext = Depends(require_permission(Permission.CAMPAIGN_READ)),
    repo: Repository = Depends(get_repository),
):
    authorize_campaign_access(repo, ctx, campaignId)
    routes, _ = repo.query(
        pk_value=f"TENANT#{ctx.tenant_id}#CAMP#{campaignId}#TYPE#ROUTE",
        index_name="GSI1",
    )
    return success_response(
        data={"items": routes},
        message="Routes retrieved",
        request_id=get_request_id(request),
    )
