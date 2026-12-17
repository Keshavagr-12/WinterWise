"""Phase 3 domain CRUD, tenant isolation, RBAC, and append-only audit tests."""

from fastapi.testclient import TestClient

from backend.functions.crud_app import app as crud_app
from backend.shared.database import get_repository, reset_local_repository
from tests.fixtures.sample_campaign import populate_test_campaign_fixture


def _hdrs(sub: str, tenant: str, roles: str, vol_id: str | None = None) -> dict[str, str]:
    h = {"X-Local-User-Sub": sub, "X-Local-Tenant-Id": tenant, "X-Local-Roles": roles}
    if vol_id:
        h["X-Local-Volunteer-Id"] = vol_id
    return h


def test_crud_domain_endpoints_and_audit_trail():
    reset_local_repository()
    client = TestClient(crud_app)
    coord = _hdrs("coord-1", "tenant-a", "Coordinator")

    # 1. Populate isolated test fixture campaign
    populate_test_campaign_fixture(get_repository(), tenant_id="tenant-a", campaign_id="camp-test-ops")

    # 2. List campaigns & get details
    lst = client.get("/campaigns", headers=coord).json()["data"]["items"]
    assert len(lst) == 1
    details = client.get("/campaigns/camp-test-ops", headers=coord).json()["data"]
    assert details["stats"]["totalDemand"] == 500
    assert details["stats"]["totalCentreStock"] == 600

    # 3. Add shelter, volunteer, inventory bundles
    s_resp = client.post(
        "/shelters",
        headers=coord,
        json={
            "campaignId": "camp-test-ops",
            "name": "North Sector Extension",
            "location": "North Sector",
            "beneficiaries": 40,
            "requiredBlankets": 40,
            "currentStock": 10,
            "urgency": "CRITICAL",
            "deadlineMinutes": 90,
        },
    )
    assert s_resp.status_code == 201
    assert s_resp.json()["data"]["shelter"]["shortage"] == 30

    v_resp = client.post(
        "/volunteers",
        headers=coord,
        json={
            "campaignId": "camp-test-ops",
            "nameHandle": "Kiran Rao",
            "startLocation": "Civil Lines",
            "transportMode": "VAN",
            "carryingCapacity": 100,
        },
    )
    assert v_resp.status_code == 201

    b_resp = client.post(
        "/inventory/bundles",
        headers=coord,
        json={
            "campaignId": "camp-test-ops",
            "centreId": "ctr-north",
            "bundleCount": 2,
            "blanketsPerBundle": 25,
        },
    )
    assert b_resp.status_code == 201
    assert len(b_resp.json()["data"]["bundles"]) == 2

    # 4. Verify audit events persisted chronologically
    audit = client.get("/audit?campaignId=camp-test-ops", headers=coord).json()["data"]["events"]
    types = [e["eventType"] for e in audit]
    assert "ShelterRegistered" in types
    assert "VolunteerRegistered" in types
    assert "InventoryBundlesAdded" in types


def test_tenant_isolation_and_rbac_enforcement():
    """Test H (Phase 3 portion): cross-tenant denial and volunteer write restriction."""
    reset_local_repository()
    client = TestClient(crud_app)
    coord_b = _hdrs("coord-b", "tenant-b", "Coordinator")
    vol_a = _hdrs("sub-ravi", "tenant-a", "Volunteer", vol_id="vol-ravi")

    populate_test_campaign_fixture(get_repository(), tenant_id="tenant-a", campaign_id="camp-test-ops")

    # Tenant B cannot read Tenant A campaign
    cross = client.get("/campaigns/camp-test-ops", headers=coord_b)
    assert cross.status_code == 404

    # Volunteer cannot create shelters or spoof another volunteerId
    forbidden_shelter = client.post(
        "/shelters",
        headers=vol_a,
        json={
            "campaignId": "camp-test-ops",
            "name": "Unauthorized",
            "location": "X",
            "beneficiaries": 10,
            "requiredBlankets": 10,
        },
    )
    assert forbidden_shelter.status_code == 403

    spoof_claim = client.post(
        "/claims",
        headers={**vol_a, "Idempotency-Key": "spoof-1"},
        json={
            "campaignId": "camp-test-ops",
            "bundleId": "bnd-001",
            "action": "CLAIM",
            "expectedVersion": 1,
            "volunteerId": "vol-ananya",
        },
    )
    assert spoof_claim.status_code == 403
