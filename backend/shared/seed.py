"""Deterministic synthetic demo seeder for Delhi Winter Relief 2026."""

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


def seed_delhi_winter_relief(
    repo: Repository,
    tenant_id: str,
    campaign_id: str = "camp-delhi-2026",
    actor_sub: str = "seed-coordinator",
) -> dict[str, Any]:
    """
    Seed reproducible synthetic Delhi Winter Relief 2026 scenario through the real Repository:
    - 5 shelters (total initial demand = 500 blankets)
    - 3 collection centres (total initial stock = 600 blankets across 12 bundles of 50)
    - 8 volunteers
    - Multiple vehicles and routes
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
        }

    campaign = {
        "PK": pk_camp,
        "SK": "META",
        "GSI1PK": f"TENANT#{tenant_id}#CAMP_LIST#ACTIVE",
        "GSI1SK": f"UPDATED#{now}#CAMP#{campaign_id}",
        "entityType": "CAMPAIGN",
        "campaignId": campaign_id,
        "tenantId": tenant_id,
        "name": "Delhi Winter Relief 2026",
        "description": "Synthetic demonstration campaign for winter blanket distribution & fog recovery.",
        "region": "Delhi NCR",
        "startDate": "2026-12-17",
        "endDate": "2026-12-24",
        "targetBeneficiaries": 500,
        "status": "ACTIVE",
        "synthetic": True,
        "version": 1,
        "createdAt": now,
        "updatedAt": now,
        "createdBy": actor_sub,
    }
    repo.put_item(campaign)

    centres = [
        ("ctr-north", "ISBT Kashmere Gate Hub", "Kashmere Gate, North Delhi", 28.6675, 77.2282, 250),
        ("ctr-central", "Connaught Relief Depot", "CP Block B, Central Delhi", 28.6315, 77.2167, 200),
        ("ctr-south", "Okhla Logistics Hub", "Okhla Phase II, South Delhi", 28.5355, 77.2732, 150),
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
                "availableBlankets": stock,
                "reservedBlankets": 0,
                "dispatchedBlankets": 0,
                "deliveredBlankets": 0,
                "damagedBlankets": 0,
                "synthetic": True,
                "version": 1,
                "createdAt": now,
                "updatedAt": now,
            }
        )

    # 12 bundles x 50 blankets = 600 blankets total
    bundle_specs = [
        ("ctr-north", 5),  # 250
        ("ctr-central", 4),  # 200
        ("ctr-south", 3),  # 150
    ]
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
                    "synthetic": True,
                    "version": 1,
                    "createdAt": now,
                    "updatedAt": now,
                }
            )

    # 5 shelters summing to 500 required blankets
    shelters = [
        (
            "shl-01", "Yamuna Ghat Night Shelter", "Yamuna Bazar",
            28.6612, 77.2435, 130, 130, 0, UrgencyLevel.CRITICAL, 90,
        ),
        (
            "shl-02", "Nizamuddin Rain Basera", "Nizamuddin East",
            28.5919, 77.2512, 110, 110, 0, UrgencyLevel.HIGH, 120,
        ),
        (
            "shl-03", "Anand Vihar Transit Camp", "Anand Vihar",
            28.6469, 77.3160, 100, 100, 0, UrgencyLevel.CRITICAL, 105,
        ),
        (
            "shl-04", "Sarai Kale Khan Shelter", "Sarai Kale Khan",
            28.5882, 77.2591, 90, 90, 0, UrgencyLevel.MEDIUM, 150,
        ),
        (
            "shl-05", "AIIMS Metro Night Camp", "Safdarjung",
            28.5672, 77.2100, 70, 70, 0, UrgencyLevel.HIGH, 135,
        ),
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
                "requiredBlankets": req,
                "currentStock": cur_stock,
                "shortage": shortage,
                "overstock": overstock,
                "urgency": urg.value,
                "priorityScore": prio,
                "accessibilityNeeds": "Road & footpath access",
                "deadlineMinutes": deadline,
                "deliveryStatus": "PENDING",
                "contactHandle": f"lead-{sid}",
                "synthetic": True,
                "version": 1,
                "createdAt": now,
                "updatedAt": now,
            }
        )

    # 8 volunteers
    volunteers = [
        ("vol-ravi", "Ravi Kumar", "Ghaziabad Rail Link", "TRAIN", 140, 2, [0, 1, 2, 3]),
        ("vol-ananya", "Ananya Sharma", "Kashmere Gate", "VAN", 150, 2, [0, 1, 2, 3]),
        ("vol-arjun", "Arjun Verma", "Connaught Place", "VAN", 140, 2, [0, 1, 2, 3]),
        ("vol-meera", "Meera Nair", "Okhla Hub", "VAN", 130, 2, [0, 1, 2, 3]),
        ("vol-kabir", "Kabir Khan", "New Delhi Station", "TRAIN", 120, 2, [0, 1, 2, 3]),
        ("vol-priya", "Priya Singh", "Lajpat Nagar", "BIKE", 80, 3, [0, 1, 2, 3]),
        ("vol-dev", "Dev Patel", "Preet Vihar", "VAN", 130, 2, [0, 1, 2, 3]),
        ("vol-sana", "Sana Mirza", "AIIMS Zone", "VAN", 120, 2, [0, 1, 2, 3]),
    ]
    for vid, handle, loc, mode, cap, trips, slots in volunteers:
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
                "status": "AVAILABLE",
                "synthetic": True,
                "version": 1,
                "createdAt": now,
                "updatedAt": now,
            }
        )

    # Vehicles & multiple routes linking centres -> shelters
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
                "synthetic": True,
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
        "synthetic": True,
    }
