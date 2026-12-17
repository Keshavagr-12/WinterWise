"""Phase 2 foundation tests: health probe, auth boundaries, seed determinism."""

from fastapi.testclient import TestClient

from backend.functions.crud_app import app as crud_app
from backend.shared.database import LocalDynamoRepository, reset_local_repository
from backend.shared.validation import (
    UrgencyLevel,
    compute_shelter_priority_score,
    compute_shelter_shortage,
    redact_sensitive_fields,
)
from tests.fixtures.sample_campaign import populate_test_campaign_fixture


def test_health_endpoint():
    client = TestClient(crud_app)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    body = resp.json()
    assert body["success"] is True
    assert body["data"]["status"] in {"HEALTHY", "DEGRADED"}
    assert body["data"]["components"]["railwayLiveFeed"]["status"] == "CONFIGURED_NOT_ACTIVE"
    assert body["data"]["region"] == "ap-south-1"
    assert body["requestId"].startswith("req-")


def test_production_campaign_endpoint_rejects_seed_demo_and_starts_empty():
    reset_local_repository()
    client = TestClient(crud_app)
    hdrs = {"X-Local-User-Sub": "coord-1", "X-Local-Tenant-Id": "t-prod", "X-Local-Roles": "Coordinator"}
    bad = client.post(
        "/campaigns",
        headers=hdrs,
        json={
            "name": "Real Empty Campaign",
            "region": "North India",
            "startDate": "2026-12-17",
            "endDate": "2026-12-24",
            "targetBeneficiaries": 100,
            "seedDemo": True,
        },
    )
    assert bad.status_code == 422

    ok = client.post(
        "/campaigns",
        headers=hdrs,
        json={
            "name": "Real Empty Campaign",
            "region": "North India",
            "startDate": "2026-12-17",
            "endDate": "2026-12-24",
            "targetBeneficiaries": 100,
        },
    )
    assert ok.status_code == 201
    cid = ok.json()["data"]["campaign"]["campaignId"]
    details = client.get(f"/campaigns/{cid}", headers=hdrs).json()["data"]
    assert details["stats"]["shelterCount"] == 0
    assert details["stats"]["centreCount"] == 0
    assert details["stats"]["volunteerCount"] == 0


def test_test_campaign_fixture_quantities_isolated():
    repo = LocalDynamoRepository()
    summary = populate_test_campaign_fixture(repo, tenant_id="tenant-ngo-1")
    assert summary["alreadySeeded"] is False
    assert summary["blanketsAvailable"] == 600
    assert summary["initialDemand"] == 500
    assert summary["shelters"] == 5
    assert summary["centres"] == 3
    assert summary["volunteers"] == 8
    assert summary["fixture"] is True

    # Verify stored quantities via GSI1 queries
    shelters, _ = repo.query("TENANT#tenant-ngo-1#CAMP#camp-test-ops#TYPE#SHELTER", index_name="GSI1")
    centres, _ = repo.query("TENANT#tenant-ngo-1#CAMP#camp-test-ops#TYPE#CENTRE", index_name="GSI1")
    bundles, _ = repo.query("TENANT#tenant-ngo-1#CAMP#camp-test-ops#TYPE#BUNDLE", index_name="GSI1")
    vols, _ = repo.query("TENANT#tenant-ngo-1#CAMP#camp-test-ops#TYPE#VOL", index_name="GSI1")

    assert len(shelters) == 5
    assert sum(s["requiredBlankets"] for s in shelters) == 500
    assert len(centres) == 3
    assert sum(c["availableBlankets"] for c in centres) == 600
    assert len(bundles) == 12
    assert sum(b["quantity"] for b in bundles) == 600
    assert len(vols) == 8

    # Re-running fixture is idempotent
    second = populate_test_campaign_fixture(repo, tenant_id="tenant-ngo-1")
    assert second["alreadySeeded"] is True


def test_shelter_shortage_and_redaction():
    assert compute_shelter_shortage(100, 30) == (70, 0)
    assert compute_shelter_shortage(100, 125) == (0, 25)
    assert (
        compute_shelter_priority_score(UrgencyLevel.CRITICAL, 100, 90)
        > compute_shelter_priority_score(UrgencyLevel.MEDIUM, 100, 90)
    )

    cleaned = redact_sensitive_fields(
        {"approvalId": "a1", "taskToken": "secret-tok", "tokenHash": "h123", "status": "PENDING"}
    )
    assert "taskToken" not in cleaned
    assert "tokenHash" not in cleaned
    assert cleaned["status"] == "PENDING"
