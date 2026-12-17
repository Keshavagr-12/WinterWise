"""Centralized authorization helpers: tenant isolation, resource ownership, and separation of duties."""

from __future__ import annotations

from typing import Any

from backend.shared.auth import AuthContext, Permission, Role
from backend.shared.config import Settings, get_settings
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


def authorize_facility_scope(ctx: AuthContext, facility_id: str) -> None:
    """
    If caller is scoped to specific shelters or collection centres (SHELTER_MANAGER /
    COLLECTION_CENTRE_MANAGER with custom:facilityScopes), deny access outside assigned IDs.
    """
    if ctx.is_admin_or_coordinator:
        return
    if (
        Role.SHELTER_MANAGER.value in ctx.roles
        or Role.COLLECTION_CENTRE_MANAGER.value in ctx.roles
    ) and ctx.facility_scope_ids:
        if facility_id not in ctx.facility_scope_ids:
            raise ForbiddenError(
                f"Access denied: facility '{facility_id}' is outside your assigned operational scope"
            )


def enforce_separation_of_duties(
    ctx: AuthContext,
    initiator_sub: str | None,
    settings: Settings | None = None,
    campaign: dict[str, Any] | None = None,
) -> None:
    """
    Prevent self-approval of recovery actions when separation-of-duties policy is active
    (always active in staging/prod/aws, when REQUIRE_SEPARATION_OF_DUTIES=true, or per-campaign).
    """
    cfg = settings or get_settings()
    policy_active = (
        cfg.is_production_like
        or cfg.require_separation_of_duties
        or bool((campaign or {}).get("requireSeparationOfDuties"))
    )
    if policy_active and initiator_sub and initiator_sub == ctx.sub:
        if Role.SUPER_ADMIN.value not in ctx.roles:
            raise ForbiddenError(
                "Separation of duties violation: initiator cannot approve their own recovery action",
                code="SEPARATION_OF_DUTIES_VIOLATION",
            )


def require_authorizer_permission(ctx: AuthContext, permission: Permission) -> None:
    """Programmatic permission check outside FastAPI Depends."""
    if not ctx.has_permission(permission):
        raise ForbiddenError(f"Permission required: {permission.value}")


def resolve_volunteer_actor(
    repo: Repository,
    ctx: AuthContext,
    campaign_id: str,
    requested_volunteer_id: str | None,
) -> str:
    """
    Bind VOLUNTEER callers strictly to their server-side volunteerId.
    Authorized coordinators/managers may act on a valid campaign volunteer.
    """
    pk = f"TENANT#{ctx.tenant_id}#CAMP#{campaign_id}"
    if ctx.has_any_role(
        (
            Role.SUPER_ADMIN.value,
            Role.OPERATIONS_ADMIN.value,
            Role.LOGISTICS_MANAGER.value,
            Role.VOLUNTEER_COORDINATOR.value,
        )
    ):
        target_vid = requested_volunteer_id or ctx.volunteer_id
        if not target_vid:
            raise ForbiddenError("Volunteer ID is required")
        vol = repo.get_item(pk, f"VOL#{target_vid}")
        if vol is None:
            raise NotFoundError(f"Volunteer '{target_vid}' not found in campaign")
        return target_vid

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
