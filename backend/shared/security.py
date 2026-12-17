"""Authorization helpers enforcing tenant, campaign, and volunteer ownership."""

from __future__ import annotations

from typing import Any

from backend.shared.auth import AuthContext
from backend.shared.database import Repository
from backend.shared.errors import ForbiddenError, NotFoundError


def authorize_campaign_access(
    repo: Repository,
    ctx: AuthContext,
    campaign_id: str,
) -> dict[str, Any]:
    """Verify campaign exists within the caller's verified tenant and return campaign META."""
    pk = f"TENANT#{ctx.tenant_id}#CAMP#{campaign_id}"
    campaign = repo.get_item(pk, "META")
    if campaign is None:
        raise NotFoundError(f"Campaign '{campaign_id}' not found in tenant")
    if campaign.get("tenantId") != ctx.tenant_id:
        raise ForbiddenError("Cross-tenant campaign access denied")
    return campaign


def resolve_volunteer_actor(
    repo: Repository,
    ctx: AuthContext,
    campaign_id: str,
    requested_volunteer_id: str | None,
) -> str:
    """
    Bind Volunteer callers strictly to their server-side volunteerId.
    Coordinators may specify a target volunteerId that exists in the campaign.
    """
    pk = f"TENANT#{ctx.tenant_id}#CAMP#{campaign_id}"
    if "Coordinator" in ctx.roles:
        target_vid = requested_volunteer_id or ctx.volunteer_id
        if not target_vid:
            raise ForbiddenError("Volunteer ID is required")
        vol = repo.get_item(pk, f"VOL#{target_vid}")
        if vol is None:
            raise NotFoundError(f"Volunteer '{target_vid}' not found in campaign")
        return target_vid

    # Volunteer caller: resolve server-side from JWT volunteer_id or sub mapping
    resolved_vid = ctx.volunteer_id
    if not resolved_vid:
        vols, _ = repo.query(
            pk_value=f"TENANT#{ctx.tenant_id}#CAMP#{campaign_id}#TYPE#VOL",
            index_name="GSI1",
        )
        for vol in vols:
            if vol.get("cognitoSub") == ctx.sub:
                resolved_vid = vol.get("volunteerId")
                break
    if not resolved_vid:
        raise ForbiddenError("Authenticated volunteer identity is not linked to a campaign volunteer")
    if requested_volunteer_id and requested_volunteer_id != resolved_vid:
        raise ForbiddenError("Volunteers cannot act on behalf of another volunteer")
    vol = repo.get_item(pk, f"VOL#{resolved_vid}")
    if vol is None:
        raise ForbiddenError("Volunteer does not belong to this campaign")
    return resolved_vid
