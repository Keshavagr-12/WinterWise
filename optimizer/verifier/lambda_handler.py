"""AWS Lambda entrypoint for Independent VerifierFunction."""

from __future__ import annotations

from typing import Any

from backend.functions.planning.problem_builder import (
    build_problem_from_records,
    load_campaign_records,
)
from backend.shared.database import get_repository
from optimizer.models.domain import DeliveryAssignment
from optimizer.verifier.verifier import verify_plan_independently


def lambda_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    """Independently verify recovery candidates stored in DynamoDB."""
    repo = get_repository()
    tid = event["tenantId"]
    cid = event["campaignId"]
    pid = event["planId"]
    run_id = event["recoveryRunId"]
    cand_ids = event.get("candidateIds", [])
    src_ver = int(event["sourceVersion"])

    records = load_campaign_records(repo, tid, cid)
    problem = build_problem_from_records(
        campaign_id=cid, records=records, source_version=src_ver, strict_demand=False
    )
    pk_plan = f"TENANT#{tid}#CAMP#{cid}#PLAN#{pid}"
    feasible_ids: list[str] = []
    reports: dict[str, Any] = {}

    for cand_id in cand_ids:
        cand_item = repo.get_item(pk_plan, f"REC#{run_id}#{cand_id}", consistent_read=True)
        if not cand_item:
            continue
        assignments = [DeliveryAssignment(**a) for a in cand_item.get("assignments", [])]
        proxy = type(
            "CandProxy",
            (),
            {"candidate_id": cand_id, "status": cand_item.get("status", "FEASIBLE"), "assignments": assignments},
        )()
        rep = verify_plan_independently(problem, proxy, strict_deadlines=False)  # type: ignore[arg-type]
        rep_dict = rep.model_dump()
        reports[cand_id] = rep_dict
        repo.put_item(
            {
                "PK": pk_plan,
                "SK": f"VERIF#{run_id}#{cand_id}",
                "entityType": "VERIFICATION_REPORT",
                "tenantId": tid,
                "campaignId": cid,
                "planId": pid,
                "recoveryRunId": run_id,
                **rep_dict,
            }
        )
        if rep.status in {"VALID", "VALID_WITH_WARNINGS"}:
            feasible_ids.append(cand_id)

    return {
        "feasibleCount": len(feasible_ids),
        "feasibleCandidateIds": feasible_ids,
        "reports": reports,
    }
