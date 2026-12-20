"""Phases 5-7 Integration Test: Empty-DB Onboarding, Reconciliation & Live Rail-to-Recovery Loop."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.local_dev_app import app as combined_app
from backend.shared.config import Settings
from backend.shared.database import reset_local_repository
from backend.shared.middleware import reset_rate_limiter
from railway.providers.railcore import RailCoreProvider
from railway.services.railway_service import reset_railway_cache


def test_empty_db_production_onboarding_reconcile_and_live_rail_recovery():
    """Prove complete platform works from empty database through live railway delay -> Plan v2 apply."""
    reset_local_repository()
    reset_rate_limiter()
    reset_railway_cache()

    client = TestClient(combined_app)
    hdrs = {
        "X-Local-User-Sub": "ops-lead-1",
        "X-Local-Tenant-Id": "t-real-org",
        "X-Local-Roles": "OPERATIONS_ADMIN",
    }

    # 1. Empty DB creates real empty campaign
    camp_res = client.post(
        "/campaigns",
        headers=hdrs,
        json={
            "name": "Winter Blanket Ops 2026",
            "region": "Northern Corridor",
            "startDate": "2026-12-17",
            "endDate": "2026-12-31",
            "targetBeneficiaries": 100,
        },
    )
    assert camp_res.status_code == 201
    cid = camp_res.json()["data"]["campaign"]["campaignId"]

    # 2. Onboard Collection Centre + Bundles + Reconcile damaged items
    ctr_res = client.post(
        "/inventory/centres",
        headers=hdrs,
        json={
            "campaignId": cid,
            "name": "Main Relief Hub",
            "location": "Sector 4",
            "storageCapacity": 500,
            "initialBlankets": 150,
        },
    )
    assert ctr_res.status_code == 201
    centre_id = ctr_res.json()["data"]["centre"]["centreId"]

    rec_res = client.post(
        "/inventory/reconcile",
        headers=hdrs,
        json={
            "campaignId": cid,
            "centreId": centre_id,
            "receivedDelta": 50,
            "damagedDelta": 10,
            "expectedVersion": 1,
            "notes": "Verified incoming truck + 10 water-damaged blankets removed",
        },
    )
    assert rec_res.status_code == 200
    assert rec_res.json()["data"]["centre"]["availableBlankets"] == 190
    assert rec_res.json()["data"]["centre"]["damagedBlankets"] == 10

    # 3. Onboard Shelter + Update Demand with version check
    shl_res = client.post(
        "/shelters",
        headers=hdrs,
        json={
            "campaignId": cid,
            "name": "Station Side Shelter",
            "location": "Zone A",
            "beneficiaries": 80,
            "requiredBlankets": 80,
            "currentStock": 0,
            "urgency": "CRITICAL",
            "deadlineMinutes": 120,
        },
    )
    assert shl_res.status_code == 201
    shelter_id = shl_res.json()["data"]["shelter"]["shelterId"]

    upd_shl = client.post(
        f"/shelters/{shelter_id}/demand",
        headers=hdrs,
        json={
            "campaignId": cid,
            "requiredBlankets": 100,
            "currentStock": 10,
            "minimumStockLevel": 25,
            "urgency": "CRITICAL",
            "deadlineMinutes": 120,
            "expectedVersion": 1,
            "dataSource": "VERIFIED_DATA",
        },
    )
    assert upd_shl.status_code == 200
    assert upd_shl.json()["data"]["shelter"]["shortage"] == 90

    # 4. Onboard 2 Volunteers (1 arriving via Indian Railways train 12951 at NDLS, 1 backup Van)
    v1_res = client.post(
        "/volunteers",
        headers=hdrs,
        json={
            "campaignId": cid,
            "nameHandle": "Rail Volunteer A",
            "startLocation": "NDLS Station",
            "transportMode": "TRAIN",
            "carryingCapacity": 120,
            "assignedTrainNumber": "12951",
            "boardingStationCode": "NDLS",
        },
    )
    assert v1_res.status_code == 201

    v2_res = client.post(
        "/volunteers",
        headers=hdrs,
        json={
            "campaignId": cid,
            "nameHandle": "Backup Van Volunteer B",
            "startLocation": "Hub Yard",
            "transportMode": "VAN",
            "carryingCapacity": 120,
        },
    )
    assert v2_res.status_code == 201

    # 5. Register transport route & generate Plan v1 -> Digital Twin contains TRAIN:12951
    rte_res = client.post(
        "/routes",
        headers=hdrs,
        json={
            "campaignId": cid,
            "centreId": centre_id,
            "shelterId": shelter_id,
            "vehicleId": "veh-1",
            "vehicleCapacity": 150,
            "travelMinutes": 25,
        },
    )
    assert rte_res.status_code == 201

    plan_res = client.post("/plans/generate", headers=hdrs, json={"campaignId": cid})
    assert plan_res.status_code == 201
    plan_id = plan_res.json()["data"]["plan"]["planId"]
    nodes = plan_res.json()["data"]["digitalTwin"]["nodes"]
    assert any(n["id"] == "12951" and n["type"] == "RAILWAY_TRAIN" for n in nodes)

    # 6. Inject genuine live railway observation (train 12951 delayed +75m) -> triggers recovery workflow
    obs_ist = datetime.now(timezone(timedelta(hours=5, minutes=30))).isoformat()
    rail_payload = {
        "success": True,
        "data": {
            "train_number": "12951",
            "train_name": "Tejas Rajdhani",
            "run_date": "2026-12-17",
            "status": "RUNNING",
            "current_station_code": "KOTA",
            "delay_minutes": 75,
            "last_updated_at": obs_ist,
            "route": [],
        },
    }
    live_cfg = Settings(
        WINTERWISE_ENV="local",
        ENABLE_RAILWAY_LIVE=True,
        RAILCORE_API_KEY="rc_live_test_key",
    )
    with (
        patch("railway.providers.railcore.get_settings", return_value=live_cfg),
        patch("railway.providers.provider_registry.get_settings", return_value=live_cfg),
        patch(
            "railway.providers.base.validate_outbound_url",
            return_value="https://ir.railcore.tech/v1/trains/12951/live",
        ),
        patch.object(
            RailCoreProvider,
            "_http_request",
            return_value={"status_code": 200, "body": rail_payload},
        ),
    ):
        disr_res = client.post(
            "/railway/disruptions/apply-to-campaign",
            headers=hdrs,
            json={
                "campaignId": cid,
                "planId": plan_id,
                "trainNumber": "12951",
                "journeyDate": "2026-12-17",
            },
        )
    assert disr_res.status_code == 202
    wf_data = disr_res.json()["data"]["workflow"]
    assert wf_data["status"] == "AWAITING_APPROVAL"

    # 7. Approve verified recovery candidate -> Plan v2 applied + real notification stored
    opts = client.get(
        f"/recovery/{wf_data['recoveryRunId']}/options?campaignId={cid}&planId={plan_id}",
        headers=hdrs,
    ).json()["data"]["options"]
    appr_res = client.post(
        f"/approvals/{wf_data['approvalId']}/approve",
        headers=hdrs,
        json={
            "campaignId": cid,
            "planId": plan_id,
            "selectedCandidateId": opts[0]["candidate_id"],
            "comment": "Verified backup rerouting after train 12951 fog delay",
        },
    )
    assert appr_res.status_code == 200
    assert appr_res.json()["data"]["workflow"]["applied"]["appliedVersion"] == 2

    notifs = client.get(f"/notifications?campaignId={cid}", headers=hdrs).json()["data"]["items"]
    assert len(notifs) >= 1


def test_planning_preconditions_partial_coverage_and_plan_listing():
    """Verify clear precondition errors, partial-capacity planning (strictDemand=false), and GET /plans."""
    reset_local_repository()
    reset_rate_limiter()
    client = TestClient(combined_app)
    hdrs = {"X-Local-User-Sub": "ops-1", "X-Local-Tenant-Id": "t-plan", "X-Local-Roles": "OPERATIONS_ADMIN"}

    cid = client.post(
        "/campaigns",
        headers=hdrs,
        json={
            "name": "Partial Stock Planning Test",
            "region": "North",
            "startDate": "2026-12-17",
            "endDate": "2026-12-24",
            "targetBeneficiaries": 150,
        },
    ).json()["data"]["campaign"]["campaignId"]

    # Missing prerequisites return specific 422 messages rather than generic crashes
    miss_ctr = client.post("/plans/generate", headers=hdrs, json={"campaignId": cid})
    assert miss_ctr.status_code == 422
    assert miss_ctr.json()["error"]["code"] == "MISSING_CENTRES"

    ctr = client.post(
        "/inventory/centres",
        headers=hdrs,
        json={"campaignId": cid, "name": "Depot 1", "location": "Zone 1", "initialBlankets": 80},
    ).json()["data"]["centre"]["centreId"]

    shl = client.post(
        "/shelters",
        headers=hdrs,
        json={
            "campaignId": cid,
            "name": "Shelter 1",
            "location": "Zone 2",
            "beneficiaries": 150,
            "requiredBlankets": 150,
            "currentStock": 0,
        },
    ).json()["data"]["shelter"]["shelterId"]

    client.post(
        "/volunteers",
        headers=hdrs,
        json={
            "campaignId": cid,
            "nameHandle": "Driver 1",
            "startLocation": "Zone 1",
            "transportMode": "VAN",
            "carryingCapacity": 100,
        },
    )

    miss_rte = client.post("/plans/generate", headers=hdrs, json={"campaignId": cid})
    assert miss_rte.status_code == 422
    assert miss_rte.json()["error"]["code"] == "MISSING_ROUTES"

    client.post(
        "/routes",
        headers=hdrs,
        json={"campaignId": cid, "centreId": ctr, "shelterId": shl, "vehicleCapacity": 100, "travelMinutes": 20},
    )

    # Strict 100% fails with recommendation when stock=80 < demand=150
    strict_fail = client.post("/plans/generate", headers=hdrs, json={"campaignId": cid, "strictDemand": True})
    assert strict_fail.status_code == 422
    assert "70" in strict_fail.json()["error"]["message"]

    # Default partial-coverage mode maximizes delivery cleanly (80/150) & persists latestPlanId
    ok_plan = client.post("/plans/generate", headers=hdrs, json={"campaignId": cid})
    assert ok_plan.status_code == 201
    p_data = ok_plan.json()["data"]
    assert p_data["versionSnapshot"]["metrics"]["total_delivered"] == 80
    assert p_data["versionSnapshot"]["metrics"]["unmet_demand"] == 70
    assert p_data["verification"]["status"] == "VALID_WITH_WARNINGS"

    plans_list = client.get(f"/plans?campaignId={cid}", headers=hdrs).json()["data"]["items"]
    assert len(plans_list) == 1
    details = client.get(f"/campaigns/{cid}", headers=hdrs).json()["data"]
    assert details["stats"]["latestPlanId"] == p_data["plan"]["planId"]

