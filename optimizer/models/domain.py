"""Shared typed domain models for WINTERWISE optimization and verification."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

MAX_LATENESS_CAP_MINUTES = 240
SOLVER_TIME_LIMIT_SECONDS = 10.0

URGENCY_PRIORITY_WEIGHT = {
    "CRITICAL": 4,
    "HIGH": 3,
    "MEDIUM": 2,
    "LOW": 1,
}


class CentreInput(BaseModel):
    centre_id: str
    name: str = ""
    available_blankets: int = Field(ge=0)


class ShelterInput(BaseModel):
    shelter_id: str
    name: str = ""
    demand: int = Field(ge=0)
    priority: int = Field(ge=1, le=4, default=3)
    deadline_minutes: int = Field(ge=0, default=180)
    beneficiaries: int = Field(ge=0, default=0)


class VolunteerInput(BaseModel):
    volunteer_id: str
    name_handle: str = ""
    carrying_capacity: int = Field(ge=0)
    max_trips_day: int = Field(ge=0, default=2)
    available_slots: list[int] = Field(default_factory=lambda: [0, 1, 2, 3])
    transport_mode: str = "VAN"


class RouteInput(BaseModel):
    route_id: str
    centre_id: str
    shelter_id: str
    vehicle_id: str
    vehicle_capacity: int = Field(ge=0)
    travel_minutes: int = Field(ge=1)
    enabled: bool = True


class OptimizationProblem(BaseModel):
    campaign_id: str
    source_version: int = 1
    centres: list[CentreInput]
    shelters: list[ShelterInput]
    volunteers: list[VolunteerInput]
    routes: list[RouteInput]
    slots: list[int] = Field(default_factory=lambda: [0, 1, 2, 3])
    slot_duration_minutes: int = 30
    slot_delays: dict[tuple[str, int], int] = Field(default_factory=dict)
    strict_demand: bool = True
    time_limit_seconds: float = SOLVER_TIME_LIMIT_SECONDS


class DeliveryAssignment(BaseModel):
    assignment_id: str
    route_id: str
    centre_id: str
    shelter_id: str
    volunteer_id: str
    vehicle_id: str
    slot: int
    quantity: int
    departure_min: int
    arrival_min: int
    deadline_min: int
    lateness_min: int


class PlanMetrics(BaseModel):
    total_demand: int
    total_delivered: int
    unmet_demand: int
    people_covered: int
    late_deliveries: int
    total_lateness_minutes: int
    changed_assignments: int
    reassigned_volunteers: int
    u_norm: int
    l_norm: int
    v_norm: int
    c_norm: int
    rqs: float


class InfeasibilityDiagnostics(BaseModel):
    reason: str
    failed_constraints: list[str]
    missing_blankets: int
    affected_shelters: list[str]
    recommended_additional_resources: list[str]


class PlanResult(BaseModel):
    plan_id: str
    candidate_id: str = "baseline"
    strategy: str = "INITIAL_OPTIMAL"
    source_version: int = 1
    status: Literal["OPTIMAL", "FEASIBLE", "INFEASIBLE", "UNKNOWN"]
    objective_score: float = 0.0
    assignments: list[DeliveryAssignment] = Field(default_factory=list)
    metrics: PlanMetrics | None = None
    infeasibility: InfeasibilityDiagnostics | None = None
