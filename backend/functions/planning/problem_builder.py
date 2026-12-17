"""Builds an OptimizationProblem from authoritative campaign records in Repository."""

from __future__ import annotations

from typing import Any

from backend.shared.database import Repository
from optimizer.models.domain import (
    URGENCY_PRIORITY_WEIGHT,
    CentreInput,
    OptimizationProblem,
    RouteInput,
    ShelterInput,
    VolunteerInput,
)


def load_campaign_records(
    repo: Repository,
    tenant_id: str,
    campaign_id: str,
) -> dict[str, Any]:
    """Load authoritative centres, shelters, volunteers, routes, and bundles."""
    base_type = f"TENANT#{tenant_id}#CAMP#{campaign_id}#TYPE#"
    centres, _ = repo.query(f"{base_type}CENTRE", index_name="GSI1")
    shelters, _ = repo.query(f"{base_type}SHELTER", index_name="GSI1")
    volunteers, _ = repo.query(f"{base_type}VOL", index_name="GSI1")
    routes, _ = repo.query(f"{base_type}ROUTE", index_name="GSI1")
    bundles, _ = repo.query(f"{base_type}BUNDLE", index_name="GSI1")
    campaign = repo.get_item(f"TENANT#{tenant_id}#CAMP#{campaign_id}", "META", consistent_read=True)
    return {
        "campaign": campaign,
        "centres": centres,
        "shelters": shelters,
        "volunteers": volunteers,
        "routes": routes,
        "bundles": bundles,
    }


def build_problem_from_records(
    campaign_id: str,
    records: dict[str, Any],
    source_version: int = 1,
    strict_demand: bool = True,
    horizon_minutes: int = 240,
    slot_delays: dict[tuple[str, int], int] | None = None,
) -> OptimizationProblem:
    """Convert DynamoDB records into a clean OptimizationProblem."""
    slot_dur = 30
    num_slots = max(2, min(12, horizon_minutes // slot_dur))
    slots = list(range(num_slots))

    centres = [
        CentreInput(
            centre_id=c["centreId"],
            name=c.get("name", c["centreId"]),
            available_blankets=int(c.get("availableBlankets", 0)),
        )
        for c in records["centres"]
    ]
    shelters = [
        ShelterInput(
            shelter_id=s["shelterId"],
            name=s.get("name", s["shelterId"]),
            demand=max(0, int(s.get("requiredBlankets", 0)) - int(s.get("currentStock", 0))),
            priority=URGENCY_PRIORITY_WEIGHT.get(str(s.get("urgency", "HIGH")), 3),
            deadline_minutes=int(s.get("deadlineMinutes", 180)),
            beneficiaries=int(s.get("beneficiaries", 0)),
        )
        for s in records["shelters"]
    ]
    volunteers = [
        VolunteerInput(
            volunteer_id=v["volunteerId"],
            name_handle=v.get("nameHandle", v["volunteerId"]),
            carrying_capacity=int(v.get("carryingCapacity", 0)),
            max_trips_day=int(v.get("maxTripsDay", 2)),
            available_slots=[
                int(sl) for sl in v.get("availabilitySlots", slots) if int(sl) in slots
            ],
            transport_mode=v.get("transportMode", "VAN"),
        )
        for v in records["volunteers"]
        if v.get("status", "AVAILABLE") != "UNAVAILABLE"
    ]
    routes = [
        RouteInput(
            route_id=r["routeId"],
            centre_id=r["centreId"],
            shelter_id=r["shelterId"],
            vehicle_id=r["vehicleId"],
            vehicle_capacity=int(r.get("vehicleCapacity", 0)),
            travel_minutes=int(r.get("travelMinutes", 30)),
            enabled=bool(r.get("enabled", True)),
        )
        for r in records["routes"]
    ]

    return OptimizationProblem(
        campaign_id=campaign_id,
        source_version=source_version,
        centres=centres,
        shelters=shelters,
        volunteers=volunteers,
        routes=routes,
        slots=slots,
        slot_duration_minutes=slot_dur,
        slot_delays=slot_delays or {},
        strict_demand=strict_demand,
    )
