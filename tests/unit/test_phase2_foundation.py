"""Phase 2 foundation tests: health probe, auth boundaries, seed determinism."""

from fastapi.testclient import TestClient

from backend.functions.crud_app import app as crud_app
from backend.shared.database import LocalDynamoRepository
from backend.shared.seed import seed_delhi_winter_relief
from backend.shared.validation import (
    UrgencyLevel,
    compute_shelter_priority_score,
    compute_shelter_shortage,
    redact_sensitive_fields,
)


def test_health_endpoint():
    client = TestClient(crud_app)
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["data"]["status"] == "OK"
    assert body["data"]["region"] == "ap-south-1"
    assert body["requestId"].startswith("req-")


def test_delhi_winter_relief_seed_quantities():
    repo = LocalDynamoRepository()
    summary = seed_delhi_winter_relief(repo, tenant_id="tenant-ngo-1")
    assert summary["alreadySeeded"] is False
    assert summary["blanketsAvailable"] == 600
    assert summary["initialDemand"] == 500
    assert summary["shelters"] == 5
    assert summary["centres"] == 3
    assert summary["volunteers"] == 8
    assert summary["synthetic"] is True

    # Verify stored quantities via GSI1 queries
    shelters, _ = repo.query("TENANT#tenant-ngo-1#CAMP#camp-delhi-2026#TYPE#SHELTER", index_name="GSI1")
    centres, _ = repo.query("TENANT#tenant-ngo-1#CAMP#camp-delhi-2026#TYPE#CENTRE", index_name="GSI1")
    bundles, _ = repo.query("TENANT#tenant-ngo-1#CAMP#camp-delhi-2026#TYPE#BUNDLE", index_name="GSI1")
    vols, _ = repo.query("TENANT#tenant-ngo-1#CAMP#camp-delhi-2026#TYPE#VOL", index_name="GSI1")

    assert len(shelters) == 5
    assert sum(s["requiredBlankets"] for s in shelters) == 500
    assert len(centres) == 3
    assert sum(c["availableBlankets"] for c in centres) == 600
    assert len(bundles) == 12
    assert sum(b["quantity"] for b in bundles) == 600
    assert len(vols) == 8

    # Re-seeding is idempotent
    second = seed_delhi_winter_relief(repo, tenant_id="tenant-ngo-1")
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
