"""CP-SAT linear hard-constraint builder for Blanket Run & Recovery models."""

from __future__ import annotations

from dataclasses import dataclass

from ortools.sat.python import cp_model

from optimizer.models.domain import MAX_LATENESS_CAP_MINUTES, OptimizationProblem


@dataclass
class SolverVars:
    """Decision variable handles created inside a CP-SAT model."""

    model: cp_model.CpModel
    q: dict[tuple[str, int], cp_model.IntVar]
    z: dict[tuple[str, int], cp_model.IntVar]
    y: dict[tuple[str, str, int], cp_model.IntVar]
    u: dict[str, cp_model.IntVar]
    late_min: dict[tuple[str, int], cp_model.IntVar]
    avail_lookup: dict[tuple[str, int], int]
    route_map: dict[str, object]
    centre_map: dict[str, object]
    shelter_map: dict[str, object]
    vol_map: dict[str, object]


def build_cpsat_model(problem: OptimizationProblem) -> SolverVars:
    """Build exact linear CP-SAT variables and all 6 hard constraints."""
    model = cp_model.CpModel()
    centre_map = {c.centre_id: c for c in problem.centres}
    shelter_map = {s.shelter_id: s for s in problem.shelters}
    vol_map = {v.volunteer_id: v for v in problem.volunteers}
    route_map = {r.route_id: r for r in problem.routes}

    avail_lookup: dict[tuple[str, int], int] = {
        (v.volunteer_id, s): (1 if s in v.available_slots else 0)
        for v in problem.volunteers
        for s in problem.slots
    }

    q: dict[tuple[str, int], cp_model.IntVar] = {}
    z: dict[tuple[str, int], cp_model.IntVar] = {}
    y: dict[tuple[str, str, int], cp_model.IntVar] = {}
    u: dict[str, cp_model.IntVar] = {}
    late_min: dict[tuple[str, int], cp_model.IntVar] = {}

    big_t = 2000

    for sh in problem.shelters:
        u[sh.shelter_id] = model.NewIntVar(0, sh.demand, f"u_{sh.shelter_id}")

    for r in problem.routes:
        c = centre_map.get(r.centre_id)
        sh = shelter_map.get(r.shelter_id)
        c_stock = c.available_blankets if c else 0
        sh_dem = sh.demand if sh else 0
        m_r = min(c_stock, sh_dem, r.vehicle_capacity)

        for s in problem.slots:
            z_var = model.NewBoolVar(f"z_{r.route_id}_{s}")
            q_var = model.NewIntVar(0, max(0, m_r), f"q_{r.route_id}_{s}")
            l_var = model.NewIntVar(0, MAX_LATENESS_CAP_MINUTES, f"late_{r.route_id}_{s}")
            z[(r.route_id, s)] = z_var
            q[(r.route_id, s)] = q_var
            late_min[(r.route_id, s)] = l_var

            # Constraint 1: Route enablement & Boolean activation link
            if not r.enabled or m_r <= 0:
                model.Add(z_var == 0)
                model.Add(q_var == 0)
            else:
                model.Add(q_var <= m_r * z_var)
                model.Add(q_var >= z_var)

            # Volunteer assignment variables for (v, r, s)
            vol_vars_for_rs = []
            vol_cap_expr = []
            for v in problem.volunteers:
                y_var = model.NewBoolVar(f"y_{v.volunteer_id}_{r.route_id}_{s}")
                y[(v.volunteer_id, r.route_id, s)] = y_var
                # Volunteer availability in slot s
                model.Add(y_var <= avail_lookup[(v.volunteer_id, s)])
                vol_vars_for_rs.append(y_var)
                vol_cap_expr.append(v.carrying_capacity * y_var)

            # Constraint 2: Exactly 1 volunteer iff route active; volunteer & vehicle capacity
            if vol_vars_for_rs:
                model.Add(sum(vol_vars_for_rs) == z_var)
                model.Add(q_var <= sum(vol_cap_expr))
            else:
                model.Add(z_var == 0)
            model.Add(q_var <= r.vehicle_capacity * z_var)

            # Constraint 6: Capped delivery lateness definition
            delay_min = int(problem.slot_delays.get((r.route_id, s), 0))
            arrival_min = s * problem.slot_duration_minutes + delay_min + r.travel_minutes
            deadline_min = sh.deadline_minutes if sh else 180
            model.Add(l_var >= arrival_min - deadline_min - big_t * (1 - z_var))
            model.Add(l_var <= MAX_LATENESS_CAP_MINUTES * z_var)

    # Constraint 3: Volunteer slot non-overlap & daily trip limit
    for v in problem.volunteers:
        for s in problem.slots:
            model.Add(sum(y[(v.volunteer_id, r.route_id, s)] for r in problem.routes) <= 1)
        model.Add(
            sum(
                y[(v.volunteer_id, r.route_id, s)]
                for r in problem.routes
                for s in problem.slots
            )
            <= v.max_trips_day
        )

    # Constraint 4: Centre inventory conservation
    for c in problem.centres:
        centre_routes = [r for r in problem.routes if r.centre_id == c.centre_id]
        if centre_routes:
            model.Add(
                sum(q[(r.route_id, s)] for r in centre_routes for s in problem.slots)
                <= c.available_blankets
            )

    # Constraint 5: Shelter demand balance
    for sh in problem.shelters:
        sh_routes = [r for r in problem.routes if r.shelter_id == sh.shelter_id]
        delivered_expr = (
            sum(q[(r.route_id, s)] for r in sh_routes for s in problem.slots)
            if sh_routes
            else 0
        )
        model.Add(delivered_expr + u[sh.shelter_id] == sh.demand)
        if problem.strict_demand:
            model.Add(u[sh.shelter_id] == 0)

    return SolverVars(
        model=model,
        q=q,
        z=z,
        y=y,
        u=u,
        late_min=late_min,
        avail_lookup=avail_lookup,
        route_map=route_map,
        centre_map=centre_map,
        shelter_map=shelter_map,
        vol_map=vol_map,
    )
