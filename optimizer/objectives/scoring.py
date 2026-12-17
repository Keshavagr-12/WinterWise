"""Normalized objective metrics and descriptive Recovery Quality Score (RQS)."""

from __future__ import annotations

from optimizer.models.domain import (
    MAX_LATENESS_CAP_MINUTES,
    DeliveryAssignment,
    OptimizationProblem,
    PlanMetrics,
)


def compute_plan_metrics(
    problem: OptimizationProblem,
    assignments: list[DeliveryAssignment],
    baseline_assignments: list[DeliveryAssignment] | None = None,
) -> PlanMetrics:
    """Compute exact normalized metrics [0..1000] and descriptive RQS [0..100]."""
    delivered_by_shelter: dict[str, int] = {s.shelter_id: 0 for s in problem.shelters}
    for a in assignments:
        delivered_by_shelter[a.shelter_id] = delivered_by_shelter.get(a.shelter_id, 0) + a.quantity

    total_demand = sum(s.demand for s in problem.shelters)
    total_delivered = sum(delivered_by_shelter.values())
    unmet_demand = sum(
        max(0, s.demand - delivered_by_shelter.get(s.shelter_id, 0)) for s in problem.shelters
    )

    people_covered = 0
    for s in problem.shelters:
        if s.demand > 0:
            cov_ratio = min(1.0, delivered_by_shelter.get(s.shelter_id, 0) / s.demand)
            people_covered += round(s.beneficiaries * cov_ratio)

    late_deliveries = sum(1 for a in assignments if a.lateness_min > 0)
    total_lateness = sum(min(MAX_LATENESS_CAP_MINUTES, a.lateness_min) for a in assignments)

    d_prio = max(1, sum(s.priority * s.demand for s in problem.shelters))
    weighted_unmet = sum(
        s.priority * max(0, s.demand - delivered_by_shelter.get(s.shelter_id, 0))
        for s in problem.shelters
    )
    u_norm = min(1000, round(1000 * weighted_unmet / d_prio))

    max_trips = max(1, len(problem.routes) * len(problem.slots))
    l_max = max(1, max_trips * MAX_LATENESS_CAP_MINUTES)
    l_norm = min(1000, round(1000 * total_lateness / l_max))

    changed_assignments = 0
    reassigned_volunteers = 0
    if baseline_assignments is not None:
        base_pairs = {(a.volunteer_id, a.route_id, a.slot) for a in baseline_assignments}
        new_pairs = {(a.volunteer_id, a.route_id, a.slot) for a in assignments}
        changed_assignments = len(base_pairs ^ new_pairs)

        base_vols = {a.route_id: a.volunteer_id for a in baseline_assignments}
        reassigned_vols = {
            a.volunteer_id
            for a in assignments
            if a.route_id in base_vols and base_vols[a.route_id] != a.volunteer_id
        }
        reassigned_volunteers = len(reassigned_vols)

    v_tot = max(1, len(problem.volunteers))
    a_orig = max(1, len(baseline_assignments or assignments))
    v_norm = min(1000, round(1000 * reassigned_volunteers / v_tot))
    c_norm = min(1000, round(1000 * changed_assignments / (2 * a_orig)))

    penalty = 0.050 * u_norm + 0.025 * l_norm + 0.0125 * v_norm + 0.0125 * c_norm
    rqs = round(max(0.0, min(100.0, 100.0 - penalty)), 2)

    return PlanMetrics(
        total_demand=total_demand,
        total_delivered=total_delivered,
        unmet_demand=unmet_demand,
        people_covered=people_covered,
        late_deliveries=late_deliveries,
        total_lateness_minutes=total_lateness,
        changed_assignments=changed_assignments,
        reassigned_volunteers=reassigned_volunteers,
        u_norm=u_norm,
        l_norm=l_norm,
        v_norm=v_norm,
        c_norm=c_norm,
        rqs=rqs,
    )
