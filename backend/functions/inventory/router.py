"""Donation batch and tracked blanket bundle inventory endpoints."""

from uuid import uuid4

from fastapi import APIRouter, Depends, Query, Request

from backend.functions.audit.router import build_audit_item, record_audit_event
from backend.shared.auth import AuthContext, Permission, require_permission
from backend.shared.database import (
    ConditionalCheckFailedError,
    Repository,
    TxOperation,
    get_repository,
)
from backend.shared.errors import ConflictError, NotFoundError, ValidationDomainError, get_request_id, success_response
from backend.shared.security import authorize_campaign_access, authorize_facility_scope
from backend.shared.validation import (
    BundleBatchCreateRequest,
    BundleStatus,
    CollectionCentreCreateRequest,
    DataProvenanceTag,
    InventoryReconcileRequest,
    utc_now_iso,
)

router = APIRouter(tags=["Inventory"])


@router.post("/inventory/bundles")
def create_inventory_bundles(
    request: Request,
    payload: BundleBatchCreateRequest,
    ctx: AuthContext = Depends(require_permission(Permission.INVENTORY_MANAGE)),
    repo: Repository = Depends(get_repository),
):
    """Create a donation batch and tracked AVAILABLE bundles atomically."""
    authorize_campaign_access(repo, ctx, payload.campaign_id)
    req_id = get_request_id(request)
    pk_camp = f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}"
    centre = repo.get_item(pk_camp, f"CENTRE#{payload.centre_id}", consistent_read=True)
    if centre is None:
        raise NotFoundError(f"Collection centre '{payload.centre_id}' not found")

    now = utc_now_iso()
    batch_id = f"batch-{uuid4().hex[:8]}"
    added_blankets = payload.bundle_count * payload.blankets_per_bundle
    cur_ver = int(centre["version"])
    new_avail = int(centre.get("availableBlankets", 0)) + added_blankets

    tx_ops: list[TxOperation] = [
        TxOperation(
            op="Update",
            pk=pk_camp,
            sk=f"CENTRE#{payload.centre_id}",
            updates={
                "availableBlankets": new_avail,
                "version": cur_ver + 1,
                "updatedAt": now,
            },
            condition=lambda cur: cur is not None and int(cur.get("version", 0)) == cur_ver,
            condition_expression="version = :expectedVer",
            expr_attr_values={":expectedVer": cur_ver},
        ),
        TxOperation(
            op="Put",
            pk=pk_camp,
            sk=f"BATCH#{batch_id}",
            item={
                "PK": pk_camp,
                "SK": f"BATCH#{batch_id}",
                "GSI1PK": f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}#TYPE#BATCH",
                "GSI1SK": f"BATCH#{batch_id}",
                "entityType": "DONATION_BATCH",
                "batchId": batch_id,
                "centreId": payload.centre_id,
                "campaignId": payload.campaign_id,
                "tenantId": ctx.tenant_id,
                "label": payload.batch_label,
                "bundleCount": payload.bundle_count,
                "totalBlankets": added_blankets,
                "createdAt": now,
            },
            condition_expression="attribute_not_exists(PK)",
        ),
    ]

    created_bundles = []
    for _ in range(payload.bundle_count):
        bid = f"bnd-{uuid4().hex[:8]}"
        bundle_item = {
            "PK": pk_camp,
            "SK": f"BUNDLE#{bid}",
            "GSI1PK": f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}#TYPE#BUNDLE",
            "GSI1SK": f"BUNDLE#{bid}",
            "GSI2PK": f"TENANT#{ctx.tenant_id}#BUNDLE_STATUS#{BundleStatus.AVAILABLE.value}",
            "GSI2SK": f"EXPIRES#9999-12-31T23:59:59+00:00#BUNDLE#{bid}",
            "entityType": "BUNDLE",
            "bundleId": bid,
            "centreId": payload.centre_id,
            "batchId": batch_id,
            "campaignId": payload.campaign_id,
            "tenantId": ctx.tenant_id,
            "quantity": payload.blankets_per_bundle,
            "status": BundleStatus.AVAILABLE.value,
            "reservedByVolunteerId": None,
            "claimedByVolunteerId": None,
            "reservationExpiresAtEpoch": None,
            "synthetic": False,
            "version": 1,
            "createdAt": now,
            "updatedAt": now,
        }
        created_bundles.append(bundle_item)
        tx_ops.append(
            TxOperation(
                op="Put",
                pk=pk_camp,
                sk=f"BUNDLE#{bid}",
                item=bundle_item,
                condition_expression="attribute_not_exists(PK)",
            )
        )

    audit_item = build_audit_item(
        tenant_id=ctx.tenant_id,
        campaign_id=payload.campaign_id,
        actor=ctx.sub,
        actor_role="Coordinator",
        event_type="InventoryBundlesAdded",
        stage="INVENTORY",
        correlation_id=req_id,
        after_ref=f"BATCH#{batch_id}",
        source_version=cur_ver + 1,
        details={"centreId": payload.centre_id, "addedBlankets": added_blankets},
    )
    tx_ops.append(
        TxOperation(
            op="Put",
            pk=audit_item["PK"],
            sk=audit_item["SK"],
            item=audit_item,
            condition_expression="attribute_not_exists(PK)",
        )
    )

    repo.transact_write(tx_ops)
    return success_response(
        data={"batchId": batch_id, "bundles": created_bundles},
        message="Inventory bundles created",
        request_id=req_id,
        status_code=201,
    )


@router.get("/inventory")
def get_inventory(
    request: Request,
    campaignId: str = Query(min_length=2),
    ctx: AuthContext = Depends(require_permission(Permission.CAMPAIGN_READ)),
    repo: Repository = Depends(get_repository),
):
    """Retrieve collection centres and tracked bundles in the campaign."""
    authorize_campaign_access(repo, ctx, campaignId)
    tid = ctx.tenant_id
    centres, _ = repo.query(f"TENANT#{tid}#CAMP#{campaignId}#TYPE#CENTRE", index_name="GSI1")
    bundles, _ = repo.query(f"TENANT#{tid}#CAMP#{campaignId}#TYPE#BUNDLE", index_name="GSI1")

    counts = {s.value: 0 for s in BundleStatus}
    for b in bundles:
        st = b.get("status", BundleStatus.AVAILABLE.value)
        counts[st] = counts.get(st, 0) + int(b.get("quantity", 0))

    return success_response(
        data={
            "campaignId": campaignId,
            "centres": centres,
            "bundles": bundles,
            "summary": counts,
        },
        message="Inventory retrieved",
        request_id=get_request_id(request),
    )


@router.post("/inventory/centres")
def create_collection_centre(
    request: Request,
    payload: CollectionCentreCreateRequest,
    ctx: AuthContext = Depends(require_permission(Permission.CENTRE_MANAGE)),
    repo: Repository = Depends(get_repository),
):
    """Register a genuine operational collection centre within an authorized campaign."""
    authorize_campaign_access(repo, ctx, payload.campaign_id)
    req_id = get_request_id(request)
    now = utc_now_iso()
    cid = f"ctr-{uuid4().hex[:8]}"
    pk_camp = f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}"
    centre = {
        "PK": pk_camp,
        "SK": f"CENTRE#{cid}",
        "GSI1PK": f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}#TYPE#CENTRE",
        "GSI1SK": f"CENTRE#{cid}",
        "entityType": "CENTRE",
        "centreId": cid,
        "campaignId": payload.campaign_id,
        "tenantId": ctx.tenant_id,
        "name": payload.name,
        "location": payload.location,
        "lat": payload.lat,
        "lng": payload.lng,
        "storageCapacity": payload.storage_capacity,
        "receivedBlankets": payload.initial_blankets,
        "availableBlankets": payload.initial_blankets,
        "reservedBlankets": 0,
        "dispatchedBlankets": 0,
        "deliveredBlankets": 0,
        "damagedBlankets": 0,
        "operationalStatus": payload.operational_status,
        "dataSource": DataProvenanceTag.MANUALLY_ENTERED.value,
        "ownerSub": ctx.sub,
        "version": 1,
        "createdAt": now,
        "updatedAt": now,
    }
    repo.put_item(centre, condition_expression="attribute_not_exists(PK) AND attribute_not_exists(SK)")
    record_audit_event(
        repo,
        tenant_id=ctx.tenant_id,
        campaign_id=payload.campaign_id,
        actor=ctx.sub,
        actor_role=",".join(sorted(ctx.roles)),
        event_type="CollectionCentreRegistered",
        stage="SETUP",
        correlation_id=req_id,
        after_ref=f"CENTRE#{cid}#v1",
        source_version=1,
        details={"centreId": cid, "initialBlankets": payload.initial_blankets},
    )
    return success_response(
        data={"centre": centre},
        message="Collection centre registered",
        request_id=req_id,
        status_code=201,
    )


@router.post("/inventory/reconcile")
def reconcile_centre_inventory(
    request: Request,
    payload: InventoryReconcileRequest,
    ctx: AuthContext = Depends(require_permission(Permission.INVENTORY_RECONCILE)),
    repo: Repository = Depends(get_repository),
):
    """Perform optimistic-locked inventory reconciliation (received, damaged, delivered)."""
    authorize_campaign_access(repo, ctx, payload.campaign_id)
    authorize_facility_scope(ctx, payload.centre_id)
    req_id = get_request_id(request)
    pk_camp = f"TENANT#{ctx.tenant_id}#CAMP#{payload.campaign_id}"
    centre = repo.get_item(pk_camp, f"CENTRE#{payload.centre_id}", consistent_read=True)
    if centre is None:
        raise NotFoundError(f"Collection centre '{payload.centre_id}' not found")

    cur_ver = int(centre["version"])
    if cur_ver != payload.expected_version:
        raise ConflictError(
            f"Centre version conflict: expected {payload.expected_version}, found {cur_ver}",
            code="VERSION_CONFLICT",
        )
    new_avail = int(centre.get("availableBlankets", 0)) + payload.received_delta - payload.damaged_delta
    if new_avail < 0:
        raise ValidationDomainError("Damaged delta cannot exceed available stock at collection centre")

    new_received = int(centre.get("receivedBlankets", centre.get("availableBlankets", 0))) + payload.received_delta
    new_damaged = int(centre.get("damagedBlankets", 0)) + payload.damaged_delta
    new_delivered = int(centre.get("deliveredBlankets", 0)) + payload.delivered_delta
    now = utc_now_iso()

    try:
        updated = repo.update_item(
            pk=pk_camp,
            sk=f"CENTRE#{payload.centre_id}",
            updates={
                "receivedBlankets": new_received,
                "availableBlankets": new_avail,
                "damagedBlankets": new_damaged,
                "deliveredBlankets": new_delivered,
                "version": cur_ver + 1,
                "updatedAt": now,
            },
            condition_fn=lambda cur: cur is not None and int(cur.get("version", 0)) == cur_ver,
            condition_expression="version = :expVer",
            expr_attr_values={":expVer": cur_ver},
        )
    except ConditionalCheckFailedError as exc:
        raise ConflictError("Concurrent inventory update detected", code="VERSION_CONFLICT") from exc

    record_audit_event(
        repo,
        tenant_id=ctx.tenant_id,
        campaign_id=payload.campaign_id,
        actor=ctx.sub,
        actor_role=",".join(sorted(ctx.roles)),
        event_type="InventoryReconciled",
        stage="INVENTORY",
        correlation_id=req_id,
        before_ref=f"CENTRE#{payload.centre_id}#v{cur_ver}",
        after_ref=f"CENTRE#{payload.centre_id}#v{cur_ver + 1}",
        source_version=cur_ver + 1,
        details={
            "receivedDelta": payload.received_delta,
            "damagedDelta": payload.damaged_delta,
            "deliveredDelta": payload.delivered_delta,
            "notes": payload.notes,
        },
    )
    return success_response(
        data={"centre": updated},
        message="Inventory reconciled with optimistic concurrency protection",
        request_id=req_id,
    )
