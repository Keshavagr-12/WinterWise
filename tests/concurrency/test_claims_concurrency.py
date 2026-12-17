"""Phase 3 concurrency, reservation ownership, expiry, and idempotency tests (Tests E & F)."""

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from backend.functions.crud_app import app as crud_app
from backend.shared.database import get_repository, reset_local_repository


def _headers(sub: str, tenant: str, roles: str, volunteer_id: str | None = None) -> dict[str, str]:
    h = {
        "X-Local-User-Sub": sub,
        "X-Local-Tenant-Id": tenant,
        "X-Local-Roles": roles,
    }
    if volunteer_id:
        h["X-Local-Volunteer-Id"] = volunteer_id
    return h


def test_concurrent_claims_exactly_one_wins_and_stock_never_negative():
    """Test E: Two simultaneous claimants for one AVAILABLE bundle -> exactly one succeeds."""
    reset_local_repository()
    client = TestClient(crud_app)
    coord = _headers("coord-1", "t-1", "Coordinator")
    seed_resp = client.post(
        "/campaigns",
        headers=coord,
        json={
            "name": "Demo",
            "region": "Delhi",
            "startDate": "2026-12-17",
            "endDate": "2026-12-24",
            "targetBeneficiaries": 500,
            "seedDemo": True,
        },
    )
    assert seed_resp.status_code == 201

    def claim_as(vol_id: str, key: str):
        c = TestClient(crud_app)
        return c.post(
            "/claims",
            headers={
                **_headers(f"sub-{vol_id}", "t-1", "Volunteer", volunteer_id=vol_id),
                "Idempotency-Key": key,
            },
            json={
                "campaignId": "camp-delhi-2026",
                "bundleId": "bnd-001",
                "action": "CLAIM",
                "expectedVersion": 1,
            },
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(claim_as, "vol-ravi", "key-ravi-1")
        f2 = pool.submit(claim_as, "vol-ananya", "key-ananya-1")
        r1, r2 = f1.result(), f2.result()

    statuses = sorted([r1.status_code, r2.status_code])
    assert statuses == [200, 409]

    inv = client.get("/inventory?campaignId=camp-delhi-2026", headers=coord).json()["data"]
    north = next(c for c in inv["centres"] if c["centreId"] == "ctr-north")
    assert north["availableBlankets"] == 200  # 250 - 50 (never 150)
    assert north["dispatchedBlankets"] == 50


def test_cross_volunteer_reserved_bundle_steal_denied_and_expired_reclaimed():
    """Test E (Reservation Ownership & Expiry): Only reservation owner can claim until expired."""
    reset_local_repository()
    client = TestClient(crud_app)
    coord = _headers("coord-1", "t-1", "Coordinator")
    client.post(
        "/campaigns",
        headers=coord,
        json={
            "name": "Demo",
            "region": "Delhi",
            "startDate": "2026-12-17",
            "endDate": "2026-12-24",
            "targetBeneficiaries": 500,
            "seedDemo": True,
        },
    )

    ravi_hdrs = _headers("sub-ravi", "t-1", "Volunteer", volunteer_id="vol-ravi")
    ananya_hdrs = _headers("sub-ananya", "t-1", "Volunteer", volunteer_id="vol-ananya")

    # Ravi reserves bnd-002
    res_resp = client.post(
        "/claims",
        headers={**ravi_hdrs, "Idempotency-Key": "res-ravi-1"},
        json={
            "campaignId": "camp-delhi-2026",
            "bundleId": "bnd-002",
            "action": "RESERVE",
            "expectedVersion": 1,
        },
    )
    assert res_resp.status_code == 200
    assert res_resp.json()["data"]["status"] == "RESERVED"

    # Ananya tries to steal Ravi's active reservation -> 409
    steal_resp = client.post(
        "/claims",
        headers={**ananya_hdrs, "Idempotency-Key": "steal-ananya-1"},
        json={
            "campaignId": "camp-delhi-2026",
            "bundleId": "bnd-002",
            "action": "CLAIM",
            "expectedVersion": 2,
        },
    )
    assert steal_resp.status_code == 409
    assert steal_resp.json()["error"]["code"] == "RESERVATION_OWNED_BY_ANOTHER_VOLUNTEER"

    # Simulate reservation expiry
    repo = get_repository()
    repo.update_item(
        "TENANT#t-1#CAMP#camp-delhi-2026",
        "BUNDLE#bnd-002",
        updates={"reservationExpiresAtEpoch": 1},
    )

    # Now Ananya can reclaim expired reservation
    reclaim_resp = client.post(
        "/claims",
        headers={**ananya_hdrs, "Idempotency-Key": "reclaim-ananya-1"},
        json={
            "campaignId": "camp-delhi-2026",
            "bundleId": "bnd-002",
            "action": "CLAIM",
            "expectedVersion": 2,
        },
    )
    assert reclaim_resp.status_code == 200
    assert reclaim_resp.json()["data"]["status"] == "CLAIMED"
    assert reclaim_resp.json()["data"]["volunteerId"] == "vol-ananya"


def test_claim_idempotency_replay_and_payload_mismatch_conflict():
    """Test F: Identical retry returns original response; changed body returns 409."""
    reset_local_repository()
    client = TestClient(crud_app)
    coord = _headers("coord-1", "t-1", "Coordinator")
    client.post(
        "/campaigns",
        headers=coord,
        json={
            "name": "Demo",
            "region": "Delhi",
            "startDate": "2026-12-17",
            "endDate": "2026-12-24",
            "targetBeneficiaries": 500,
            "seedDemo": True,
        },
    )

    ravi_hdrs = _headers("sub-ravi", "t-1", "Volunteer", volunteer_id="vol-ravi")
    first = client.post(
        "/claims",
        headers={**ravi_hdrs, "Idempotency-Key": "idem-claim-001"},
        json={
            "campaignId": "camp-delhi-2026",
            "bundleId": "bnd-003",
            "action": "CLAIM",
            "expectedVersion": 1,
        },
    )
    assert first.status_code == 200
    claim_id_1 = first.json()["data"]["claimId"]

    # Replay same key + same payload -> same claimId, no version conflict
    replay = client.post(
        "/claims",
        headers={**ravi_hdrs, "Idempotency-Key": "idem-claim-001"},
        json={
            "campaignId": "camp-delhi-2026",
            "bundleId": "bnd-003",
            "action": "CLAIM",
            "expectedVersion": 1,
        },
    )
    assert replay.status_code == 200
    assert replay.json()["data"]["claimId"] == claim_id_1

    # Reuse same key with different bundle -> 409 IDEMPOTENCY_CONFLICT
    mismatch = client.post(
        "/claims",
        headers={**ravi_hdrs, "Idempotency-Key": "idem-claim-001"},
        json={
            "campaignId": "camp-delhi-2026",
            "bundleId": "bnd-004",
            "action": "CLAIM",
            "expectedVersion": 1,
        },
    )
    assert mismatch.status_code == 409
    assert mismatch.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
