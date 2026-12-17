"""Recovery generation, option listing, and independent verification endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from backend.functions.planning.load_state import load_operational_state
from backend.functions.recovery.workflow_runner import _run_recovery_step, _run_verifier_step
from backend.shared.auth import AuthContext, Permission, require_permission
from backend.shared.database import Repository, get_repository
from backend.shared.errors import NotFoundError, get_request_id, success_response
from backend.shared.security import authorize_campaign_access
from backend.shared.validation import RecoveryGenerateRequest, RecoveryVerifyRequest

router = APIRouter(tags=["Recovery & Verification"])


@router.post("/recovery/generate")
def generate_recovery(
    request: Request,
    payload: RecoveryGenerateRequest,
    ctx: AuthContext = Depends(require_permission(Permission.RECOVERY_GENERATE)),
    repo: Repository = Depends(get_repository),
):
    """Generate minimum-change recovery candidates and independently verify them."""
    authorize_campaign_access(repo, ctx, payload.campaign_id)
    req_id = get_request_id(request)
    state = {
        "tenantId": ctx.tenant_id,
        "campaignId": payload.campaign_id,
        "planId": payload.plan_id,
        "disruptionId": payload.disruption_id,
        "correlationId": req_id,
    }
    state["operationalState"] = load_operational_state(repo, state)
    state["recovery"] = _run_recovery_step(repo, state)
    state["verification"] = _run_verifier_step(repo, state)
    rec = {k: v for k, v in state["recovery"].items() if k != "_simProblem"}
    return success_response(
        data={"recovery": rec, "verification": state["verification"]},
        message="Recovery candidates generated and verified",
        request_id=req_id,
    )


@router.get("/recovery/{recovery_id}/options")
def get_recovery_options(
    request: Request,
    recovery_id: str,
    campaignId: str = Query(min_length=2),
    planId: str = Query(min_length=2),
    ctx: AuthContext = Depends(require_permission(Permission.CAMPAIGN_READ)),
    repo: Repository = Depends(get_repository),
):
    """Fetch recovery candidates and their Independent Verification reports."""
    authorize_campaign_access(repo, ctx, campaignId)
    pk_plan = f"TENANT#{ctx.tenant_id}#CAMP#{campaignId}#PLAN#{planId}"
    cands, _ = repo.query(pk_plan, sk_prefix=f"REC#{recovery_id}#")
    if not cands:
        raise NotFoundError(f"No recovery candidates found for run '{recovery_id}'")
    verifs, _ = repo.query(pk_plan, sk_prefix=f"VERIF#{recovery_id}#")
    ver_map = {v["candidate_id"]: v for v in verifs}
    enriched = [
        {**c, "verification": ver_map.get(c["candidate_id"])}
        for c in cands
    ]
    return success_response(
        data={"recoveryRunId": recovery_id, "planId": planId, "options": enriched},
        message="Recovery options retrieved",
        request_id=get_request_id(request),
    )


@router.post("/recovery/{recovery_id}/verify")
def verify_recovery_candidate(
    request: Request,
    recovery_id: str,
    payload: RecoveryVerifyRequest,
    ctx: AuthContext = Depends(require_permission(Permission.RECOVERY_GENERATE)),
    repo: Repository = Depends(get_repository),
):
    """Run or fetch Independent Verifier check on a specific recovery candidate."""
    authorize_campaign_access(repo, ctx, payload.campaign_id)
    pk_plan = f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}#PLAN#{payload.plan_id}"
    verif = repo.get_item(pk_plan, f"VERIF#{recovery_id}#{payload.candidate_id}")
    if verif is None:
        raise NotFoundError(f"Verification report not found for {recovery_id}/{payload.candidate_id}")
    return success_response(
        data={"verification": verif},
        message="Independent verification report retrieved",
        request_id=get_request_id(request),
    )
