"""Isolated Break My Plan scenario simulation engine (never mutates live operational state)."""

from __future__ import annotations

import copy
from typing import Any

from backend.functions.planning.problem_builder import build_problem_from_records
from optimizer.models.domain import DeliveryAssignment
from optimizer.recovery_engine.engine import (
    RecoveryGenerationOutput,
    generate_recovery_candidates,
)
from optimizer.ripple_engine.engine import RippleImpactReport, analyze_ripple_impact
from optimizer.verifier.verifier import VerificationReport, verify_plan_independently


def apply_disruption_to_records_copy(
    records: dict[str, Any],
    disruption: dict[str, Any],
    unavailable_volunteer_ids: list[str] | None = None,
    disabled_route_ids: list[str] | None = None,
    extra_shelter_demand: dict[str, int] | None = None,
    centre_stock_delta: dict[str, int] | None = None,
) -> tuple[dict[str, Any], dict[tuple[str, int], int]]:
    """
    Produce an isolated deep copy of campaign records reflecting disruption/What-If overrides.
    Never mutates the caller's live records or DynamoDB.
    """
    sim_records = copy.deepcopy(records)
    slot_delays: dict[tuple[str, int], int] = {}

    ev_type = disruption.get("eventType", "TRAIN_DELAY")
    aff = disruption.get("affectedEntityId", "")
    delay_min = int(disruption.get("delayMinutes", 0))

    blocked_vols = set(unavailable_volunteer_ids or [])
    blocked_routes = set(disabled_route_ids or [])

    if ev_type in {"TRAIN_DELAY", "VOLUNTEER_DELAY", "MISSED_PICKUP"} and aff:
        if delay_min >= 30:
            # Volunteer misses slot 0 (or earliest slot) due to train/arrival delay
            for v in sim_records["volunteers"]:
                if v["volunteerId"] == aff:
                    slots = [int(s) for s in v.get("availabilitySlots", [0, 1, 2, 3])]
                    slots_delayed = max(1, delay_min // 30)
                    v["availabilitySlots"] = [s for s in slots if s >= slots_delayed]
        else:
            for r in sim_records["routes"]:
                slot_delays[(r["routeId"], 0)] = delay_min
    elif ev_type in {"ROAD_CLOSURE", "VEHICLE_BREAKDOWN"} and aff:
        blocked_routes.add(aff)
    elif ev_type == "INVENTORY_SHORTAGE" and aff:
        for c in sim_records["centres"]:
            if c["centreId"] == aff:
                c["availableBlankets"] = max(0, int(c.get("availableBlankets", 0)) - max(50, delay_min))
    elif ev_type == "SHELTER_DEMAND_CHANGE" and aff:
        for s in sim_records["shelters"]:
            if s["shelterId"] == aff:
                s["requiredBlankets"] = int(s.get("requiredBlankets", 0)) + max(20, delay_min)

    for v in sim_records["volunteers"]:
        if v["volunteerId"] in blocked_vols:
            v["status"] = "UNAVAILABLE"
            v["availabilitySlots"] = []

    for r in sim_records["routes"]:
        if r["routeId"] in blocked_routes:
            r["enabled"] = False

    for s in sim_records["shelters"]:
        delta = (extra_shelter_demand or {}).get(s["shelterId"], 0)
        if delta:
            s["requiredBlankets"] = max(0, int(s.get("requiredBlankets", 0)) + delta)

    for c in sim_records["centres"]:
        delta = (centre_stock_delta or {}).get(c["centreId"], 0)
        if delta:
            c["availableBlankets"] = max(0, int(c.get("availableBlankets", 0)) + delta)

    return sim_records, slot_delays


def run_isolated_simulation(
    campaign_id: str,
    live_records: dict[str, Any],
    base_plan_id: str,
    base_version: int,
    base_assignments: list[dict[str, Any]],
    disruption: dict[str, Any],
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run Ripple + Recovery + Independent Verifier completely isolated from live DB."""
    ov = overrides or {}
    sim_records, slot_delays = apply_disruption_to_records_copy(
        records=live_records,
        disruption=disruption,
        unavailable_volunteer_ids=ov.get("unavailableVolunteerIds"),
        disabled_route_ids=ov.get("disabledRouteIds"),
        extra_shelter_demand=ov.get("extraShelterDemand"),
        centre_stock_delta=ov.get("centreStockDelta"),
    )

    ripple: RippleImpactReport = analyze_ripple_impact(
        campaign_id=campaign_id,
        records=live_records,
        assignments=base_assignments,
        disruption=disruption,
        source_version=base_version,
    )

    problem = build_problem_from_records(
        campaign_id=campaign_id,
        records=sim_records,
        source_version=base_version,
        strict_demand=False,
        slot_delays=slot_delays,
    )
    baseline_models = [DeliveryAssignment(**a) for a in base_assignments]
    recovery: RecoveryGenerationOutput = generate_recovery_candidates(
        problem=problem,
        source_plan_id=base_plan_id,
        baseline_assignments=baseline_models,
        disruption_summary=f"{disruption.get('eventType')} on {disruption.get('affectedEntityId')}",
    )

    verifications: dict[str, VerificationReport] = {}
    for cand in recovery.candidates:
        plan_res_like = type(
            "CandProxy",
            (),
            {
                "candidate_id": cand.candidate_id,
                "status": cand.status,
                "assignments": cand.assignments,
            },
        )()
        verifications[cand.candidate_id] = verify_plan_independently(
            problem=problem,
            candidate=plan_res_like,  # type: ignore[arg-type]
            strict_deadlines=False,
        )

    return {
        "isolated": True,
        "sourcePlanId": base_plan_id,
        "sourceVersion": base_version,
        "disruption": disruption,
        "ripple": ripple.model_dump(),
        "recovery": recovery.model_dump(),
        "verifications": {cid: v.model_dump() for cid, v in verifications.items()},
    }
