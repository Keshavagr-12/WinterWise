"""RippleImpactFunction handler and GET /scenarios/{id}/impact FastAPI router."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request

from backend.functions.audit.router import record_audit_event
from backend.shared.auth import AuthContext, Permission, require_permission
from backend.shared.database import Repository, get_repository
from backend.shared.errors import NotFoundError, get_request_id, success_response
from backend.shared.events import get_event_bus
from backend.shared.security import authorize_campaign_access
from backend.shared.validation import utc_now_iso
from optimizer.ripple_engine.engine import analyze_ripple_impact

router = APIRouter(tags=["Impact"])


def run_ripple_analysis_task(repo: Repository, event: dict[str, Any]) -> dict[str, Any]:
    """Step Functions AnalyzeRippleImpact task handler."""
    tid = event["tenantId"]
    cid = event["campaignId"]
    pid = event["planId"]
    disr_id = event["disruptionId"]
    corr_id = event.get("correlationId", "corr-sfn")
    op_state = event["operationalState"]
    src_ver = int(op_state["sourceVersion"])

    report = analyze_ripple_impact(
        campaign_id=cid,
        records=op_state["records"],
        assignments=op_state["assignments"],
        disruption=op_state["disruption"],
        source_version=src_ver,
    )
    report_dict = report.model_dump()
    pk_plan = f"TENANT#{tid}#CAMP#{cid}#PLAN#{pid}"
    repo.put_item(
        {
            "PK": pk_plan,
            "SK": f"IMPACT#{disr_id}",
            "entityType": "IMPACT_ANALYSIS",
            "disruptionId": disr_id,
            "planId": pid,
            "campaignId": cid,
            "tenantId": tid,
            "sourceVersion": src_ver,
            **report_dict,
            "createdAt": utc_now_iso(),
        }
    )
    record_audit_event(
        repo,
        tenant_id=tid,
        campaign_id=cid,
        actor="SYSTEM",
        actor_role="RippleEngine",
        event_type="CascadingImpactComputed",
        stage="RIPPLE",
        correlation_id=corr_id,
        after_ref=f"IMPACT#{disr_id}",
        source_version=src_ver,
        details={
            "planId": pid,
            "affectedBlankets": report.affected_blankets,
            "delayedDeliveries": report.delayed_deliveries,
            "impactSeverity": report.impact_severity,
        },
    )
    get_event_bus().publish(
        source="winterwise.ripple",
        detail_type="CascadingImpactComputed",
        detail={
            "tenantId": tid,
            "campaignId": cid,
            "planId": pid,
            "disruptionId": disr_id,
            "affectedBlankets": report.affected_blankets,
        },
    )
    return report_dict


def lambda_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    return run_ripple_analysis_task(get_repository(), event)


@router.get("/scenarios/{scenario_id}/impact")
def get_scenario_impact(
    request: Request,
    scenario_id: str,
    campaignId: str = Query(min_length=2),
    disruptionId: str | None = Query(default=None),
    ctx: AuthContext = Depends(require_permission(Permission.CAMPAIGN_READ)),
    repo: Repository = Depends(get_repository),
):
    """Fetch Ripple Impact analysis from an isolated scenario or live plan disruption."""
    authorize_campaign_access(repo, ctx, campaignId)
    scen_pk = f"TENANT#{ctx.tenant_id}#SCEN#{scenario_id}"
    scen_meta = repo.get_item(scen_pk, "META")
    if scen_meta is not None:
        events, _ = repo.query(scen_pk, sk_prefix="EVT#", scan_forward=False)
        if not events:
            raise NotFoundError(f"No impact events recorded in scenario '{scenario_id}'")
        target = events[0]
        if disruptionId:
            matched = next(
                (e for e in events if e.get("disruption", {}).get("disruptionId") == disruptionId),
                None,
            )
            if matched:
                target = matched
        return success_response(
            data=target.get("impact") or target,
            message="Scenario ripple impact retrieved",
            request_id=get_request_id(request),
        )

    # Fallback: scenario_id may be a planId with live disruptions
    pk_plan = f"TENANT#{ctx.tenant_id}#CAMP#{campaignId}#PLAN#{scenario_id}"
    impacts, _ = repo.query(pk_plan, sk_prefix="IMPACT#", scan_forward=False)
    if disruptionId:
        imp = repo.get_item(pk_plan, f"IMPACT#{disruptionId}")
        if imp:
            return success_response(
                data=imp,
                message="Plan ripple impact retrieved",
                request_id=get_request_id(request),
            )
    if impacts:
        return success_response(
            data=impacts[0],
            message="Plan ripple impact retrieved",
            request_id=get_request_id(request),
        )
    raise NotFoundError(f"Impact analysis not found for '{scenario_id}'")
