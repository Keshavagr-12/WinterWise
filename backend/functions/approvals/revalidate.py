"""Step Functions RevalidateStateVersion handler (detects stale state before apply)."""

from __future__ import annotations

from typing import Any

from backend.functions.planning.problem_builder import (
    build_problem_from_records,
    load_campaign_records,
)
from backend.shared.database import Repository, get_repository
from optimizer.models.domain import DeliveryAssignment
from optimizer.verifier.verifier import verify_plan_independently


def revalidate_before_apply(repo: Repository, event: dict[str, Any]) -> dict[str, Any]:
    """
    Revalidate captured sourceVersion plus live inventory, volunteer availability,
    and candidate feasibility right before PlanApplyFunction runs.
    """
    tenant_id = event["tenantId"]
    campaign_id = event["campaignId"]
    plan_id = event["planId"]
    captured_ver = int(event["capturedSourceVersion"])
    cand_id = event["selectedCandidateId"]

    pk_plan = f"TENANT#{tenant_id}#CAMP#{campaign_id}#PLAN#{plan_id}"
    meta = repo.get_item(pk_plan, "META", consistent_read=True)
    if meta is None:
        return {"isValid": False, "reasons": ["Operational plan missing"]}

    live_ver = int(meta.get("activeVersion", 0))
    if live_ver != captured_ver:
        return {
            "isValid": False,
            "reasons": [
                f"Plan activeVersion changed ({captured_ver} -> {live_ver}) after candidate generation"
            ],
        }

    # Verify the selected recovery candidate against live DynamoDB inventory & volunteer records
    run_id = event.get("recoveryRunId")
    if not run_id:
        appr_items, _ = repo.query(pk_plan, sk_prefix="APPR#")
        for a in appr_items:
            if a.get("approvalId") == event.get("approvalId"):
                run_id = a.get("recoveryRunId")
                break

    cand_item = repo.get_item(pk_plan, f"REC#{run_id}#{cand_id}", consistent_read=True) if run_id else None
    verif_item = repo.get_item(pk_plan, f"VERIF#{run_id}#{cand_id}", consistent_read=True) if run_id else None
    if cand_item is None or verif_item is None:
        return {"isValid": False, "reasons": ["Candidate or verification certificate missing"]}
    if verif_item.get("status") not in {"VALID", "VALID_WITH_WARNINGS"}:
        return {"isValid": False, "reasons": [f"Verification status is {verif_item.get('status')}"]}

    live_records = load_campaign_records(repo, tenant_id, campaign_id)
    live_problem = build_problem_from_records(
        campaign_id=campaign_id,
        records=live_records,
        source_version=live_ver,
        strict_demand=False,
    )
    assignments = [DeliveryAssignment(**a) for a in cand_item.get("assignments", [])]
    cand_proxy = type(
        "CandProxy",
        (),
        {"candidate_id": cand_id, "status": cand_item.get("status", "FEASIBLE"), "assignments": assignments},
    )()
    live_verif = verify_plan_independently(live_problem, cand_proxy, strict_deadlines=False)  # type: ignore[arg-type]
    if live_verif.status == "INVALID":
        return {
            "isValid": False,
            "reasons": [
                f"Live operational revalidation failed: {live_verif.failed_constraints}"
            ],
        }

    return {"isValid": True, "reasons": [], "liveVersion": live_ver}


def lambda_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    repo = get_repository()
    return revalidate_before_apply(repo, event)
