"""Phase 5-7 integration & E2E tests: Tests A, B, C, D, G, Outbox crash recovery, Idempotency."""

import time
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.functions.audit.outbox_relay import (
    get_artifact_store,
    reset_local_artifact_store,
)
from backend.functions.audit.outbox_relay import lambda_handler as outbox_lambda_handler
from backend.functions.crud_app import app as crud_app
from backend.functions.notifications.handler import (
    get_notification_publisher,
    reset_local_sns,
    send_idempotent_notification,
)
from backend.functions.recovery.apply import apply_approved_recovery
from backend.functions.recovery.workflow_runner import reset_local_executions
from backend.functions.workflow_app import app as workflow_app
from backend.shared.database import get_repository, reset_local_repository
from backend.shared.events import get_event_bus, reset_local_event_bus


def _coord_hdrs(tenant: str = "t-e2e") -> dict[str, str]:
    return {
        "X-Local-User-Sub": "coord-1",
        "X-Local-Tenant-Id": tenant,
        "X-Local-Roles": "Coordinator",
    }


def _vol_hdrs(tenant: str = "t-e2e") -> dict[str, str]:
    return {
        "X-Local-User-Sub": "sub-ravi",
        "X-Local-Tenant-Id": tenant,
        "X-Local-Roles": "Volunteer",
        "X-Local-Volunteer-Id": "vol-ravi",
    }


def _setup_seed_and_plan(tenant: str = "t-e2e") -> tuple[TestClient, TestClient, dict[str, str], str]:
    reset_local_repository()
    reset_local_artifact_store()
    reset_local_event_bus()
    reset_local_sns()
    reset_local_executions()

    crud = TestClient(crud_app)
    wf = TestClient(workflow_app)
    hdrs = _coord_hdrs(tenant)

    seed = crud.post(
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
    )
    assert seed.status_code == 201

    plan = wf.post(
        "/plans/generate",
        headers=hdrs,
        json={"campaignId": "camp-delhi-2026", "horizonMinutes": 240},
    )
    assert plan.status_code == 201
    plan_id = plan.json()["data"]["plan"]["planId"]
    return crud, wf, hdrs, plan_id


def test_a_happy_path_fog_recovery_approval_apply_outbox_replay_sns():
    """Test A: Complete E2E fog recovery, redacted taskToken, atomic apply v2, outbox S3, SNS, replay."""
    crud, wf, hdrs, plan_id = _setup_seed_and_plan("t-happy")

    # Identify a volunteer actually assigned in Plan v1
    plan_data = wf.get(f"/plans/{plan_id}?campaignId=camp-delhi-2026", headers=hdrs).json()["data"]
    asgs = plan_data["currentSnapshot"]["assignments"]
    affected_vol = asgs[0]["volunteer_id"]

    # Inject SIMULATED fog train delay triggering live recovery workflow
    disr_resp = wf.post(
        f"/scenarios/{plan_id}/disruptions",
        headers={**hdrs, "Idempotency-Key": "fog-delay-001"},
        json={
            "campaignId": "camp-delhi-2026",
            "eventType": "TRAIN_DELAY",
            "affectedEntityId": affected_vol,
            "severity": "CRITICAL",
            "delayMinutes": 45,
            "source": "SIMULATED",
            "triggerLiveRecovery": True,
        },
    )
    assert disr_resp.status_code == 202
    disr_data = disr_resp.json()["data"]
    assert disr_data["disruption"]["source"] == "SIMULATED"
    assert disr_data["workflow"]["status"] == "AWAITING_APPROVAL"
    approval_id = disr_data["workflow"]["approvalId"]
    run_id = disr_data["workflow"]["recoveryRunId"]

    # Check Ripple Impact API
    imp = wf.get(f"/scenarios/{plan_id}/impact?campaignId=camp-delhi-2026", headers=hdrs)
    assert imp.status_code == 200
    assert imp.json()["data"]["affected_blankets"] > 0
    assert len(imp.json()["data"]["nodes"]) > 0

    # Check Recovery Options API
    opts = wf.get(
        f"/recovery/{run_id}/options?campaignId=camp-delhi-2026&planId={plan_id}", headers=hdrs
    ).json()["data"]["options"]
    assert len(opts) >= 1
    chosen_cand = opts[0]["candidate_id"]
    assert opts[0]["verification"]["status"] in {"VALID", "VALID_WITH_WARNINGS"}

    # Ensure GET /plans/{id} NEVER leaks taskToken or tokenHash
    plan_pending = wf.get(f"/plans/{plan_id}?campaignId=camp-delhi-2026", headers=hdrs).json()["data"]
    assert len(plan_pending["pendingApprovals"]) == 1
    assert "taskToken" not in plan_pending["pendingApprovals"][0]
    assert "tokenHash" not in plan_pending["pendingApprovals"][0]

    # Volunteer cannot approve (403)
    vol_attempt = wf.post(
        f"/approvals/{approval_id}/approve",
        headers=_vol_hdrs("t-happy"),
        json={
            "campaignId": "camp-delhi-2026",
            "planId": plan_id,
            "selectedCandidateId": chosen_cand,
        },
    )
    assert vol_attempt.status_code == 403

    # Coordinator approves -> revalidates -> atomic apply v2 -> outbox S3 -> SNS
    appr_resp = wf.post(
        f"/approvals/{approval_id}/approve",
        headers=hdrs,
        json={
            "campaignId": "camp-delhi-2026",
            "planId": plan_id,
            "selectedCandidateId": chosen_cand,
            "comment": "Approved verified minimum-change recovery",
        },
    )
    assert appr_resp.status_code == 200
    wf_out = appr_resp.json()["data"]["workflow"]
    assert wf_out["status"] == "SUCCEEDED"
    assert wf_out["applied"]["appliedVersion"] == 2

    # Duplicate approval callback blocked with 409
    dup_appr = wf.post(
        f"/approvals/{approval_id}/approve",
        headers=hdrs,
        json={
            "campaignId": "camp-delhi-2026",
            "planId": plan_id,
            "selectedCandidateId": chosen_cand,
        },
    )
    assert dup_appr.status_code == 409

    # Verify S3 snapshot written via Outbox
    s3_key = wf_out["applied"]["s3Key"]
    s3_obj = get_artifact_store().get_json(s3_key)
    assert s3_obj is not None
    assert s3_obj["planVersion"]["version"] == 2

    # Verify SNS sent exactly once for PLAN_APPLIED
    sns_msgs = [m for m in get_notification_publisher().sent if "PLAN_APPLIED" in m["subject"]]
    assert len(sns_msgs) == 1

    # Verify Replay API returns v1 and v2 plus full audit chronology
    replay = crud.get(
        f"/audit?campaignId=camp-delhi-2026&planId={plan_id}&mode=replay", headers=hdrs
    ).json()["data"]
    assert len(replay["planVersions"]) == 2
    event_types = [e["eventType"] for e in replay["events"]]
    assert "InitialPlanCreated" in event_types
    assert "DisruptionDetected" in event_types
    assert "PlanApplied" in event_types


def test_b_infeasible_recovery_escalates_honestly():
    """Test B: Disable all routes -> INFEASIBLE diagnostics & Coordinator escalation, no fake valid plan."""
    crud, wf, hdrs, plan_id = _setup_seed_and_plan("t-infeas")
    repo = get_repository()
    # Disable all routes in live records to force infeasibility
    routes, _ = repo.query("TENANT#t-infeas#CAMP#camp-delhi-2026#TYPE#ROUTE", index_name="GSI1")
    for r in routes:
        repo.update_item(r["PK"], r["SK"], updates={"enabled": False})

    disr = wf.post(
        f"/scenarios/{plan_id}/disruptions",
        headers={**hdrs, "Idempotency-Key": "infeas-1"},
        json={
            "campaignId": "camp-delhi-2026",
            "eventType": "ROAD_CLOSURE",
            "affectedEntityId": "rte-01",
            "severity": "CRITICAL",
            "delayMinutes": 60,
            "source": "SIMULATED",
            "triggerLiveRecovery": True,
        },
    )
    assert disr.status_code == 202
    assert disr.json()["data"]["workflow"]["status"] == "ESCALATED_INFEASIBLE"
    # Verify escalation SNS alert fired
    assert any("RECOVERY_INFEASIBLE_ESCALATION" in m["subject"] for m in get_notification_publisher().sent)


def test_c_rejection_retains_audit_without_mutating_plan():
    """Test C: Coordinator rejection preserves Plan v1 with zero operational mutation."""
    crud, wf, hdrs, plan_id = _setup_seed_and_plan("t-reject")
    plan_data = wf.get(f"/plans/{plan_id}?campaignId=camp-delhi-2026", headers=hdrs).json()["data"]
    affected_vol = plan_data["currentSnapshot"]["assignments"][0]["volunteer_id"]

    disr = wf.post(
        f"/scenarios/{plan_id}/disruptions",
        headers={**hdrs, "Idempotency-Key": "rej-1"},
        json={
            "campaignId": "camp-delhi-2026",
            "eventType": "TRAIN_DELAY",
            "affectedEntityId": affected_vol,
            "delayMinutes": 45,
            "source": "SIMULATED",
            "triggerLiveRecovery": True,
        },
    ).json()["data"]
    approval_id = disr["workflow"]["approvalId"]

    rej = wf.post(
        f"/approvals/{approval_id}/reject",
        headers=hdrs,
        json={
            "campaignId": "camp-delhi-2026",
            "planId": plan_id,
            "comment": "Wait for backup van shift before rerouting",
        },
    )
    assert rej.status_code == 200
    assert rej.json()["data"]["mutatedOperationalState"] is False
    assert rej.json()["data"]["workflowStatus"] == "REJECTED"

    # Plan activeVersion must still be 1
    after = wf.get(f"/plans/{plan_id}?campaignId=camp-delhi-2026", headers=hdrs).json()["data"]
    assert after["plan"]["activeVersion"] == 1


def test_d_stale_approval_detects_version_change_and_enforces_max_3_regeneration_budget():
    """Test D: Stale state triggers regeneration; reaching >3 stale loops escalates safely."""
    crud, wf, hdrs, plan_id = _setup_seed_and_plan("t-stale")
    plan_data = wf.get(f"/plans/{plan_id}?campaignId=camp-delhi-2026", headers=hdrs).json()["data"]
    affected_vol = plan_data["currentSnapshot"]["assignments"][0]["volunteer_id"]

    disr = wf.post(
        f"/scenarios/{plan_id}/disruptions",
        headers={**hdrs, "Idempotency-Key": "stale-1"},
        json={
            "campaignId": "camp-delhi-2026",
            "eventType": "TRAIN_DELAY",
            "affectedEntityId": affected_vol,
            "delayMinutes": 45,
            "source": "SIMULATED",
            "triggerLiveRecovery": True,
        },
    ).json()["data"]
    approval_id = disr["workflow"]["approvalId"]
    run_id = disr["workflow"]["recoveryRunId"]
    opts = wf.get(
        f"/recovery/{run_id}/options?campaignId=camp-delhi-2026&planId={plan_id}", headers=hdrs
    ).json()["data"]["options"]
    cand_id = opts[0]["candidate_id"]

    # Mutate plan activeVersion behind the scenes to simulate concurrent change (1 -> 99)
    repo = get_repository()
    pk_plan = f"TENANT#t-stale#CAMP#camp-delhi-2026#PLAN#{plan_id}"
    repo.update_item(pk_plan, "META", updates={"activeVersion": 99})

    # Approval 1 -> Revalidate detects mismatch -> regenerates (attempt 1) & pauses at NEW approval
    r1 = wf.post(
        f"/approvals/{approval_id}/approve",
        headers=hdrs,
        json={"campaignId": "camp-delhi-2026", "planId": plan_id, "selectedCandidateId": cand_id},
    ).json()["data"]["workflow"]
    assert r1["status"] == "AWAITING_APPROVAL"
    assert r1["revalidationAttempt"] == 1

    # Bump version 3 more times so attempt 2, 3, and finally limit reached!
    for bump in range(2, 5):
        pending = (
            wf.get(f"/plans/{plan_id}?campaignId=camp-delhi-2026", headers=hdrs)
            .json()["data"]["pendingApprovals"][0]
        )
        new_appr_id = pending["approvalId"]
        new_cand_id = pending["allowedCandidateIds"][0]
        repo.update_item(pk_plan, "META", updates={"activeVersion": 100 + bump})
        res = wf.post(
            f"/approvals/{new_appr_id}/approve",
            headers=hdrs,
            json={"campaignId": "camp-delhi-2026", "planId": plan_id, "selectedCandidateId": new_cand_id},
        ).json()["data"]["workflow"]
        if bump < 4:
            assert res["status"] == "AWAITING_APPROVAL"
            assert res["revalidationAttempt"] == bump
        else:
            assert res["status"] == "ESCALATED_STALE_LIMIT"


def test_g_break_my_plan_scenario_isolation():
    """Test G: Break My Plan What-If simulation leaves live campaign state untouched."""
    crud, wf, hdrs, plan_id = _setup_seed_and_plan("t-iso")
    before_inv = crud.get("/inventory?campaignId=camp-delhi-2026", headers=hdrs).json()["data"]
    before_plan = wf.get(f"/plans/{plan_id}?campaignId=camp-delhi-2026", headers=hdrs).json()["data"]

    scen = wf.post(
        "/scenarios",
        headers=hdrs,
        json={
            "campaignId": "camp-delhi-2026",
            "basePlanId": plan_id,
            "name": "Fog +60m What-If",
        },
    ).json()["data"]["scenario"]
    scen_id = scen["scenarioId"]

    wf.post(
        f"/scenarios/{scen_id}/disruptions",
        headers={**hdrs, "Idempotency-Key": "whatif-1"},
        json={
            "campaignId": "camp-delhi-2026",
            "eventType": "TRAIN_DELAY",
            "affectedEntityId": "vol-ravi",
            "delayMinutes": 60,
            "source": "SIMULATED",
            "triggerLiveRecovery": False,
        },
    )
    sim = wf.post(
        f"/scenarios/{scen_id}/simulate",
        headers=hdrs,
        json={
            "campaignId": "camp-delhi-2026",
            "delayMinutes": 60,
            "disabledRouteIds": ["rte-02"],
        },
    )
    assert sim.status_code == 200
    assert sim.json()["data"]["isolated"] is True

    after_inv = crud.get("/inventory?campaignId=camp-delhi-2026", headers=hdrs).json()["data"]
    after_plan = wf.get(f"/plans/{plan_id}?campaignId=camp-delhi-2026", headers=hdrs).json()["data"]
    assert before_inv == after_inv
    assert before_plan["plan"] == after_plan["plan"]
    assert before_plan["currentSnapshot"] == after_plan["currentSnapshot"]


def test_outbox_crash_recovery_apply_idempotency_and_expired_approval():
    """Verify Outbox recovery when S3 fails post-commit, Apply idempotency, SNS dedup, and 410 expiry."""
    crud, wf, hdrs, plan_id = _setup_seed_and_plan("t-outbox")
    plan_data = wf.get(f"/plans/{plan_id}?campaignId=camp-delhi-2026", headers=hdrs).json()["data"]
    affected_vol = plan_data["currentSnapshot"]["assignments"][0]["volunteer_id"]

    disr = wf.post(
        f"/scenarios/{plan_id}/disruptions",
        headers={**hdrs, "Idempotency-Key": "obx-1"},
        json={
            "campaignId": "camp-delhi-2026",
            "eventType": "TRAIN_DELAY",
            "affectedEntityId": affected_vol,
            "delayMinutes": 45,
            "source": "SIMULATED",
            "triggerLiveRecovery": True,
        },
    ).json()["data"]
    approval_id = disr["workflow"]["approvalId"]
    run_id = disr["workflow"]["recoveryRunId"]
    repo = get_repository()
    pk_plan = f"TENANT#t-outbox#CAMP#camp-delhi-2026#PLAN#{plan_id}"
    appr = repo.get_item(pk_plan, f"APPR#{run_id}")
    cand_id = appr["allowedCandidateIds"][0]

    # Mark approved directly to test PlanApplyFunction crash before S3 write
    repo.update_item(
        pk_plan,
        f"APPR#{run_id}",
        updates={"status": "APPROVED", "selectedCandidateId": cand_id, "consumedAt": "now"},
    )
    apply_event = {
        "tenantId": "t-outbox",
        "campaignId": "camp-delhi-2026",
        "planId": plan_id,
        "disruptionId": disr["disruption"]["disruptionId"],
        "recoveryRunId": run_id,
        "expectedSourceVersion": 1,
        "selectedCandidateId": cand_id,
        "approvalId": approval_id,
        "coordinatorSub": "coord-1",
        "correlationId": "corr-obx",
    }

    store = get_artifact_store()
    with patch.object(store, "put_json", side_effect=RuntimeError("S3 transient outage")):
        res1 = apply_approved_recovery(repo, store, get_event_bus(), apply_event)
        assert res1["appliedVersion"] == 2

    # S3 failed -> Outbox item must still be PENDING in sparse GSI1!
    pending_obx, _ = repo.query("OUTBOX_STATUS#PENDING", index_name="GSI1")
    assert any(o.get("outboxId") == res1["outboxId"] for o in pending_obx)

    # Scheduled OutboxRelayFunction runs and flushes cleanly to S3
    flushed = outbox_lambda_handler({})
    assert len(flushed["flushed"]) >= 1
    assert store.get_json(res1["s3Key"]) is not None
    pending_after, _ = repo.query("OUTBOX_STATUS#PENDING", index_name="GSI1")
    assert not any(o.get("outboxId") == res1["outboxId"] for o in pending_after)

    # Retrying ApplyRecovery with same parameters returns idempotent result (does NOT become v3)
    res2 = apply_approved_recovery(repo, store, get_event_bus(), apply_event)
    assert res2 == res1
    assert repo.get_item(pk_plan, "META")["activeVersion"] == 2

    # Notification idempotency: two calls with same correlationId -> 1 SNS send
    pub = get_notification_publisher()
    send_idempotent_notification(repo, pub, "t-outbox", "camp-delhi-2026", plan_id, "TEST_NOTIF", 2, "c-dedup", {})
    n2 = send_idempotent_notification(repo, pub, "t-outbox", "camp-delhi-2026", plan_id, "TEST_NOTIF", 2, "c-dedup", {})
    assert n2.get("deduplicated") is True
    assert len([m for m in pub.sent if "TEST_NOTIF" in m["subject"]]) == 1

    # Expired approval token check -> 410 GONE
    repo.update_item(
        pk_plan,
        f"APPR#{run_id}",
        updates={"status": "PENDING", "approvalExpiresAtEpoch": int(time.time()) - 10},
        removes=["consumedAt"],
    )
    exp_resp = wf.post(
        f"/approvals/{approval_id}/approve",
        headers=hdrs,
        json={"campaignId": "camp-delhi-2026", "planId": plan_id, "selectedCandidateId": cand_id},
    )
    assert exp_resp.status_code == 410
