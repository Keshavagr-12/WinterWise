"""Isolated automated-test campaign fixture. NEVER imported by production code or API routes."""

from __future__ import annotations

from typing import Any

from backend.shared.database import Repository
from backend.shared.validation import (
    BundleStatus,
    UrgencyLevel,
    compute_shelter_priority_score,
    compute_shelter_shortage,
    utc_now_iso,
)


def populate_test_campaign_fixture(
    repo: Repository,
    tenant_id: str,
    campaign_id: str = "camp-test-ops",
    actor_sub: str = "test-coord",
) -> dict[str, Any]:
    """
    Populate a deterministic multi-node logistics campaign inside isolated test storage:
    - 5 shelters (total demand = 500 blankets)
    - 3 collection centres (total stock = 600 blankets across 12 bundles of 50)
    - 8 volunteers & 10 routes
    """
    now = utc_now_iso()
    pk_camp = f"TENANT#{tenant_id}#CAMP#{campaign_id}"

    existing = repo.get_item(pk_camp, "META")
    if existing is not None:
        return {
            "campaignId": campaign_id,
            "alreadySeeded": True,
            "blanketsAvailable": 600,
            "initialDemand": 500,
            "shelters": 5,
            "centres": 3,
            "volunteers": 8,
            "fixture": True,
        }

    campaign = {
        "PK": pk_camp,
        "SK": "META",
        "GSI1PK": f"TENANT#{tenant_id}#CAMP_LIST#ACTIVE",
        "GSI1SK": f"UPDATED#{now}#CAMP#{campaign_id}",
        "entityType": "CAMPAIGN",
        "campaignId": campaign_id,
        "tenantId": tenant_id,
        "name": "North Zone Relief Test Campaign",
        "description": "Automated integration test fixture for allocation & recovery testing.",
        "region": "North Zone",
        "startDate": "2026-12-17",
        "endDate": "2026-12-24",
        "targetBeneficiaries": 500,
        "status": "ACTIVE",
        "dataSource": "TEST_FIXTURE",
        "version": 1,
        "createdAt": now,
        "updatedAt": now,
        "createdBy": actor_sub,
    }
    repo.put_item(campaign)

    centres = [
        ("ctr-north", "North Depot Hub", "North Sector", 28.6675, 77.2282, 250),
        ("ctr-central", "Central Depot", "Central Sector", 28.6315, 77.2167, 200),
        ("ctr-south", "South Logistics Hub", "South Sector", 28.5355, 77.2732, 150),
    ]
    for cid, name, loc, lat, lng, stock in centres:
        repo.put_item(
            {
                "PK": pk_camp,
                "SK": f"CENTRE#{cid}",
                "GSI1PK": f"TENANT#{tenant_id}#CAMP#{campaign_id}#TYPE#CENTRE",
                "GSI1SK": f"CENTRE#{cid}",
                "entityType": "CENTRE",
                "centreId": cid,
                "campaignId": campaign_id,
                "tenantId": tenant_id,
                "name": name,
                "location": loc,
                "lat": lat,
                "lng": lng,
                "storageCapacity": 1000,
                "availableBlankets": stock,
                "reservedBlankets": 0,
                "dispatchedBlankets": 0,
                "deliveredBlankets": 0,
                "damagedBlankets": 0,
                "operationalStatus": "OPEN",
                "dataSource": "TEST_FIXTURE",
                "version": 1,
                "createdAt": now,
                "updatedAt": now,
            }
        )

    bundle_specs = [("ctr-north", 5), ("ctr-central", 4), ("ctr-south", 3)]
    bundle_idx = 1
    for cid, count in bundle_specs:
        for _ in range(count):
            bid = f"bnd-{bundle_idx:03d}"
            bundle_idx += 1
            repo.put_item(
                {
                    "PK": pk_camp,
                    "SK": f"BUNDLE#{bid}",
                    "GSI1PK": f"TENANT#{tenant_id}#CAMP#{campaign_id}#TYPE#BUNDLE",
                    "GSI1SK": f"BUNDLE#{bid}",
                    "GSI2PK": f"TENANT#{tenant_id}#BUNDLE_STATUS#{BundleStatus.AVAILABLE.value}",
                    "GSI2SK": f"EXPIRES#9999-12-31T23:59:59+00:00#BUNDLE#{bid}",
                    "entityType": "BUNDLE",
                    "bundleId": bid,
                    "centreId": cid,
                    "batchId": f"batch-{cid}",
                    "campaignId": campaign_id,
                    "tenantId": tenant_id,
                    "quantity": 50,
                    "status": BundleStatus.AVAILABLE.value,
                    "reservedByVolunteerId": None,
                    "claimedByVolunteerId": None,
                    "reservationExpiresAtEpoch": None,
                    "dataSource": "TEST_FIXTURE",
                    "version": 1,
                    "createdAt": now,
                    "updatedAt": now,
                }
            )

    shelters = [
        ("shl-01", "Shelter Alpha", "Sector 1", 28.6612, 77.2435, 130, 130, 0, UrgencyLevel.CRITICAL, 90),
        ("shl-02", "Shelter Beta", "Sector 2", 28.5919, 77.2512, 110, 110, 0, UrgencyLevel.HIGH, 120),
        ("shl-03", "Shelter Gamma", "Sector 3", 28.6469, 77.3160, 100, 100, 0, UrgencyLevel.CRITICAL, 105),
        ("shl-04", "Shelter Delta", "Sector 4", 28.5882, 77.2591, 90, 90, 0, UrgencyLevel.MEDIUM, 150),
        ("shl-05", "Shelter Epsilon", "Sector 5", 28.5672, 77.2100, 70, 70, 0, UrgencyLevel.HIGH, 135),
    ]
    for sid, name, loc, lat, lng, ben, req, cur_stock, urg, deadline in shelters:
        shortage, overstock = compute_shelter_shortage(req, cur_stock)
        prio = compute_shelter_priority_score(urg, shortage, deadline)
        repo.put_item(
            {
                "PK": pk_camp,
                "SK": f"SHELTER#{sid}",
                "GSI1PK": f"TENANT#{tenant_id}#CAMP#{campaign_id}#TYPE#SHELTER",
                "GSI1SK": f"SHELTER#{sid}",
                "entityType": "SHELTER",
                "shelterId": sid,
                "campaignId": campaign_id,
                "tenantId": tenant_id,
                "name": name,
                "location": loc,
                "lat": lat,
                "lng": lng,
                "beneficiaries": ben,
                "capacity": ben + 50,
                "requiredBlankets": req,
                "currentStock": cur_stock,
                "minimumStockLevel": 20,
                "shortage": shortage,
                "overstock": overstock,
                "urgency": urg.value,
                "priorityScore": prio,
                "accessibilityNeeds": "Road & footpath access",
                "deadlineMinutes": deadline,
                "deliveryStatus": "PENDING",
                "contactHandle": f"lead-{sid}",
                "dataSource": "TEST_FIXTURE",
                "version": 1,
                "createdAt": now,
                "updatedAt": now,
            }
        )

    volunteers = [
        ("vol-ravi", "Volunteer 1", "Rail Link A", "TRAIN", 140, 2, [0, 1, 2, 3], "12951", "NDLS"),
        ("vol-ananya", "Volunteer 2", "Hub North", "VAN", 150, 2, [0, 1, 2, 3], None, None),
        ("vol-arjun", "Volunteer 3", "Central Hub", "VAN", 140, 2, [0, 1, 2, 3], None, None),
        ("vol-meera", "Volunteer 4", "South Hub", "VAN", 130, 2, [0, 1, 2, 3], None, None),
        ("vol-kabir", "Volunteer 5", "Station NDLS", "TRAIN", 120, 2, [0, 1, 2, 3], "12302", "HWH"),
        ("vol-priya", "Volunteer 6", "South Bike", "BIKE", 80, 3, [0, 1, 2, 3], None, None),
        ("vol-dev", "Volunteer 7", "East Van", "VAN", 130, 2, [0, 1, 2, 3], None, None),
        ("vol-sana", "Volunteer 8", "Zone South", "VAN", 120, 2, [0, 1, 2, 3], None, None),
    ]
    for vid, handle, loc, mode, cap, trips, slots, train_no, station in volunteers:
        repo.put_item(
            {
                "PK": pk_camp,
                "SK": f"VOL#{vid}",
                "GSI1PK": f"TENANT#{tenant_id}#CAMP#{campaign_id}#TYPE#VOL",
                "GSI1SK": f"VOL#{vid}",
                "entityType": "VOLUNTEER",
                "volunteerId": vid,
                "campaignId": campaign_id,
                "tenantId": tenant_id,
                "nameHandle": handle,
                "startLocation": loc,
                "transportMode": mode,
                "carryingCapacity": cap,
                "maxTripsDay": trips,
                "availabilitySlots": slots,
                "assignedTrainNumber": train_no,
                "boardingStationCode": station,
                "verificationStatus": "VERIFIED",
                "status": "AVAILABLE",
                "dataSource": "TEST_FIXTURE",
                "version": 1,
                "createdAt": now,
                "updatedAt": now,
            }
        )

    routes = [
        ("rte-01", "ctr-north", "shl-01", "veh-van-1", 150, 25),
        ("rte-02", "ctr-north", "shl-03", "veh-rail-1", 140, 35),
        ("rte-03", "ctr-central", "shl-02", "veh-van-2", 140, 30),
        ("rte-04", "ctr-central", "shl-03", "veh-van-3", 130, 40),
        ("rte-05", "ctr-central", "shl-04", "veh-van-2", 140, 35),
        ("rte-06", "ctr-south", "shl-04", "veh-van-4", 130, 25),
        ("rte-07", "ctr-south", "shl-05", "veh-van-4", 130, 20),
        ("rte-08", "ctr-north", "shl-02", "veh-van-1", 150, 45),
        ("rte-09", "ctr-south", "shl-02", "veh-van-5", 120, 30),
        ("rte-10", "ctr-central", "shl-05", "veh-bike-1", 80, 35),
    ]
    for rid, cid, sid, veh_id, veh_cap, travel_min in routes:
        repo.put_item(
            {
                "PK": pk_camp,
                "SK": f"ROUTE#{rid}",
                "GSI1PK": f"TENANT#{tenant_id}#CAMP#{campaign_id}#TYPE#ROUTE",
                "GSI1SK": f"ROUTE#{rid}",
                "entityType": "ROUTE",
                "routeId": rid,
                "centreId": cid,
                "shelterId": sid,
                "vehicleId": veh_id,
                "vehicleCapacity": veh_cap,
                "travelMinutes": travel_min,
                "enabled": True,
                "campaignId": campaign_id,
                "tenantId": tenant_id,
                "dataSource": "TEST_FIXTURE",
                "version": 1,
                "createdAt": now,
                "updatedAt": now,
            }
        )

    return {
        "campaignId": campaign_id,
        "alreadySeeded": False,
        "blanketsAvailable": 600,
        "initialDemand": 500,
        "shelters": 5,
        "centres": 3,
        "volunteers": 8,
        "routes": len(routes),
        "fixture": True,
    }
