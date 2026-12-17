"""Step Functions LoadOperationalState handler."""

from __future__ import annotations

from typing import Any

from backend.functions.planning.problem_builder import load_campaign_records
from backend.shared.database import Repository, get_repository


def load_operational_state(repo: Repository, event: dict[str, Any]) -> dict[str, Any]:
    """Read authoritative campaign/plan/inventory/volunteer state and capture sourceVersion."""
    tid = event["tenantId"]
    cid = event["campaignId"]
    pid = event["planId"]
    disr_id = event["disruptionId"]

    pk_plan = f"TENANT#{tid}#CAMP#{cid}#PLAN#{pid}"
    meta = repo.get_item(pk_plan, "META", consistent_read=True)
    if meta is None:
        raise RuntimeError(f"Plan '{pid}' not found")

    active_ver = int(meta.get("activeVersion", 1))
    snapshot = repo.get_item(pk_plan, f"VER#v{active_ver:04d}", consistent_read=True)
    disruptions, _ = repo.query(pk_plan, sk_prefix="DISR#")
    disruption = next((d for d in disruptions if d.get("disruptionId") == disr_id), None)
    if disruption is None:
        raise RuntimeError(f"Disruption '{disr_id}' not found on plan '{pid}'")

    records = load_campaign_records(repo, tid, cid)
    return {
        "sourceVersion": active_ver,
        "planMeta": meta,
        "assignments": snapshot.get("assignments", []) if snapshot else [],
        "disruption": disruption,
        "records": records,
    }


def lambda_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    return load_operational_state(get_repository(), event)
