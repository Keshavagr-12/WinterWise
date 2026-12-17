"""Phase 4 tests: CP-SAT 4 mathematical cases, Delhi 600/500 plan, Digital Twin, Verifier, Hypothesis."""

from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from backend.functions.crud_app import app as crud_app
from backend.functions.workflow_app import app as workflow_app
from backend.shared.database import reset_local_repository
from optimizer.initial_planner.planner import solve_initial_plan
from optimizer.models.domain import (
    CentreInput,
    OptimizationProblem,
    RouteInput,
    ShelterInput,
    VolunteerInput,
)
from optimizer.verifier.verifier import verify_plan_independently


def test_case1_feasible_allocation():
    """Math Case 1: Feasible allocation across 2 centres, 2 shelters, 2 volunteers, 2 routes."""
    problem = OptimizationProblem(
        campaign_id="c1",
        centres=[
            CentreInput(centre_id="c1", available_blankets=60),
            CentreInput(centre_id="c2", available_blankets=40),
        ],
        shelters=[
            ShelterInput(shelter_id="s1", demand=50, priority=4, deadline_minutes=120, beneficiaries=50),
            ShelterInput(shelter_id="s2", demand=40, priority=3, deadline_minutes=120, beneficiaries=40),
        ],
        volunteers=[
            VolunteerInput(volunteer_id="v1", carrying_capacity=60, max_trips_day=2, available_slots=[0, 1]),
            VolunteerInput(volunteer_id="v2", carrying_capacity=50, max_trips_day=2, available_slots=[0, 1]),
        ],
        routes=[
            RouteInput(
                route_id="r1", centre_id="c1", shelter_id="s1",
                vehicle_id="veh1", vehicle_capacity=60, travel_minutes=30,
            ),
            RouteInput(
                route_id="r2", centre_id="c2", shelter_id="s2",
                vehicle_id="veh2", vehicle_capacity=50, travel_minutes=30,
            ),
        ],
        slots=[0, 1],
        strict_demand=True,
    )
    res = solve_initial_plan(problem, plan_id="p-case1")
    assert res.status == "OPTIMAL"
    assert res.metrics is not None
    assert res.metrics.total_delivered == 90
    assert res.metrics.unmet_demand == 0
    assert res.metrics.total_lateness_minutes == 0

    ver = verify_plan_independently(problem, res)
    assert ver.status == "VALID"


def test_case2_inventory_shortage():
    """Math Case 2: Centre stock 40 < shelter demand 70 -> strict INFEASIBLE, soft reports unmet 30."""
    base_kwargs = dict(
        campaign_id="c2",
        centres=[CentreInput(centre_id="c1", available_blankets=40)],
        shelters=[
            ShelterInput(
                shelter_id="s1", demand=70, priority=4, deadline_minutes=120, beneficiaries=70
            )
        ],
        volunteers=[
            VolunteerInput(
                volunteer_id="v1", carrying_capacity=80, max_trips_day=2, available_slots=[0, 1]
            )
        ],
        routes=[
            RouteInput(
                route_id="r1", centre_id="c1", shelter_id="s1",
                vehicle_id="veh1", vehicle_capacity=80, travel_minutes=20,
            )
        ],
        slots=[0, 1],
    )
    strict_res = solve_initial_plan(OptimizationProblem(**base_kwargs, strict_demand=True))
    assert strict_res.status == "INFEASIBLE"
    assert strict_res.infeasibility is not None
    assert strict_res.infeasibility.missing_blankets == 30

    soft_prob = OptimizationProblem(**base_kwargs, strict_demand=False)
    soft_res = solve_initial_plan(soft_prob)
    assert soft_res.status == "OPTIMAL"
    assert soft_res.metrics is not None
    assert soft_res.metrics.total_delivered == 40
    assert soft_res.metrics.unmet_demand == 30
    ver = verify_plan_independently(soft_prob, soft_res)
    assert ver.status == "VALID_WITH_WARNINGS"


def test_case3_unavailable_volunteer_and_lateness():
    """Math Case 3: V1 blocked in slot 0 shifts to slot 1 and records exact lateness."""
    problem = OptimizationProblem(
        campaign_id="c3",
        centres=[CentreInput(centre_id="c1", available_blankets=60)],
        shelters=[
            ShelterInput(
                shelter_id="s1", demand=50, priority=4, deadline_minutes=50, beneficiaries=50
            )
        ],
        volunteers=[
            VolunteerInput(
                volunteer_id="v1", carrying_capacity=60, max_trips_day=1, available_slots=[1]
            )
        ],
        routes=[
            RouteInput(
                route_id="r1", centre_id="c1", shelter_id="s1",
                vehicle_id="veh1", vehicle_capacity=60, travel_minutes=40,
            )
        ],
        slots=[0, 1],
        strict_demand=True,
    )
    res = solve_initial_plan(problem)
    assert res.status == "OPTIMAL"
    assert len(res.assignments) == 1
    assert res.assignments[0].slot == 1
    # slot 1 starts at 30m + travel 40m = 70m arrival; deadline 50m -> 20m late
    assert res.assignments[0].lateness_min == 20
    ver = verify_plan_independently(problem, res)
    assert ver.status == "VALID_WITH_WARNINGS"


def test_case4_vehicle_capacity_failure_and_verifier_gate():
    """Math Case 4: Vehicle cap 60 blocks delivering 100 in 1 trip; tampered plan rejected INVALID."""
    problem = OptimizationProblem(
        campaign_id="c4",
        centres=[CentreInput(centre_id="c1", available_blankets=100)],
        shelters=[
            ShelterInput(
                shelter_id="s1", demand=100, priority=4, deadline_minutes=120, beneficiaries=100
            )
        ],
        volunteers=[
            VolunteerInput(
                volunteer_id="v1", carrying_capacity=100, max_trips_day=1, available_slots=[0]
            )
        ],
        routes=[
            RouteInput(
                route_id="r1", centre_id="c1", shelter_id="s1",
                vehicle_id="veh1", vehicle_capacity=60, travel_minutes=20,
            )
        ],
        slots=[0],
        strict_demand=True,
    )
    res = solve_initial_plan(problem)
    assert res.status == "INFEASIBLE"

    # Now solve with strict_demand=False (delivers 60) then tamper assignment to 100 -> Verifier MUST catch it!
    soft_prob = problem.model_copy(update={"strict_demand": False})
    soft_res = solve_initial_plan(soft_prob)
    assert soft_res.metrics is not None
    assert soft_res.metrics.total_delivered == 60
    tampered = soft_res.model_copy(deep=True)
    tampered.assignments[0].quantity = 100
    ver = verify_plan_independently(soft_prob, tampered)
    assert ver.status == "INVALID"
    assert "VEHICLE_CAPACITY" in ver.failed_constraints


@settings(max_examples=15, deadline=5000)
@given(
    stock=st.integers(min_value=20, max_value=120),
    demand=st.integers(min_value=10, max_value=80),
    veh_cap=st.integers(min_value=20, max_value=100),
)
def test_property_all_feasible_plans_pass_independent_verifier(stock: int, demand: int, veh_cap: int):
    """Property test: any solved plan must satisfy all hard invariants in Independent Verifier."""
    prob = OptimizationProblem(
        campaign_id="prop",
        centres=[CentreInput(centre_id="c1", available_blankets=stock)],
        shelters=[
            ShelterInput(
                shelter_id="s1", demand=demand, priority=3, deadline_minutes=180, beneficiaries=demand
            )
        ],
        volunteers=[
            VolunteerInput(
                volunteer_id="v1", carrying_capacity=120, max_trips_day=2, available_slots=[0, 1]
            )
        ],
        routes=[
            RouteInput(
                route_id="r1", centre_id="c1", shelter_id="s1",
                vehicle_id="veh1", vehicle_capacity=veh_cap, travel_minutes=20,
            )
        ],
        slots=[0, 1],
        strict_demand=False,
    )
    res = solve_initial_plan(prob)
    assert res.status in {"OPTIMAL", "FEASIBLE"}
    ver = verify_plan_independently(prob, res)
    assert ver.status in {"VALID", "VALID_WITH_WARNINGS"}


def test_delhi_demo_initial_plan_and_digital_twin_api():
    """End-to-end Phase 4 API test: seed Delhi 600/500 demo -> POST /plans/generate -> GET /plans/{id}."""
    reset_local_repository()
    crud = TestClient(crud_app)
    wf = TestClient(workflow_app)
    coord = {
        "X-Local-User-Sub": "coord-1",
        "X-Local-Tenant-Id": "t-delhi",
        "X-Local-Roles": "Coordinator",
    }

    seed_resp = crud.post(
        "/campaigns",
        headers=coord,
        json={
            "name": "Delhi Winter Relief 2026",
            "region": "Delhi NCR",
            "startDate": "2026-12-17",
            "endDate": "2026-12-24",
            "targetBeneficiaries": 500,
            "seedDemo": True,
        },
    )
    assert seed_resp.status_code == 201

    gen_resp = wf.post(
        "/plans/generate",
        headers=coord,
        json={"campaignId": "camp-delhi-2026", "horizonMinutes": 240},
    )
    assert gen_resp.status_code == 201
    data = gen_resp.json()["data"]
    plan_id = data["plan"]["planId"]
    assert data["plan"]["solverStatus"] in {"OPTIMAL", "FEASIBLE"}
    assert data["verification"]["status"] in {"VALID", "VALID_WITH_WARNINGS"}
    assert data["versionSnapshot"]["metrics"]["total_delivered"] == 500
    assert data["versionSnapshot"]["metrics"]["unmet_demand"] == 0
    assert data["digitalTwin"]["nodeCount"] > 10
    assert data["digitalTwin"]["edgeCount"] > 10

    get_resp = wf.get(f"/plans/{plan_id}?campaignId=camp-delhi-2026", headers=coord)
    assert get_resp.status_code == 200
    assert get_resp.json()["data"]["plan"]["activeVersion"] == 1
