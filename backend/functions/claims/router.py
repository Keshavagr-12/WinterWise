"""Atomic bundle reservation, claim, release, pickup, delivery, and cancellation."""

import time
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, Request

from backend.functions.audit.router import build_audit_item
from backend.shared.auth import AuthContext, Permission, require_permission
from backend.shared.config import Settings, get_settings
from backend.shared.database import (
    Repository,
    TransactionCanceledDomainError,
    TxOperation,
    get_repository,
)
from backend.shared.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationDomainError,
    get_request_id,
    success_response,
)
from backend.shared.idempotency import (
    compute_idempotency_key_hash,
    compute_request_hash,
)
from backend.shared.security import authorize_campaign_access, resolve_volunteer_actor
from backend.shared.validation import BundleStatus, ClaimAction, ClaimRequest, utc_now_iso

router = APIRouter(tags=["Claims"])


def _expiry_iso(epoch_seconds: float) -> str:
    return datetime.fromtimestamp(epoch_seconds, tz=timezone.utc).isoformat()


def _validate_transition(
    bundle: dict[str, Any],
    action: ClaimAction,
    actor_vol_id: str,
    is_coordinator: bool,
    now_epoch: float,
) -> tuple[BundleStatus, dict[str, Any]]:
    cur_status = BundleStatus(bundle["status"])
    reserved_by = bundle.get("reservedByVolunteerId")
    claimed_by = bundle.get("claimedByVolunteerId")
    res_exp = bundle.get("reservationExpiresAtEpoch")
    is_reserved_active = (
        cur_status == BundleStatus.RESERVED
        and res_exp is not None
        and float(res_exp) > now_epoch
    )

    if action == ClaimAction.RESERVE:
        if cur_status == BundleStatus.AVAILABLE or (
            cur_status == BundleStatus.RESERVED and not is_reserved_active
        ):
            exp_epoch = int(now_epoch) + 900
            return BundleStatus.RESERVED, {
                "reservedByVolunteerId": actor_vol_id,
                "claimedByVolunteerId": None,
                "reservationExpiresAtEpoch": exp_epoch,
                "GSI2PK": f"TENANT#{bundle['tenantId']}#BUNDLE_STATUS#{BundleStatus.RESERVED.value}",
                "GSI2SK": f"EXPIRES#{_expiry_iso(exp_epoch)}#BUNDLE#{bundle['bundleId']}",
            }
        raise ConflictError(
            f"Bundle '{bundle['bundleId']}' cannot be reserved from status {cur_status.value}",
            code="BUNDLE_NOT_RESERVABLE",
        )

    if action == ClaimAction.CLAIM:
        if cur_status == BundleStatus.AVAILABLE or (
            cur_status == BundleStatus.RESERVED and not is_reserved_active
        ):
            pass
        elif cur_status == BundleStatus.RESERVED and is_reserved_active:
            if reserved_by != actor_vol_id:
                raise ConflictError(
                    "Bundle is actively reserved by another volunteer",
                    code="RESERVATION_OWNED_BY_ANOTHER_VOLUNTEER",
                )
        else:
            raise ConflictError(
                f"Bundle '{bundle['bundleId']}' already in status {cur_status.value}",
                code="BUNDLE_CLAIM_CONFLICT",
            )
        return BundleStatus.CLAIMED, {
            "reservedByVolunteerId": reserved_by or actor_vol_id,
            "claimedByVolunteerId": actor_vol_id,
            "reservationExpiresAtEpoch": None,
            "GSI2PK": f"TENANT#{bundle['tenantId']}#BUNDLE_STATUS#{BundleStatus.CLAIMED.value}",
            "GSI2SK": f"EXPIRES#9999-12-31T23:59:59+00:00#BUNDLE#{bundle['bundleId']}",
        }

    if action == ClaimAction.RELEASE:
        if cur_status != BundleStatus.RESERVED:
            raise ConflictError("Only RESERVED bundles can be released", code="INVALID_TRANSITION")
        if not is_coordinator and reserved_by != actor_vol_id:
            raise ForbiddenError("Cannot release another volunteer's reservation")
        return BundleStatus.AVAILABLE, {
            "reservedByVolunteerId": None,
            "claimedByVolunteerId": None,
            "reservationExpiresAtEpoch": None,
            "GSI2PK": f"TENANT#{bundle['tenantId']}#BUNDLE_STATUS#{BundleStatus.AVAILABLE.value}",
            "GSI2SK": f"EXPIRES#9999-12-31T23:59:59+00:00#BUNDLE#{bundle['bundleId']}",
        }

    if action == ClaimAction.PICK_UP:
        if cur_status != BundleStatus.CLAIMED:
            raise ConflictError("Only CLAIMED bundles can be picked up", code="INVALID_TRANSITION")
        if not is_coordinator and claimed_by != actor_vol_id:
            raise ForbiddenError("Only the claiming volunteer can pick up this bundle")
        return BundleStatus.PICKED_UP, {
            "GSI2PK": f"TENANT#{bundle['tenantId']}#BUNDLE_STATUS#{BundleStatus.PICKED_UP.value}",
            "GSI2SK": f"EXPIRES#9999-12-31T23:59:59+00:00#BUNDLE#{bundle['bundleId']}",
        }

    if action == ClaimAction.DELIVER:
        if cur_status != BundleStatus.PICKED_UP:
            raise ConflictError("Only PICKED_UP bundles can be delivered", code="INVALID_TRANSITION")
        if not is_coordinator and claimed_by != actor_vol_id:
            raise ForbiddenError("Only the claiming volunteer can mark delivery")
        return BundleStatus.DELIVERED, {
            "GSI2PK": f"TENANT#{bundle['tenantId']}#BUNDLE_STATUS#{BundleStatus.DELIVERED.value}",
            "GSI2SK": f"EXPIRES#9999-12-31T23:59:59+00:00#BUNDLE#{bundle['bundleId']}",
        }

    if action == ClaimAction.CANCEL:
        if not is_coordinator:
            raise ForbiddenError("Only Coordinators can cancel bundles")
        if cur_status not in {BundleStatus.AVAILABLE, BundleStatus.RESERVED, BundleStatus.CLAIMED}:
            raise ConflictError(
                f"Cannot cancel bundle in status {cur_status.value}",
                code="INVALID_TRANSITION",
            )
        return BundleStatus.CANCELLED, {
            "reservationExpiresAtEpoch": None,
            "GSI2PK": f"TENANT#{bundle['tenantId']}#BUNDLE_STATUS#{BundleStatus.CANCELLED.value}",
            "GSI2SK": f"EXPIRES#9999-12-31T23:59:59+00:00#BUNDLE#{bundle['bundleId']}",
        }

    raise ValidationDomainError("Unsupported claim action")


@router.post("/claims")
def claim_or_transition_bundle(
    request: Request,
    payload: ClaimRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(require_permission(Permission.CLAIM_BUNDLE)),
    repo: Repository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
):
    """Execute atomic bundle reserve/claim/release/pickup/deliver/cancel with idempotency."""
    if not idempotency_key or not idempotency_key.strip():
        raise ValidationDomainError("Idempotency-Key header is required", code="MISSING_IDEMPOTENCY_KEY")

    req_id = get_request_id(request)
    authorize_campaign_access(repo, ctx, payload.campaign_id)
    actor_vol_id = resolve_volunteer_actor(repo, ctx, payload.campaign_id, payload.volunteer_id)

    key_hash = compute_idempotency_key_hash(f"CLAIM:{ctx.tenant_id}:{payload.campaign_id}", idempotency_key)
    idemp_pk = f"TENANT#{ctx.tenant_id}#IDEMP#{key_hash}"
    req_hash = compute_request_hash(payload.model_dump(by_alias=True))

    existing_idemp = repo.get_item(idemp_pk, "REQ", consistent_read=True)
    if existing_idemp is not None:
        if existing_idemp.get("requestHash") != req_hash:
            raise ConflictError(
                "Idempotency-Key reused with a different request payload",
                code="IDEMPOTENCY_CONFLICT",
            )
        return success_response(
            data=existing_idemp["responseData"],
            message="Idempotent claim replay returned",
            request_id=req_id,
        )

    pk_camp = f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}"
    bundle_sk = f"BUNDLE#{payload.bundle_id}"
    bundle = repo.get_item(pk_camp, bundle_sk, consistent_read=True)
    if bundle is None:
        raise NotFoundError(f"Bundle '{payload.bundle_id}' not found")

    if int(bundle.get("version", 0)) != payload.expected_version:
        raise ConflictError(
            f"Bundle version conflict (expected {payload.expected_version}, found {bundle.get('version')})",
            code="VERSION_CONFLICT",
        )

    now_epoch = time.time()
    new_status, field_updates = _validate_transition(
        bundle=bundle,
        action=payload.action,
        actor_vol_id=actor_vol_id,
        is_coordinator=("Coordinator" in ctx.roles),
        now_epoch=now_epoch,
    )

    now_iso = utc_now_iso()
    new_version = payload.expected_version + 1
    claim_id = f"clm-{uuid4().hex[:10]}"

    bundle_updates = {
        **field_updates,
        "status": new_status.value,
        "version": new_version,
        "updatedAt": now_iso,
        "lastClaimId": claim_id,
    }

    response_data = {
        "claimId": claim_id,
        "bundleId": payload.bundle_id,
        "campaignId": payload.campaign_id,
        "action": payload.action.value,
        "status": new_status.value,
        "volunteerId": actor_vol_id,
        "version": new_version,
    }

    audit_item = build_audit_item(
        tenant_id=ctx.tenant_id,
        campaign_id=payload.campaign_id,
        actor=ctx.sub,
        actor_role="Coordinator" if "Coordinator" in ctx.roles else "Volunteer",
        event_type=f"Bundle{payload.action.value.title().replace('_', '')}",
        stage="CLAIM",
        correlation_id=req_id,
        before_ref=f"{bundle_sk}#v{payload.expected_version}",
        after_ref=f"{bundle_sk}#v{new_version}",
        source_version=new_version,
        details=response_data,
    )

    idemp_item = {
        "PK": idemp_pk,
        "SK": "REQ",
        "requestHash": req_hash,
        "responseData": response_data,
        "createdAt": now_iso,
        "expiresAtEpoch": int(now_epoch) + 86400,
    }

    expected_status = bundle["status"]
    expected_ver = payload.expected_version

    def _bundle_cond(cur: dict[str, Any] | None) -> bool:
        if cur is None:
            return False
        if int(cur.get("version", 0)) != expected_ver or cur.get("status") != expected_status:
            return False
        if payload.action == ClaimAction.CLAIM and cur.get("status") == BundleStatus.RESERVED.value:
            exp = cur.get("reservationExpiresAtEpoch")
            if exp is not None and float(exp) > time.time():
                return cur.get("reservedByVolunteerId") == actor_vol_id
        return True

    # Adjust centre reserved/available counters when claiming/reserving/releasing
    centre_sk = f"CENTRE#{bundle['centreId']}"
    centre = repo.get_item(pk_camp, centre_sk, consistent_read=True)
    tx_ops = [
        TxOperation(
            op="Update",
            pk=pk_camp,
            sk=bundle_sk,
            updates=bundle_updates,
            condition=_bundle_cond,
            condition_expression="version = :expVer AND #st = :expStatus",
            expr_attr_names={"#st": "status"},
            expr_attr_values={":expVer": expected_ver, ":expStatus": expected_status},
        ),
        TxOperation(
            op="Put",
            pk=idemp_pk,
            sk="REQ",
            item=idemp_item,
            condition_expression="attribute_not_exists(PK)",
        ),
        TxOperation(
            op="Put",
            pk=audit_item["PK"],
            sk=audit_item["SK"],
            item=audit_item,
            condition_expression="attribute_not_exists(PK)",
        ),
    ]

    if centre is not None and payload.action in {ClaimAction.RESERVE, ClaimAction.CLAIM, ClaimAction.RELEASE}:
        qty = int(bundle.get("quantity", 0))
        c_avail = int(centre.get("availableBlankets", 0))
        c_res = int(centre.get("reservedBlankets", 0))
        c_disp = int(centre.get("dispatchedBlankets", 0))
        c_ver = int(centre.get("version", 1))
        if expected_status == BundleStatus.AVAILABLE.value and payload.action == ClaimAction.RESERVE:
            c_avail = max(0, c_avail - qty)
            c_res += qty
        elif expected_status == BundleStatus.AVAILABLE.value and payload.action == ClaimAction.CLAIM:
            c_avail = max(0, c_avail - qty)
            c_disp += qty
        elif expected_status == BundleStatus.RESERVED.value and payload.action == ClaimAction.CLAIM:
            c_res = max(0, c_res - qty)
            c_disp += qty
        elif expected_status == BundleStatus.RESERVED.value and payload.action == ClaimAction.RELEASE:
            c_res = max(0, c_res - qty)
            c_avail += qty
        tx_ops.append(
            TxOperation(
                op="Update",
                pk=pk_camp,
                sk=centre_sk,
                updates={
                    "availableBlankets": c_avail,
                    "reservedBlankets": c_res,
                    "dispatchedBlankets": c_disp,
                    "version": c_ver + 1,
                    "updatedAt": now_iso,
                },
                condition=lambda cur: cur is not None and int(cur.get("version", 0)) == c_ver,
                condition_expression="version = :cVer",
                expr_attr_values={":cVer": c_ver},
            )
        )

    try:
        repo.transact_write(tx_ops)
    except TransactionCanceledDomainError as exc:
        # Check if an identical concurrent idempotent request won the race
        raced_idemp = repo.get_item(idemp_pk, "REQ", consistent_read=True)
        if raced_idemp is not None and raced_idemp.get("requestHash") == req_hash:
            return success_response(
                data=raced_idemp["responseData"],
                message="Idempotent claim replay returned",
                request_id=req_id,
            )
        raise ConflictError(
            "Bundle claim conflicted with a concurrent update",
            code="BUNDLE_CLAIM_CONFLICT",
        ) from exc

    return success_response(
        data=response_data,
        message=f"Bundle {payload.action.value} completed",
        request_id=req_id,
    )
