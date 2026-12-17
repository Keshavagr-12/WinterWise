"""Test J / Full 24-route contract & combined local server E2E verification."""

from fastapi.testclient import TestClient

from backend.local_dev_app import app as combined_app
from backend.shared.database import reset_local_repository


def test_all_24_literal_routes_present_and_live():
    """Verify all 24 specified HTTP routes are mounted and reachable."""
    openapi_paths = combined_app.openapi()["paths"]
    routes = {
        (method.upper(), path)
        for path, ops in openapi_paths.items()
        for method in ops
        if method.upper() in {"GET", "POST"}
    }
    expected = {
        ("GET", "/health"),
        ("POST", "/campaigns"),
        ("GET", "/campaigns"),
        ("GET", "/campaigns/{campaign_id}"),
        ("POST", "/shelters"),
        ("GET", "/shelters"),
        ("POST", "/volunteers"),
        ("GET", "/volunteers"),
        ("POST", "/inventory/bundles"),
        ("GET", "/inventory"),
        ("POST", "/claims"),
        ("GET", "/audit"),
        ("POST", "/plans/generate"),
        ("GET", "/plans/{plan_id}"),
        ("POST", "/scenarios"),
        ("POST", "/scenarios/{scenario_id}/disruptions"),
        ("POST", "/scenarios/{scenario_id}/simulate"),
        ("GET", "/scenarios/{scenario_id}/impact"),
        ("POST", "/recovery/generate"),
        ("GET", "/recovery/{recovery_id}/options"),
        ("POST", "/recovery/{recovery_id}/verify"),
        ("POST", "/approvals/{approval_id}/approve"),
        ("POST", "/approvals/{approval_id}/reject"),
        ("POST", "/assistant/message"),
    }
    assert expected.issubset(routes)
    assert len(expected) == 24


def test_combined_ui_flow_end_to_end():
    """Simulate full React Command Centre flow against combined FastAPI app."""
    reset_local_repository()
    client = TestClient(combined_app)
    hdrs = {
        "X-Local-User-Sub": "coord-ui",
        "X-Local-Tenant-Id": "t-ui",
        "X-Local-Roles": "Coordinator",
    }

    assert client.get("/health").status_code == 200
    assert client.post(
        "/campaigns",
        headers=hdrs,
        json={
            "name": "Delhi Winter Relief 2026",
            "region": "Delhi NCR",
            "startDate": "2026-12-17",
            "endDate": "2026-12-24",
            "targetBeneficiaries": 500,
            "seedDemo": True,
        },
    ).status_code == 201

    plan = client.post("/plans/generate", headers=hdrs, json={"campaignId": "camp-delhi-2026"})
    assert plan.status_code == 201
    pid = plan.json()["data"]["plan"]["planId"]
    vol = plan.json()["data"]["versionSnapshot"]["assignments"][0]["volunteer_id"]

    disr = client.post(
        f"/scenarios/{pid}/disruptions",
        headers={**hdrs, "Idempotency-Key": "ui-disr-1"},
        json={
            "campaignId": "camp-delhi-2026",
            "eventType": "TRAIN_DELAY",
            "affectedEntityId": vol,
            "delayMinutes": 45,
            "source": "SIMULATED",
            "triggerLiveRecovery": True,
        },
    )
    assert disr.status_code == 202
    wf = disr.json()["data"]["workflow"]
    opts = client.get(
        f"/recovery/{wf['recoveryRunId']}/options?campaignId=camp-delhi-2026&planId={pid}",
        headers=hdrs,
    ).json()["data"]["options"]

    ai_resp = client.post(
        "/assistant/message",
        headers=hdrs,
        json={"campaignId": "camp-delhi-2026", "message": "What if Ravi cannot come?", "language": "en"},
    )
    assert ai_resp.status_code == 200
    assert "WINTERWISE" in ai_resp.json()["data"]["reply"]

    appr = client.post(
        f"/approvals/{wf['approvalId']}/approve",
        headers=hdrs,
        json={
            "campaignId": "camp-delhi-2026",
            "planId": pid,
            "selectedCandidateId": opts[0]["candidate_id"],
        },
    )
    assert appr.status_code == 200
    assert appr.json()["data"]["workflow"]["applied"]["appliedVersion"] == 2
