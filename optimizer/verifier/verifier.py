"""Independent 10-rule Verification Engine (zero imports from solver modules)."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

from optimizer.models.domain import DeliveryAssignment, OptimizationProblem, PlanResult

VERIFIER_VERSION = "1.0.0"


class CheckResult(BaseModel):
    rule: str
    passed: bool
    severity: Literal["HARD", "SOFT"]
    explanation: str


class VerificationReport(BaseModel):
    candidate_id: str
    source_version: int
    status: Literal["VALID", "VALID_WITH_WARNINGS", "INVALID"]
    checks: list[CheckResult] = Field(default_factory=list)
    failed_constraints: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    verified_at: str
    verifier_version: str = VERIFIER_VERSION


def verify_plan_independently(
    problem: OptimizationProblem,
    candidate: PlanResult,
    strict_deadlines: bool = False,
) -> VerificationReport:
    """
    Independently verify all 10 domain rules without trusting solver status.
    Never imports initial_planner or recovery_engine.
    """
    now = datetime.now(timezone.utc).isoformat()
    checks: list[CheckResult] = []
    failed: list[str] = []
    warnings: list[str] = []

    if candidate.status not in {"OPTIMAL", "FEASIBLE"}:
        checks.append(
            CheckResult(
                rule="SOLVER_STATUS_FEASIBLE",
                passed=False,
                severity="HARD",
                explanation=f"Candidate status is {candidate.status}; cannot verify non-feasible result.",
            )
        )
        return VerificationReport(
            candidate_id=candidate.candidate_id,
            source_version=problem.source_version,
            status="INVALID",
            checks=checks,
            failed_constraints=["SOLVER_STATUS_FEASIBLE"],
            verified_at=now,
        )

    centre_map = {c.centre_id: c for c in problem.centres}
    shelter_map = {s.shelter_id: s for s in problem.shelters}
    vol_map = {v.volunteer_id: v for v in problem.volunteers}
    route_map = {r.route_id: r for r in problem.routes}
    assignments: list[DeliveryAssignment] = candidate.assignments

    # 1. INVENTORY_CONSERVATION
    allocated_per_centre: dict[str, int] = defaultdict(int)
    for a in assignments:
        allocated_per_centre[a.centre_id] += a.quantity
    inv_violations = [
        f"{cid}: allocated {qty} > stock {centre_map[cid].available_blankets}"
        for cid, qty in allocated_per_centre.items()
        if cid in centre_map and qty > centre_map[cid].available_blankets
    ]
    checks.append(
        CheckResult(
            rule="INVENTORY_CONSERVATION",
            passed=not inv_violations,
            severity="HARD",
            explanation="All centre allocations <= available stock"
            if not inv_violations
            else "; ".join(inv_violations),
        )
    )

    # 2. NO_DUPLICATE_ALLOCATION
    seen_ids: set[str] = set()
    seen_route_slots: set[tuple[str, int]] = set()
    dup_errs: list[str] = []
    for a in assignments:
        if a.assignment_id in seen_ids:
            dup_errs.append(f"Duplicate assignment_id {a.assignment_id}")
        seen_ids.add(a.assignment_id)
        if (a.route_id, a.slot) in seen_route_slots:
            dup_errs.append(f"Duplicate route+slot ({a.route_id}, {a.slot})")
        seen_route_slots.add((a.route_id, a.slot))
    checks.append(
        CheckResult(
            rule="NO_DUPLICATE_ALLOCATION",
            passed=not dup_errs,
            severity="HARD",
            explanation="No duplicate assignments" if not dup_errs else "; ".join(dup_errs),
        )
    )

    # 3. VOLUNTEER_AVAILABILITY
    avail_errs: list[str] = []
    for a in assignments:
        vol = vol_map.get(a.volunteer_id)
        if vol is None:
            avail_errs.append(f"Unknown volunteer {a.volunteer_id}")
        elif a.slot not in vol.available_slots:
            avail_errs.append(f"Volunteer {a.volunteer_id} unavailable in slot {a.slot}")
    checks.append(
        CheckResult(
            rule="VOLUNTEER_AVAILABILITY",
            passed=not avail_errs,
            severity="HARD",
            explanation="All volunteers available in assigned slots"
            if not avail_errs
            else "; ".join(avail_errs),
        )
    )

    # 4. NO_SCHEDULE_CONFLICTS
    vol_slots: dict[tuple[str, int], int] = defaultdict(int)
    vol_trips: dict[str, int] = defaultdict(int)
    sched_errs: list[str] = []
    for a in assignments:
        vol_slots[(a.volunteer_id, a.slot)] += 1
        vol_trips[a.volunteer_id] += 1
    for (vid, slot), cnt in vol_slots.items():
        if cnt > 1:
            sched_errs.append(f"Volunteer {vid} double-booked in slot {slot}")
    for vid, cnt in vol_trips.items():
        vol = vol_map.get(vid)
        if vol and cnt > vol.max_trips_day:
            sched_errs.append(f"Volunteer {vid} trips {cnt} > max_trips_day {vol.max_trips_day}")
    checks.append(
        CheckResult(
            rule="NO_SCHEDULE_CONFLICTS",
            passed=not sched_errs,
            severity="HARD",
            explanation="No overlapping volunteer schedules or daily trip overruns"
            if not sched_errs
            else "; ".join(sched_errs),
        )
    )

    # 5. VEHICLE_CAPACITY (+ volunteer trip capacity)
    cap_errs: list[str] = []
    for a in assignments:
        route = route_map.get(a.route_id)
        vol = vol_map.get(a.volunteer_id)
        if route and a.quantity > route.vehicle_capacity:
            cap_errs.append(
                f"Assignment {a.assignment_id} qty {a.quantity} > vehicle_cap {route.vehicle_capacity}"
            )
        if vol and a.quantity > vol.carrying_capacity:
            cap_errs.append(
                f"Assignment {a.assignment_id} qty {a.quantity} > volunteer_cap {vol.carrying_capacity}"
            )
    checks.append(
        CheckResult(
            rule="VEHICLE_CAPACITY",
            passed=not cap_errs,
            severity="HARD",
            explanation="All loads within vehicle and volunteer capacity"
            if not cap_errs
            else "; ".join(cap_errs),
        )
    )

    # 6. PICKUP_FEASIBILITY
    pickup_errs: list[str] = []
    for a in assignments:
        route = route_map.get(a.route_id)
        if route is None:
            pickup_errs.append(f"Unknown route {a.route_id}")
        elif not route.enabled:
            pickup_errs.append(f"Route {a.route_id} is disabled")
        elif a.centre_id != route.centre_id or a.shelter_id != route.shelter_id:
            pickup_errs.append(f"Route {a.route_id} endpoints mismatch assignment")
        elif a.centre_id not in centre_map:
            pickup_errs.append(f"Invalid pickup centre {a.centre_id}")
    checks.append(
        CheckResult(
            rule="PICKUP_FEASIBILITY",
            passed=not pickup_errs,
            severity="HARD",
            explanation="All pickups originate from valid enabled centres and routes"
            if not pickup_errs
            else "; ".join(pickup_errs),
        )
    )

    # 7. DELIVERY_DEADLINES
    late_notes = [
        f"{a.assignment_id}: arrived {a.arrival_min}m > deadline {a.deadline_min}m"
        for a in assignments
        if a.arrival_min > a.deadline_min
    ]
    checks.append(
        CheckResult(
            rule="DELIVERY_DEADLINES",
            passed=(not late_notes) if strict_deadlines else True,
            severity="HARD" if strict_deadlines else "SOFT",
            explanation="All deliveries meet shelter deadlines"
            if not late_notes
            else "; ".join(late_notes),
        )
    )
    if late_notes and not strict_deadlines:
        warnings.extend(late_notes)

    # 8. SHELTER_DEMAND_BOUNDS
    delivered_per_shelter: dict[str, int] = defaultdict(int)
    for a in assignments:
        delivered_per_shelter[a.shelter_id] += a.quantity
    demand_errs = [
        f"{sid}: delivered {qty} > demand {shelter_map[sid].demand}"
        for sid, qty in delivered_per_shelter.items()
        if sid in shelter_map and qty > shelter_map[sid].demand
    ]
    if problem.strict_demand:
        for sid, sh in shelter_map.items():
            if delivered_per_shelter.get(sid, 0) < sh.demand:
                demand_errs.append(
                    f"{sid}: delivered {delivered_per_shelter.get(sid, 0)} < required {sh.demand}"
                )
    else:
        for sid, sh in shelter_map.items():
            unmet = sh.demand - delivered_per_shelter.get(sid, 0)
            if unmet > 0:
                warnings.append(f"Shelter {sid} has {unmet} unmet blankets")
    checks.append(
        CheckResult(
            rule="SHELTER_DEMAND_BOUNDS",
            passed=not demand_errs,
            severity="HARD",
            explanation="Deliveries respect shelter demand bounds"
            if not demand_errs
            else "; ".join(demand_errs),
        )
    )

    # 9. PRIORITY_RULES (Critical shelters must not have 0% coverage while Low priority gets excess)
    prio_warn: list[str] = []
    crit_unserved = [
        s.shelter_id
        for s in problem.shelters
        if s.priority == 4 and s.demand > 0 and delivered_per_shelter.get(s.shelter_id, 0) == 0
    ]
    low_served = [
        s.shelter_id
        for s in problem.shelters
        if s.priority <= 2 and delivered_per_shelter.get(s.shelter_id, 0) > 0
    ]
    if crit_unserved and low_served:
        prio_warn.append(f"Critical shelter(s) {crit_unserved} unserved while lower-priority {low_served} served")
        warnings.extend(prio_warn)
    checks.append(
        CheckResult(
            rule="PRIORITY_RULES",
            passed=True,
            severity="SOFT",
            explanation="Shelter urgency priorities respected"
            if not prio_warn
            else "; ".join(prio_warn),
        )
    )

    # 10. RESOURCE_CONSISTENCY
    res_errs = [
        f"Assignment {a.assignment_id} has non-positive quantity {a.quantity}"
        for a in assignments
        if a.quantity <= 0
    ]
    for a in assignments:
        if a.shelter_id not in shelter_map:
            res_errs.append(f"Unknown shelter {a.shelter_id}")
    checks.append(
        CheckResult(
            rule="RESOURCE_CONSISTENCY",
            passed=not res_errs,
            severity="HARD",
            explanation="All resource identifiers and quantities are consistent"
            if not res_errs
            else "; ".join(res_errs),
        )
    )

    for c in checks:
        if not c.passed and c.severity == "HARD":
            failed.append(c.rule)

    if failed:
        status = "INVALID"
    elif warnings:
        status = "VALID_WITH_WARNINGS"
    else:
        status = "VALID"

    return VerificationReport(
        candidate_id=candidate.candidate_id,
        source_version=problem.source_version,
        status=status,
        checks=checks,
        failed_constraints=failed,
        warnings=warnings,
        verified_at=now,
    )
