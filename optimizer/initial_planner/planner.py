"""Initial Blanket Run distribution planner using Google OR-Tools CP-SAT."""

from __future__ import annotations

from uuid import uuid4

from ortools.sat.python import cp_model

from optimizer.constraints.cpsat_constraints import build_cpsat_model
from optimizer.models.domain import (
    DeliveryAssignment,
    InfeasibilityDiagnostics,
    OptimizationProblem,
    PlanResult,
)
from optimizer.objectives.scoring import compute_plan_metrics


def _map_solver_status(cp_status: int) -> str:
    if cp_status == cp_model.OPTIMAL:
        return "OPTIMAL"
    if cp_status == cp_model.FEASIBLE:
        return "FEASIBLE"
    if cp_status == cp_model.INFEASIBLE:
        return "INFEASIBLE"
    return "UNKNOWN"


def diagnose_infeasibility(problem: OptimizationProblem) -> InfeasibilityDiagnostics:
    """Compute honest deterministic infeasibility diagnostics when no feasible plan exists."""
    total_stock = sum(c.available_blankets for c in problem.centres)
    total_demand = sum(s.demand for s in problem.shelters)
    missing_blankets = max(0, total_demand - total_stock)

    failed_constraints: list[str] = []
    recommendations: list[str] = []
    affected_shelters: list[str] = []

    if missing_blankets > 0:
        failed_constraints.append("INVENTORY_CONSERVATION")
        recommendations.append(f"Add at least {missing_blankets} blankets to collection centres")

    enabled_routes = [r for r in problem.routes if r.enabled]
    total_route_cap = sum(r.vehicle_capacity for r in enabled_routes)
    if total_route_cap < total_demand:
        failed_constraints.append("VEHICLE_CAPACITY")
        recommendations.append(
            f"Increase enabled route/vehicle capacity by {total_demand - total_route_cap} blankets"
        )

    vol_cap_total = sum(
        v.carrying_capacity * min(v.max_trips_day, len([s for s in problem.slots if s in v.available_slots]))
        for v in problem.volunteers
    )
    if vol_cap_total < total_demand:
        failed_constraints.append("VOLUNTEER_AVAILABILITY")
        recommendations.append("Assign additional volunteers or expand slot availability")

    shelters_with_routes = {r.shelter_id for r in enabled_routes}
    for sh in problem.shelters:
        if sh.demand > 0 and sh.shelter_id not in shelters_with_routes:
            affected_shelters.append(sh.shelter_id)
            if "PICKUP_FEASIBILITY" not in failed_constraints:
                failed_constraints.append("PICKUP_FEASIBILITY")
            recommendations.append(f"Enable a delivery route to shelter {sh.shelter_id}")

    if not affected_shelters:
        affected_shelters = [s.shelter_id for s in problem.shelters if s.demand > 0]
    if not failed_constraints:
        failed_constraints.append("SCHEDULE_OR_CAPACITY_CONFLICT")
        recommendations.append("Relax delivery deadlines or add volunteer trip capacity")

    return InfeasibilityDiagnostics(
        reason="No distribution plan satisfies all hard constraints",
        failed_constraints=failed_constraints,
        missing_blankets=missing_blankets,
        affected_shelters=affected_shelters,
        recommended_additional_resources=recommendations,
    )


def solve_initial_plan(problem: OptimizationProblem, plan_id: str | None = None) -> PlanResult:
    """Solve deterministic initial distribution plan with OR-Tools CP-SAT."""
    pid = plan_id or f"plan-{uuid4().hex[:8]}"
    sv = build_cpsat_model(problem)

    # Objective: minimize late minutes, active trips, and prefer higher-priority early delivery
    obj_terms = []
    for r in problem.routes:
        sh = sv.shelter_map.get(r.shelter_id)
        prio = sh.priority if sh else 2
        for s in problem.slots:
            obj_terms.append(10 * sv.late_min[(r.route_id, s)])
            obj_terms.append((5 - prio) * s * sv.z[(r.route_id, s)])
            obj_terms.append(r.travel_minutes * sv.z[(r.route_id, s)])
    if not problem.strict_demand:
        for sh in problem.shelters:
            obj_terms.append(10000 * sh.priority * sv.u[sh.shelter_id])

    sv.model.Minimize(sum(obj_terms))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = problem.time_limit_seconds
    solver.parameters.num_search_workers = 1  # Deterministic single-worker execution
    solver.parameters.random_seed = 42

    cp_status = solver.Solve(sv.model)
    status = _map_solver_status(cp_status)

    if status not in {"OPTIMAL", "FEASIBLE"}:
        return PlanResult(
            plan_id=pid,
            source_version=problem.source_version,
            status=status,
            infeasibility=diagnose_infeasibility(problem),
        )

    assignments: list[DeliveryAssignment] = []
    for r in problem.routes:
        sh = sv.shelter_map[r.shelter_id]
        for s in problem.slots:
            qty = int(solver.Value(sv.q[(r.route_id, s)]))
            if qty <= 0:
                continue
            assigned_vol = ""
            for v in problem.volunteers:
                if solver.Value(sv.y[(v.volunteer_id, r.route_id, s)]) == 1:
                    assigned_vol = v.volunteer_id
                    break
            delay_min = int(problem.slot_delays.get((r.route_id, s), 0))
            dep_min = s * problem.slot_duration_minutes + delay_min
            arr_min = dep_min + r.travel_minutes
            late = max(0, arr_min - sh.deadline_minutes)
            assignments.append(
                DeliveryAssignment(
                    assignment_id=f"asg-{r.route_id}-s{s}",
                    route_id=r.route_id,
                    centre_id=r.centre_id,
                    shelter_id=r.shelter_id,
                    volunteer_id=assigned_vol,
                    vehicle_id=r.vehicle_id,
                    slot=s,
                    quantity=qty,
                    departure_min=dep_min,
                    arrival_min=arr_min,
                    deadline_min=sh.deadline_minutes,
                    lateness_min=late,
                )
            )

    metrics = compute_plan_metrics(problem, assignments)
    return PlanResult(
        plan_id=pid,
        source_version=problem.source_version,
        status=status,
        objective_score=float(solver.ObjectiveValue()),
        assignments=assignments,
        metrics=metrics,
    )
