"""Campaign CRUD and Delhi Winter Relief 2026 reproducible seeding endpoints."""

from uuid import uuid4

from fastapi import APIRouter, Depends, Query, Request

from backend.functions.audit.router import record_audit_event
from backend.shared.auth import AuthContext, require_roles
from backend.shared.database import Repository, get_repository
from backend.shared.errors import get_request_id, success_response
from backend.shared.security import authorize_campaign_access
from backend.shared.seed import seed_delhi_winter_relief
from backend.shared.validation import CampaignCreateRequest, utc_now_iso

router = APIRouter(tags=["Campaigns"])


@router.post("/campaigns")
def create_campaign(
    request: Request,
    payload: CampaignCreateRequest,
    ctx: AuthContext = Depends(require_roles("Coordinator")),
    repo: Repository = Depends(get_repository),
):
    """Create a campaign (or seed Delhi Winter Relief 2026 when seedDemo=true)."""
    req_id = get_request_id(request)
    if payload.seed_demo:
        cid = "camp-delhi-2026"
        seed_info = seed_delhi_winter_relief(
            repo, tenant_id=ctx.tenant_id, campaign_id=cid, actor_sub=ctx.sub
        )
        campaign = authorize_campaign_access(repo, ctx, cid)
        if not seed_info.get("alreadySeeded"):
            record_audit_event(
                repo,
                tenant_id=ctx.tenant_id,
                campaign_id=cid,
                actor=ctx.sub,
                actor_role="Coordinator",
                event_type="CampaignSeeded",
                stage="INIT",
                correlation_id=req_id,
                after_ref=f"CAMP#{cid}#v1",
                source_version=1,
                details=seed_info,
            )
        return success_response(
            data={"campaign": campaign, "seed": seed_info},
            message="Delhi Winter Relief 2026 demo campaign ready",
            request_id=req_id,
            status_code=201,
        )

    now = utc_now_iso()
    cid = f"camp-{uuid4().hex[:8]}"
    item = {
        "PK": f"TENANT#{ctx.tenant_id}#CAMP#{cid}",
        "SK": "META",
        "GSI1PK": f"TENANT#{ctx.tenant_id}#CAMP_LIST#ACTIVE",
        "GSI1SK": f"UPDATED#{now}#CAMP#{cid}",
        "entityType": "CAMPAIGN",
        "campaignId": cid,
        "tenantId": ctx.tenant_id,
        "name": payload.name,
        "description": payload.description,
        "region": payload.region,
        "startDate": payload.start_date,
        "endDate": payload.end_date,
        "targetBeneficiaries": payload.target_beneficiaries,
        "status": "ACTIVE",
        "synthetic": False,
        "version": 1,
        "createdAt": now,
        "updatedAt": now,
        "createdBy": ctx.sub,
    }
    repo.put_item(item, condition_expression="attribute_not_exists(PK) AND attribute_not_exists(SK)")
    record_audit_event(
        repo,
        tenant_id=ctx.tenant_id,
        campaign_id=cid,
        actor=ctx.sub,
        actor_role="Coordinator",
        event_type="CampaignCreated",
        stage="INIT",
        correlation_id=req_id,
        after_ref=f"CAMP#{cid}#v1",
        source_version=1,
        details={"name": payload.name, "region": payload.region},
    )
    return success_response(
        data={"campaign": item},
        message="Campaign created",
        request_id=req_id,
        status_code=201,
    )


@router.get("/campaigns")
def list_campaigns(
    request: Request,
    status: str = Query(default="ACTIVE"),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    ctx: AuthContext = Depends(require_roles("Coordinator", "Volunteer", "Auditor")),
    repo: Repository = Depends(get_repository),
):
    """List tenant campaigns filtered by status via GSI1."""
    items, next_cursor = repo.query(
        pk_value=f"TENANT#{ctx.tenant_id}#CAMP_LIST#{status}",
        index_name="GSI1",
        limit=limit,
        cursor=cursor,
        scan_forward=False,
    )
    return success_response(
        data={"items": items, "nextCursor": next_cursor},
        message="Campaigns retrieved",
        request_id=get_request_id(request),
    )


@router.get("/campaigns/{campaign_id}")
def get_campaign_details(
    request: Request,
    campaign_id: str,
    ctx: AuthContext = Depends(require_roles("Coordinator", "Volunteer", "Auditor")),
    repo: Repository = Depends(get_repository),
):
    """Get campaign details and live operational KPIs."""
    campaign = authorize_campaign_access(repo, ctx, campaign_id)
    tid = ctx.tenant_id
    shelters, _ = repo.query(f"TENANT#{tid}#CAMP#{campaign_id}#TYPE#SHELTER", index_name="GSI1")
    centres, _ = repo.query(f"TENANT#{tid}#CAMP#{campaign_id}#TYPE#CENTRE", index_name="GSI1")
    volunteers, _ = repo.query(f"TENANT#{tid}#CAMP#{campaign_id}#TYPE#VOL", index_name="GSI1")
    bundles, _ = repo.query(f"TENANT#{tid}#CAMP#{campaign_id}#TYPE#BUNDLE", index_name="GSI1")
    plans, _ = repo.query(f"TENANT#{tid}#CAMP#{campaign_id}#TYPE#PLAN", index_name="GSI1")

    stats = {
        "shelterCount": len(shelters),
        "centreCount": len(centres),
        "volunteerCount": len(volunteers),
        "bundleCount": len(bundles),
        "totalDemand": sum(int(s.get("requiredBlankets", 0)) for s in shelters),
        "totalShortage": sum(int(s.get("shortage", 0)) for s in shelters),
        "totalCentreStock": sum(int(c.get("availableBlankets", 0)) for c in centres),
        "activePlanCount": len(plans),
    }
    return success_response(
        data={"campaign": campaign, "stats": stats},
        message="Campaign details retrieved",
        request_id=get_request_id(request),
    )
