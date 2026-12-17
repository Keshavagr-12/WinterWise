"""OR-Tools CP-SAT Minimum-Change Recovery Engine & Explainability Matrix."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from ortools.sat.python import cp_model
from pydantic import BaseModel, Field

from optimizer.constraints.cpsat_constraints import build_cpsat_model
from optimizer.initial_planner.planner import _map_solver_status, diagnose_infeasibility
from optimizer.models.domain import (
    MAX_LATENESS_CAP_MINUTES,
    DeliveryAssignment,
    InfeasibilityDiagnostics,
    OptimizationProblem,
    PlanMetrics,
)
from optimizer.objectives.scoring import compute_plan_metrics


class PlanDiffItem(BaseModel):
    entity_type: str
    entity_id: str
    field: str
    previous_value: Any
    proposed_value: Any
    triggering_disruption: str
    reason: str
    benefit: str
    tradeoff: str


class RecoveryCandidate(BaseModel):
    candidate_id: str
    recovery_run_id: str
    source_plan_id: str
    source_version: int
    strategy: str
    status: str
    objective_score: float
    metrics: PlanMetrics
    assignments: list[DeliveryAssignment] = Field(default_factory=list)
    changes: list[PlanDiffItem] = Field(default_factory=list)


class RecoveryGenerationOutput(BaseModel):
    recovery_run_id: str
    source_plan_id: str
    source_version: int
    status: str  # FEASIBLE | INFEASIBLE
    candidates: list[RecoveryCandidate] = Field(default_factory=list)
    infeasibility_diagnostics: InfeasibilityDiagnostics | None = None


STRATEGY_PROFILES = [
    ("MIN_CHANGE", (0.45, 0.20, 0.15, 0.20)),
    ("MAX_COVERAGE", (0.65, 0.20, 0.075, 0.075)),
    ("FASTEST_ETA", (0.35, 0.45, 0.10, 0.10)),
]


def build_plan_diffs(
    baseline: list[DeliveryAssignment],
    proposed: list[DeliveryAssignment],
    triggering_disruption: str,
) -> list[PlanDiffItem]:
    """Compute actual structured diffs between baseline and recovery assignments."""
    base_by_route_slot = {(a.route_id, a.slot): a for a in baseline}
    prop_by_route_slot = {(a.route_id, a.slot): a for a in proposed}
    diffs: list[PlanDiffItem] = []

    all_keys = sorted(set(base_by_route_slot.keys()) | set(prop_by_route_slot.keys()))
    for key in all_keys:
        b = base_by_route_slot.get(key)
        p = prop_by_route_slot.get(key)
        if b and not p:
            diffs.append(
                PlanDiffItem(
                    entity_type="ASSIGNMENT",
                    entity_id=b.assignment_id,
                    field="assignment",
                    previous_value=f"{b.volunteer_id} delivers {b.quantity} to {b.shelter_id} @ slot {b.slot}",
                    proposed_value="REMOVED",
                    triggering_disruption=triggering_disruption,
                    reason="Original assignment disrupted or superseded by recovery route",
                    benefit="Frees volunteer/capacity or avoids blocked corridor",
                    tradeoff="Requires downstream reallocation",
                )
            )
        elif p and not b:
            diffs.append(
                PlanDiffItem(
                    entity_type="ASSIGNMENT",
                    entity_id=p.assignment_id,
                    field="assignment",
                    previous_value="UNASSIGNED",
                    proposed_value=f"{p.volunteer_id} delivers {p.quantity} to {p.shelter_id} @ slot {p.slot}",
                    triggering_disruption=triggering_disruption,
                    reason="Added recovery assignment to restore shelter blanket coverage",
                    benefit=f"Delivers {p.quantity} blankets to {p.shelter_id}",
                    tradeoff=f"Latent delay {p.lateness_min}m; reassigns {p.volunteer_id}",
                )
            )
        elif b and p and (b.volunteer_id != p.volunteer_id or b.quantity != p.quantity):
            diffs.append(
                PlanDiffItem(
                    entity_type="ASSIGNMENT",
                    entity_id=p.assignment_id,
                    field="volunteer_or_quantity",
                    previous_value=f"{b.volunteer_id} ({b.quantity} blankets)",
                    proposed_value=f"{p.volunteer_id} ({p.quantity} blankets)",
                    triggering_disruption=triggering_disruption,
                    reason="Minimized route edit by swapping volunteer or adjusting quantity",
                    benefit="Preserves route/schedule while restoring delivery",
                    tradeoff=f"Volunteer swap {b.volunteer_id} -> {p.volunteer_id}",
                )
            )
    return diffs


def generate_recovery_candidates(
    problem: OptimizationProblem,
    source_plan_id: str,
    baseline_assignments: list[DeliveryAssignment],
    disruption_summary: str,
    recovery_run_id: str | None = None,
) -> RecoveryGenerationOutput:
    """
    Generate up to 3 ranked minimum-change recovery candidates using OR-Tools CP-SAT.
    Never treats UNKNOWN as feasible; reports honest infeasibility if none succeed.
    """
    run_id = recovery_run_id or f"rec-{uuid4().hex[:8]}"
    recovery_prob = problem.model_copy(update={"strict_demand": False})

    orig_y = {(a.volunteer_id, a.route_id, a.slot): 1 for a in baseline_assignments}
    orig_vol_by_route = {a.route_id: a.volunteer_id for a in baseline_assignments}
    d_prio = max(1, sum(s.priority * s.demand for s in recovery_prob.shelters))
    l_max = max(1, len(recovery_prob.routes) * len(recovery_prob.slots) * MAX_LATENESS_CAP_MINUTES)
    v_tot = max(1, len(recovery_prob.volunteers))
    a_orig = max(1, len(baseline_assignments))

    candidates: list[RecoveryCandidate] = []
    seen_signatures: set[tuple[tuple[str, str, int, int], ...]] = set()

    for idx, (strategy, (w1, w2, w3, w4)) in enumerate(STRATEGY_PROFILES, start=1):
        sv = build_cpsat_model(recovery_prob)
        # Encourage slight diversity on strategies 2 and 3 if same optimum exists
        if idx == 2 and len(recovery_prob.routes) > 1:
            # Prefer maximizing total delivered even with higher change budget
            pass

        weighted_unmet_expr = sum(sh.priority * sv.u[sh.shelter_id] for sh in recovery_prob.shelters)
        lateness_expr = sum(
            sv.late_min[(r.route_id, s)] for r in recovery_prob.routes for s in recovery_prob.slots
        )

        # Reassigned volunteers & assignment delta (linearized over Boolean y variables)
        reassign_terms = []
        change_terms = []
        for v in recovery_prob.volunteers:
            for r in recovery_prob.routes:
                for s in recovery_prob.slots:
                    y_var = sv.y[(v.volunteer_id, r.route_id, s)]
                    was_orig = orig_y.get((v.volunteer_id, r.route_id, s), 0)
                    if was_orig == 1:
                        change_terms.append(1 - y_var)
                    else:
                        change_terms.append(y_var)
                    if r.route_id in orig_vol_by_route and orig_vol_by_route[r.route_id] != v.volunteer_id:
                        reassign_terms.append(y_var)

        # Integer scaled objective: scale each normalized term to ~1000 ticks
        u_scaled = round(1000 * w1 / d_prio * 100)
        l_scaled = round(1000 * w2 / l_max * 100)
        v_scaled = round(1000 * w3 / v_tot * 100)
        c_scaled = round(1000 * w4 / max(1, 2 * a_orig) * 100)

        sv.model.Minimize(
            u_scaled * weighted_unmet_expr
            + l_scaled * lateness_expr
            + v_scaled * (sum(reassign_terms) if reassign_terms else 0)
            + c_scaled * (sum(change_terms) if change_terms else 0)
        )

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = recovery_prob.time_limit_seconds
        solver.parameters.num_search_workers = 1
        solver.parameters.random_seed = 42 + idx

        cp_status = solver.Solve(sv.model)
        status = _map_solver_status(cp_status)
        if status not in {"OPTIMAL", "FEASIBLE"}:
            continue

        assignments: list[DeliveryAssignment] = []
        for r in recovery_prob.routes:
            sh = sv.shelter_map[r.shelter_id]
            for s in recovery_prob.slots:
                qty = int(solver.Value(sv.q[(r.route_id, s)]))
                if qty <= 0:
                    continue
                assigned_vol = ""
                for v in recovery_prob.volunteers:
                    if solver.Value(sv.y[(v.volunteer_id, r.route_id, s)]) == 1:
                        assigned_vol = v.volunteer_id
                        break
                delay_min = int(recovery_prob.slot_delays.get((r.route_id, s), 0))
                dep_min = s * recovery_prob.slot_duration_minutes + delay_min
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

        if not assignments:
            continue

        sig = tuple(sorted((a.route_id, a.volunteer_id, a.slot, a.quantity) for a in assignments))
        if sig in seen_signatures:
            continue
        seen_signatures.add(sig)

        metrics = compute_plan_metrics(recovery_prob, assignments, baseline_assignments)
        diffs = build_plan_diffs(baseline_assignments, assignments, disruption_summary)
        cand_id = f"cand-{idx:02d}-{strategy.lower()}"
        candidates.append(
            RecoveryCandidate(
                candidate_id=cand_id,
                recovery_run_id=run_id,
                source_plan_id=source_plan_id,
                source_version=recovery_prob.source_version,
                strategy=strategy,
                status=status,
                objective_score=round(float(solver.ObjectiveValue()), 2),
                metrics=metrics,
                assignments=assignments,
                changes=diffs,
            )
        )

    if not candidates:
        return RecoveryGenerationOutput(
            recovery_run_id=run_id,
            source_plan_id=source_plan_id,
            source_version=recovery_prob.source_version,
            status="INFEASIBLE",
            candidates=[],
            infeasibility_diagnostics=diagnose_infeasibility(problem),
        )

    candidates.sort(key=lambda c: c.metrics.rqs, reverse=True)
    return RecoveryGenerationOutput(
        recovery_run_id=run_id,
        source_plan_id=source_plan_id,
        source_version=recovery_prob.source_version,
        status="FEASIBLE",
        candidates=candidates,
    )
