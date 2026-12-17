"""Deterministic Ripple Impact Engine over the Operational Digital Twin."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from pydantic import BaseModel, Field

from backend.functions.planning.digital_twin import build_operational_digital_twin


class CausalPath(BaseModel):
    path: list[str]
    reason: str
    affected_blankets: int
    delay_minutes: int
    shelter_id: str


class ShelterImpact(BaseModel):
    shelter_id: str
    shelter_name: str
    affected_blankets: int
    at_risk_beneficiaries: int
    projected_delay_minutes: int
    severity: str


class RippleImpactReport(BaseModel):
    disruption_id: str
    source_version: int
    event_type: str
    source: str = "SIMULATED"
    directly_affected_entities: list[str] = Field(default_factory=list)
    indirectly_affected_entities: list[str] = Field(default_factory=list)
    affected_assignment_ids: list[str] = Field(default_factory=list)
    affected_blankets: int = 0
    at_risk_beneficiaries: int = 0
    delayed_deliveries: int = 0
    impact_severity: str = "MEDIUM"
    causal_paths: list[CausalPath] = Field(default_factory=list)
    shelter_impacts: list[ShelterImpact] = Field(default_factory=list)
    recovery_requirements: list[str] = Field(default_factory=list)
    nodes: list[dict[str, Any]] = Field(default_factory=list)
    edges: list[dict[str, Any]] = Field(default_factory=list)


def analyze_ripple_impact(
    campaign_id: str,
    records: dict[str, Any],
    assignments: list[dict[str, Any]],
    disruption: dict[str, Any],
    source_version: int = 1,
) -> RippleImpactReport:
    """
    Deterministically traverse Digital Twin dependencies to identify direct/indirect
    causal impact, affected blanket quantities, at-risk beneficiaries, and shelter delays.
    """
    twin = build_operational_digital_twin(
        campaign_id=campaign_id,
        centres=records["centres"],
        shelters=records["shelters"],
        volunteers=records["volunteers"],
        routes=records["routes"],
        assignments=assignments,
        bundles=records.get("bundles", []),
        version=source_version,
    )

    event_type = disruption.get("eventType", "TRAIN_DELAY")
    affected_entity = disruption.get("affectedEntityId", "")
    delay_min = int(disruption.get("delayMinutes", 0))
    disruption_id = disruption.get("disruptionId", "disr-sim")

    shelter_map = {s["shelterId"]: s for s in records["shelters"]}
    direct_entities: set[str] = {affected_entity}
    indirect_entities: set[str] = set()
    affected_asgs: list[dict[str, Any]] = []

    for asg in assignments:
        vid = asg.get("volunteer_id") or asg.get("volunteerId")
        rid = asg.get("route_id") or asg.get("routeId")
        cid = asg.get("centre_id") or asg.get("centreId")
        sid = asg.get("shelter_id") or asg.get("shelterId")
        aid = asg.get("assignment_id") or asg.get("assignmentId")

        is_hit = False
        if event_type in {"TRAIN_DELAY", "VOLUNTEER_DELAY", "MISSED_PICKUP"} and vid == affected_entity:
            is_hit = True
        elif event_type in {"ROAD_CLOSURE", "VEHICLE_BREAKDOWN"} and rid == affected_entity:
            is_hit = True
        elif event_type == "INVENTORY_SHORTAGE" and cid == affected_entity:
            is_hit = True
        elif event_type == "SHELTER_DEMAND_CHANGE" and sid == affected_entity:
            is_hit = True
        elif event_type == "MULTI_DISRUPTION" and (
            vid == affected_entity or rid == affected_entity or cid == affected_entity or sid == affected_entity
        ):
            is_hit = True

        if is_hit:
            affected_asgs.append(asg)
            indirect_entities.update([f"PICKUP:{aid}", f"DELIVERY:{aid}", f"SHELTER:{sid}", f"ROUTE:{rid}"])

    causal_paths: list[CausalPath] = []
    shelter_qty: dict[str, int] = defaultdict(int)
    shelter_delay: dict[str, int] = defaultdict(int)
    affected_asg_ids: list[str] = []

    for asg in affected_asgs:
        aid = asg.get("assignment_id") or asg.get("assignmentId")
        vid = asg.get("volunteer_id") or asg.get("volunteerId")
        cid = asg.get("centre_id") or asg.get("centreId")
        sid = asg.get("shelter_id") or asg.get("shelterId")
        rid = asg.get("route_id") or asg.get("routeId")
        qty = int(asg["quantity"])
        arr_min = int(asg.get("arrival_min", asg.get("arrivalMin", 0))) + delay_min
        dead_min = int(asg.get("deadline_min", asg.get("deadlineMin", 180)))
        projected_late = max(0, arr_min - dead_min) if delay_min > 0 else delay_min

        affected_asg_ids.append(aid)
        shelter_qty[sid] += qty
        shelter_delay[sid] = max(shelter_delay[sid], projected_late if projected_late > 0 else delay_min)

        causal_paths.append(
            CausalPath(
                path=[f"VOLUNTEER:{vid}", f"PICKUP:{aid}", f"ROUTE:{rid}", f"DELIVERY:{aid}", f"SHELTER:{sid}"],
                reason=(
                    f"{event_type} on {affected_entity} (+{delay_min}m) delays pickup from {cid} "
                    f"and threatens delivery of {qty} blankets to {sid}"
                ),
                affected_blankets=qty,
                delay_minutes=delay_min,
                shelter_id=sid,
            )
        )

    shelter_impacts: list[ShelterImpact] = []
    total_at_risk_ben = 0
    for sid, qty in shelter_qty.items():
        sh = shelter_map.get(sid, {})
        req = max(1, int(sh.get("requiredBlankets", qty)))
        ben = int(sh.get("beneficiaries", qty))
        at_risk = round(ben * min(1.0, qty / req))
        total_at_risk_ben += at_risk
        sh_sev = "CRITICAL" if sh.get("urgency") == "CRITICAL" or qty >= 100 else "HIGH"
        shelter_impacts.append(
            ShelterImpact(
                shelter_id=sid,
                shelter_name=sh.get("name", sid),
                affected_blankets=qty,
                at_risk_beneficiaries=at_risk,
                projected_delay_minutes=shelter_delay[sid],
                severity=sh_sev,
            )
        )

    affected_blankets = sum(shelter_qty.values())
    delayed_count = len(affected_asgs)
    if affected_blankets >= 100 or any(s.severity == "CRITICAL" for s in shelter_impacts):
        overall_sev = "CRITICAL"
    elif affected_blankets > 0:
        overall_sev = "HIGH"
    else:
        overall_sev = "LOW"

    # Annotate graph nodes & edges with real impact state for React Flow rendering
    hit_node_ids = direct_entities | indirect_entities | {f"VOLUNTEER:{affected_entity}", f"ROUTE:{affected_entity}"}
    direct_node_ids = {
        f"VOLUNTEER:{affected_entity}",
        f"ROUTE:{affected_entity}",
        f"CENTRE:{affected_entity}",
        f"SHELTER:{affected_entity}",
    }
    annotated_nodes = []
    for n in twin["nodes"]:
        nid = n["nodeId"]
        if nid in direct_node_ids:
            state = "DISRUPTED"
        elif nid in hit_node_ids:
            state = "RIPPLE_AT_RISK"
        else:
            state = "NORMAL"
        annotated_nodes.append({**n, "impactState": state})

    annotated_edges = []
    for e in twin["edges"]:
        is_edge_hit = e["source"] in hit_node_ids and e["target"] in hit_node_ids
        annotated_edges.append({**e, "impactState": "RIPPLE_AT_RISK" if is_edge_hit else "NORMAL"})

    reqs = []
    if affected_blankets > 0:
        reqs.append(f"Reallocate or reschedule {affected_blankets} blankets across {len(shelter_impacts)} shelter(s)")
    if event_type in {"ROAD_CLOSURE", "VEHICLE_BREAKDOWN"}:
        reqs.append(f"Reroute deliveries avoiding {affected_entity}")
    if event_type in {"TRAIN_DELAY", "VOLUNTEER_DELAY", "MISSED_PICKUP"}:
        reqs.append(f"Reassign or shift slots for delayed volunteer {affected_entity}")

    return RippleImpactReport(
        disruption_id=disruption_id,
        source_version=source_version,
        event_type=event_type,
        source=disruption.get("source", "SIMULATED"),
        directly_affected_entities=sorted(direct_entities),
        indirectly_affected_entities=sorted(indirect_entities),
        affected_assignment_ids=affected_asg_ids,
        affected_blankets=affected_blankets,
        at_risk_beneficiaries=total_at_risk_ben,
        delayed_deliveries=delayed_count,
        impact_severity=overall_sev,
        causal_paths=causal_paths,
        shelter_impacts=shelter_impacts,
        recovery_requirements=reqs,
        nodes=annotated_nodes,
        edges=annotated_edges,
    )
