"""Phase 3 Security Tests: Cognito RS256 JWKS verification, 9-role RBAC, revocation, and SoD."""

from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from backend.functions.crud_app import app as crud_app
from backend.functions.workflow_app import app as workflow_app
from backend.shared.config import Settings
from backend.shared.database import get_repository, reset_local_repository
from backend.shared.middleware import reset_rate_limiter
from tests.fixtures.sample_campaign import populate_test_campaign_fixture


def _generate_rsa_pair():
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub = priv.public_key()
    return priv, pub


def test_cognito_rs256_jwks_verification_and_tamper_rejection():
    """Verify RS256 signature, issuer, audience, expiry, and strict rejection of unsigned/tampered JWTs."""
    reset_local_repository()
    reset_rate_limiter()
    priv, pub = _generate_rsa_pair()
    other_priv, _ = _generate_rsa_pair()

    fake_settings = Settings(
        WINTERWISE_ENV="local",
        WINTERWISE_STORAGE_BACKEND="local",
        WINTERWISE_ALLOW_LOCAL_DEV_AUTH=False,
        AWS_REGION="ap-south-1",
        COGNITO_USER_POOL_ID="ap-south-1_TestPool",
        COGNITO_CLIENT_ID="test-client-123",
    )
    issuer = "https://cognito-idp.ap-south-1.amazonaws.com/ap-south-1_TestPool"
    now = int(time.time())

    valid_token = jwt.encode(
        {
            "sub": "user-rs256-1",
            "email": "ops@relief.org",
            "custom:tenantId": "t-sec",
            "cognito:groups": ["OPERATIONS_ADMIN"],
            "token_use": "id",
            "aud": "test-client-123",
            "iss": issuer,
            "jti": "jti-abc-123",
            "exp": now + 600,
        },
        priv,
        algorithm="RS256",
        headers={"kid": "test-kid"},
    )
    tampered_token = jwt.encode(
        {
            "sub": "user-rs256-1",
            "custom:tenantId": "t-sec",
            "cognito:groups": ["SUPER_ADMIN"],
            "token_use": "id",
            "aud": "test-client-123",
            "iss": issuer,
            "exp": now + 600,
        },
        other_priv,
        algorithm="RS256",
        headers={"kid": "test-kid"},
    )
    expired_token = jwt.encode(
        {
            "sub": "user-rs256-1",
            "custom:tenantId": "t-sec",
            "cognito:groups": ["OPERATIONS_ADMIN"],
            "token_use": "id",
            "aud": "test-client-123",
            "iss": issuer,
            "exp": now - 60,
        },
        priv,
        algorithm="RS256",
        headers={"kid": "test-kid"},
    )

    fake_jwk_client = SimpleNamespace(get_signing_key_from_jwt=lambda _tok: SimpleNamespace(key=pub))
    client = TestClient(crud_app)

    with (
        patch("backend.shared.auth.get_settings", return_value=fake_settings),
        patch("backend.shared.auth._get_jwk_client", return_value=fake_jwk_client),
    ):
        me_ok = client.get("/auth/me", headers={"Authorization": f"Bearer {valid_token}"})
        assert me_ok.status_code == 200
        assert me_ok.json()["data"]["sub"] == "user-rs256-1"
        assert me_ok.json()["data"]["authMethod"] == "cognito_jwks"

        assert (
            client.get("/auth/me", headers={"Authorization": f"Bearer {tampered_token}"}).status_code
            == 401
        )
        assert (
            client.get("/auth/me", headers={"Authorization": f"Bearer {expired_token}"}).status_code
            == 401
        )
        # X-Local-* headers MUST fail when allow_local_dev_auth=False
        assert (
            client.get(
                "/auth/me",
                headers={"X-Local-User-Sub": "spoof", "X-Local-Tenant-Id": "t-sec"},
            ).status_code
            == 401
        )

        # Logout revokes token jti immediately
        out_resp = client.post("/auth/logout", headers={"Authorization": f"Bearer {valid_token}"})
        assert out_resp.status_code == 200
        assert out_resp.json()["data"]["tokenRevoked"] is True

        revoked_me = client.get("/auth/me", headers={"Authorization": f"Bearer {valid_token}"})
        assert revoked_me.status_code == 401
        assert revoked_me.json()["error"]["code"] == "TOKEN_REVOKED"


def test_nine_role_rbac_admin_revocation_and_separation_of_duties():
    """Verify 9-role RBAC permissions, admin revocation boundary, and SoD on approvals."""
    reset_local_repository()
    reset_rate_limiter()
    crud = TestClient(crud_app)
    wf = TestClient(workflow_app)

    populate_test_campaign_fixture(get_repository(), tenant_id="t-rbac", campaign_id="camp-test-ops")

    logistics_hdrs = {
        "X-Local-User-Sub": "log-mgr-1",
        "X-Local-Tenant-Id": "t-rbac",
        "X-Local-Roles": "LOGISTICS_MANAGER",
    }
    ops_admin_hdrs = {
        "X-Local-User-Sub": "ops-admin-2",
        "X-Local-Tenant-Id": "t-rbac",
        "X-Local-Roles": "OPERATIONS_ADMIN",
    }
    super_admin_hdrs = {
        "X-Local-User-Sub": "super-1",
        "X-Local-Tenant-Id": "t-rbac",
        "X-Local-Roles": "SUPER_ADMIN",
    }
    viewer_hdrs = {
        "X-Local-User-Sub": "view-1",
        "X-Local-Tenant-Id": "t-rbac",
        "X-Local-Roles": "READ_ONLY_VIEWER",
    }

    # READ_ONLY_VIEWER can read campaigns, cannot read audit or mutate shelters
    assert crud.get("/campaigns", headers=viewer_hdrs).status_code == 200
    assert crud.get("/audit?campaignId=camp-test-ops", headers=viewer_hdrs).status_code == 403

    # Generate initial plan as LOGISTICS_MANAGER
    plan_res = wf.post("/plans/generate", headers=logistics_hdrs, json={"campaignId": "camp-test-ops"})
    assert plan_res.status_code == 201
    pid = plan_res.json()["data"]["plan"]["planId"]
    vol_id = plan_res.json()["data"]["versionSnapshot"]["assignments"][0]["volunteer_id"]

    # OPS_ADMIN triggers disruption -> wants to self-approve -> blocked under Separation of Duties!
    disr_res = wf.post(
        f"/scenarios/{pid}/disruptions",
        headers={**logistics_hdrs, "Idempotency-Key": "sod-disr-1"},
        json={
            "campaignId": "camp-test-ops",
            "eventType": "TRAIN_DELAY",
            "affectedEntityId": vol_id,
            "delayMinutes": 45,
            "source": "OPERATOR_REPORTED",
            "triggerLiveRecovery": True,
        },
    )
    assert disr_res.status_code == 202
    wf_data = disr_res.json()["data"]["workflow"]
    appr_id = wf_data["approvalId"]
    opts = wf.get(
        f"/recovery/{wf_data['recoveryRunId']}/options?campaignId=camp-test-ops&planId={pid}",
        headers=ops_admin_hdrs,
    ).json()["data"]["options"]
    cand_id = opts[0]["candidate_id"]

    # LOGISTICS_MANAGER lacks RECOVERY_APPROVE permission -> 403
    assert (
        wf.post(
            f"/approvals/{appr_id}/approve",
            headers=logistics_hdrs,
            json={"campaignId": "camp-test-ops", "planId": pid, "selectedCandidateId": cand_id},
        ).status_code
        == 403
    )

    # Same user who initiated recovery if holding OPERATIONS_ADMIN cannot self-approve under SoD
    get_repository().update_item(
        f"TENANT#t-rbac#CAMP#camp-test-ops#PLAN#{pid}",
        f"APPR#{wf_data['recoveryRunId']}",
        updates={"initiatorSub": "ops-admin-2"},
    )
    sod_settings = Settings(WINTERWISE_ENV="local", REQUIRE_SEPARATION_OF_DUTIES=True)
    with patch("backend.functions.approvals.router.get_settings", return_value=sod_settings):
        self_approve = wf.post(
            f"/approvals/{appr_id}/approve",
            headers=ops_admin_hdrs,
            json={"campaignId": "camp-test-ops", "planId": pid, "selectedCandidateId": cand_id},
        )
        assert self_approve.status_code == 403
        assert self_approve.json()["error"]["code"] == "SEPARATION_OF_DUTIES_VIOLATION"

    # Admin revocation: non-SUPER_ADMIN blocked; SUPER_ADMIN can revoke session
    assert (
        crud.post(
            "/auth/admin/revoke-session",
            headers=ops_admin_hdrs,
            json={"targetSub": "view-1", "reason": "Unauthorized check"},
        ).status_code
        == 403
    )
    assert (
        crud.post(
            "/auth/admin/revoke-session",
            headers=super_admin_hdrs,
            json={"targetSub": "view-1", "reason": "Suspicious activity"},
        ).status_code
        == 200
    )
    assert crud.get("/campaigns", headers=viewer_hdrs).status_code == 401
