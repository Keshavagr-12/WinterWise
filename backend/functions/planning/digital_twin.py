"""Operational Digital Twin builder derived from authoritative DynamoDB records."""

from __future__ import annotations

from typing import Any

import networkx as nx


def build_operational_digital_twin(
    campaign_id: str,
    centres: list[dict[str, Any]],
    shelters: list[dict[str, Any]],
    volunteers: list[dict[str, Any]],
    routes: list[dict[str, Any]],
    assignments: list[dict[str, Any]],
    bundles: list[dict[str, Any]] | None = None,
    version: int = 1,
    updated_at: str = "",
) -> dict[str, Any]:
    """
    Construct a NetworkX-backed dependency graph representing:
      Centre -> Bundle -> Pickup -> Delivery -> Shelter
      Volunteer -> Pickup
      Vehicle -> Route -> Delivery
    DynamoDB remains authoritative; this graph is strictly derived & queryable.
    """
    graph = nx.DiGraph()

    for c in centres:
        cid = c["centreId"]
        graph.add_node(
            f"CENTRE:{cid}",
            id=cid,
            type="COLLECTION_CENTRE",
            label=c.get("name", cid),
            status="ACTIVE",
            location={"lat": c.get("lat"), "lng": c.get("lng"), "name": c.get("location", "")},
            availableBlankets=int(c.get("availableBlankets", 0)),
            version=int(c.get("version", version)),
            updatedAt=c.get("updatedAt", updated_at),
        )

    for s in shelters:
        sid = s["shelterId"]
        graph.add_node(
            f"SHELTER:{sid}",
            id=sid,
            type="SHELTER",
            label=s.get("name", sid),
            status=s.get("deliveryStatus", "PENDING"),
            location={"lat": s.get("lat"), "lng": s.get("lng"), "name": s.get("location", "")},
            demand=int(s.get("requiredBlankets", 0)),
            shortage=int(s.get("shortage", 0)),
            urgency=s.get("urgency", "HIGH"),
            version=int(s.get("version", version)),
            updatedAt=s.get("updatedAt", updated_at),
        )

    for v in volunteers:
        vid = v["volunteerId"]
        graph.add_node(
            f"VOLUNTEER:{vid}",
            id=vid,
            type="VOLUNTEER",
            label=v.get("nameHandle", vid),
            status=v.get("status", "AVAILABLE"),
            location={"name": v.get("startLocation", "")},
            transportMode=v.get("transportMode", "VAN"),
            carryingCapacity=int(v.get("carryingCapacity", 0)),
            assignedTrainNumber=v.get("assignedTrainNumber"),
            boardingStationCode=v.get("boardingStationCode"),
            version=int(v.get("version", version)),
            updatedAt=v.get("updatedAt", updated_at),
        )
        train_no = v.get("assignedTrainNumber")
        if train_no:
            tnode = f"TRAIN:{train_no}"
            if tnode not in graph:
                graph.add_node(
                    tnode,
                    id=train_no,
                    type="RAILWAY_TRAIN",
                    label=f"Train {train_no}",
                    status="MONITORED",
                    version=version,
                    updatedAt=updated_at,
                )
            st_code = v.get("boardingStationCode")
            if st_code:
                snode = f"STATION:{st_code}"
                if snode not in graph:
                    graph.add_node(
                        snode,
                        id=st_code,
                        type="RAILWAY_STATION",
                        label=f"Station {st_code}",
                        status="ACTIVE",
                        version=version,
                        updatedAt=updated_at,
                    )
                graph.add_edge(tnode, snode, relation="STOPS_AT")
                graph.add_edge(snode, f"VOLUNTEER:{vid}", relation="CARRIES_VOLUNTEER")
            else:
                graph.add_edge(tnode, f"VOLUNTEER:{vid}", relation="CARRIES_VOLUNTEER")

    route_lookup = {r["routeId"]: r for r in routes}

    for b in bundles or []:
        bid = b["bundleId"]
        cid = b["centreId"]
        graph.add_node(
            f"BUNDLE:{bid}",
            id=bid,
            type="BUNDLE",
            label=f"Bundle {bid} ({b.get('quantity', 0)})",
            status=b.get("status", "AVAILABLE"),
            quantity=int(b.get("quantity", 0)),
            version=int(b.get("version", version)),
            updatedAt=b.get("updatedAt", updated_at),
        )
        if f"CENTRE:{cid}" in graph:
            graph.add_edge(f"CENTRE:{cid}", f"BUNDLE:{bid}", relation="STOCKS_BUNDLE")

    for asg in assignments:
        aid = asg.get("assignment_id") or asg["assignmentId"]
        vid = asg.get("volunteer_id") or asg["volunteerId"]
        cid = asg.get("centre_id") or asg["centreId"]
        sid = asg.get("shelter_id") or asg["shelterId"]
        rid = asg.get("route_id") or asg["routeId"]
        veh_id = (
            asg.get("vehicle_id")
            or asg.get("vehicleId")
            or route_lookup.get(rid, {}).get("vehicleId", "")
        )
        qty = int(asg["quantity"])
        dep_min = asg.get("departure_min", asg.get("departureMin", 0))
        arr_min = asg.get("arrival_min", asg.get("arrivalMin", 0))
        dead_min = asg.get("deadline_min", asg.get("deadlineMin", 180))
        late_min = asg.get("lateness_min", asg.get("latenessMin", 0))

        pickup_node = f"PICKUP:{aid}"
        delivery_node = f"DELIVERY:{aid}"
        route_node = f"ROUTE:{rid}"

        if route_node not in graph:
            r_meta = route_lookup.get(rid, {})
            graph.add_node(
                route_node,
                id=rid,
                type="ROUTE",
                label=f"Route {rid} ({veh_id})",
                status="ENABLED" if r_meta.get("enabled", True) else "DISABLED",
                vehicleId=veh_id,
                travelMinutes=int(r_meta.get("travelMinutes", 30)),
                version=version,
                updatedAt=updated_at,
            )

        graph.add_node(
            pickup_node,
            id=f"pk-{aid}",
            type="PICKUP",
            label=f"Pickup @ {cid} (slot {asg['slot']})",
            status="SCHEDULED",
            quantity=qty,
            slot=asg["slot"],
            departureMin=dep_min,
            version=version,
            updatedAt=updated_at,
        )
        graph.add_node(
            delivery_node,
            id=f"dl-{aid}",
            type="DELIVERY",
            label=f"Deliver {qty} → {sid}",
            status="DELAYED" if late_min > 0 else "SCHEDULED",
            quantity=qty,
            arrivalMin=arr_min,
            deadlineMin=dead_min,
            latenessMin=late_min,
            version=version,
            updatedAt=updated_at,
        )

        # Dependency chains:
        # Centre -> Pickup -> Delivery -> Shelter
        # Volunteer -> Pickup
        # Route -> Delivery
        graph.add_edge(f"CENTRE:{cid}", pickup_node, relation="SUPPLIES", quantity=qty)
        graph.add_edge(f"VOLUNTEER:{vid}", pickup_node, relation="EXECUTES_PICKUP", slot=asg["slot"])
        graph.add_edge(pickup_node, delivery_node, relation="TRANSPORTS", quantity=qty, routeId=rid)
        graph.add_edge(route_node, delivery_node, relation="USES_ROUTE", vehicleId=veh_id)
        graph.add_edge(delivery_node, f"SHELTER:{sid}", relation="FULFILLS", quantity=qty)

    nodes = [{"nodeId": n, **attrs} for n, attrs in graph.nodes(data=True)]
    edges = [
        {"source": u, "target": v, **attrs}
        for u, v, attrs in graph.edges(data=True)
    ]
    return {
        "campaignId": campaign_id,
        "version": version,
        "nodeCount": len(nodes),
        "edgeCount": len(edges),
        "nodes": nodes,
        "edges": edges,
    }
