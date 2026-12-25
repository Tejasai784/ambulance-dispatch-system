"""
108-Style Multi-Role Ambulance Dispatch & Live Tracking Service.
Coordinates:
- Caller Emergency Request + GPS/Address Capture
- Atomic Nearest-Free Ambulance Selection (by live road ETA, not straight-line)
- Pre-Arrival Hospital Triage Delivery + ER Acknowledgement / Diversion
- Live Ambulance GPS Telemetry + EMT Vitals Updates
- Traffic Police Green Corridor Alerts & Live Congestion Clearing
- Dynamic Roadblock Detour Replanning
"""

import time
import uuid
from typing import Any, Dict, List, Optional, Set, Tuple

import database as db
from road_data import describe_node_location, get_city_graph, haversine_m
from road_engine import (
    _search_road_segment,
    _summarize_route_metrics,
    find_nearest_node,
    prepare_weighted_graph,
    rank_hospitals_from_node,
)


def _compute_leg_route(
    city_graph: Dict[str, Any],
    wgraph: Dict[str, Any],
    from_node: str,
    to_node: str,
    algorithm: str,
) -> Dict[str, Any]:
    res = _search_road_segment(wgraph, from_node, to_node, algorithm)
    if not res["success"]:
        return {
            "success": False,
            "message": res["message"],
            "distance_m": 0.0,
            "distance_km": 0.0,
            "travel_time_sec": 0.0,
            "free_flow_time_sec": 0.0,
            "traffic_delay_sec": 0.0,
            "hops": 0,
            "nodes_expanded": res["nodes_expanded"],
            "execution_time_ms": res["execution_time_ms"],
            "path_edges": [],
            "polyline": [],
            "directions": [],
        }

    summary = _summarize_route_metrics(res["edges"])
    return {
        "success": True,
        "message": res["message"],
        "distance_m": summary["distance_m"],
        "distance_km": round(summary["distance_m"] / 1000.0, 2),
        "travel_time_sec": summary["travel_time_sec"],
        "free_flow_time_sec": summary["free_flow_time_sec"],
        "traffic_delay_sec": summary["traffic_delay_sec"],
        "hops": summary["hops"],
        "nodes_expanded": res["nodes_expanded"],
        "execution_time_ms": res["execution_time_ms"],
        "path_edges": res["edges"],
        "polyline": summary["polyline"],
        "directions": summary["directions"],
    }


def _extract_corridor_streets(route1: Dict[str, Any], route2: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Extracts unique streets + congested edges along the dispatch corridor for Traffic Police."""
    corridor: List[Dict[str, Any]] = []
    seen_names: Set[str] = set()
    for leg_name, route in (("TO_PATIENT", route1), ("TO_HOSPITAL", route2)):
        for e in route.get("path_edges", []):
            key = f"{leg_name}:{e['name']}"
            if key not in seen_names:
                seen_names.add(key)
                corridor.append({
                    "leg": leg_name,
                    "edge_id": e["id"],
                    "street": e["name"],
                    "highway": e["highway"],
                    "congestion_level": e["congestion_level"],
                    "length_m": e["length_m"],
                    "travel_time_sec": e["travel_time_sec"],
                })
    # Prioritize jam and slow streets first, keeping full ordered list concise
    return corridor[:25]


def get_enriched_incident(incident_id: str) -> Optional[Dict[str, Any]]:
    inc = db.get_incident(incident_id)
    if not inc:
        return None
    amb = db.get_ambulance(inc["assigned_ambulance_id"]) if inc.get("assigned_ambulance_id") else None
    inc["ambulance"] = amb
    inc["audit_events"] = db.list_audit_events(inc["id"])
    return inc


def list_enriched_incidents(
    city_id: Optional[str] = None,
    hospital_id: Optional[str] = None,
    active_only: bool = False,
) -> List[Dict[str, Any]]:
    incidents = db.list_incidents(city_id=city_id, hospital_id=hospital_id, active_only=active_only)
    amb_map = {a["id"]: a for a in db.list_ambulances(city_id=city_id)}
    for inc in incidents:
        aid = inc.get("assigned_ambulance_id")
        inc["ambulance"] = amb_map.get(aid) if aid else (db.get_ambulance(aid) if aid else None)
    return incidents


def create_emergency_request(req_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Processes a 108 emergency request:
    1. Captures caller coordinates & readable pickup location.
    2. Ranks all FREE ambulances by actual road ETA and atomically claims the fastest one.
    3. Ranks nearby hospitals from patient location & selects the fastest reachable hospital.
    4. Solves Leg 1 (Ambulance -> Patient) and Leg 2 (Patient -> Hospital).
    5. Creates pre-arrival Hospital Triage record and optional Traffic Police Green Corridor alert.
    """
    city_id = req_data.get("city_id", "bengaluru_indiranagar")
    city_graph = get_city_graph(city_id)
    db.ensure_city_fleet(city_graph)

    algorithm = req_data.get("algorithm", "astar").lower()
    traffic_scenario = req_data.get("traffic_scenario", "rush_hour").lower()
    wgraph = prepare_weighted_graph(city_graph, traffic_scenario=traffic_scenario, optimize_by="time")

    pickup_lat = float(req_data["pickup_lat"])
    pickup_lon = float(req_data["pickup_lon"])
    pickup_node = find_nearest_node(city_graph, pickup_lat, pickup_lon)
    pickup_coord = city_graph["nodes"][pickup_node]
    pickup_address = (req_data.get("pickup_address") or "").strip() or describe_node_location(city_graph, pickup_node)

    free_ambulances = db.list_ambulances(city_id=city_id, status_filter="FREE")
    if not free_ambulances:
        raise ValueError("No FREE ambulances currently available in this city. Complete an active trip or reset fleet.")

    # Evaluate every FREE ambulance by actual road ETA to pickup_node
    candidates: List[Tuple[float, Dict[str, Any], Dict[str, Any]]] = []
    for amb in free_ambulances:
        amb_node = amb["node_id"] if amb["node_id"] in city_graph["nodes"] else find_nearest_node(city_graph, amb["lat"], amb["lon"])
        leg1 = _compute_leg_route(city_graph, wgraph, amb_node, pickup_node, algorithm)
        if leg1["success"]:
            candidates.append((leg1["travel_time_sec"], amb, leg1))

    if not candidates:
        raise ValueError("No reachable FREE ambulance could route to the pickup location.")

    candidates.sort(key=lambda item: item[0])

    incident_id = f"INC-{int(time.time())}-{uuid.uuid4().hex[:4].upper()}"
    tracking_token = f"TRK-{uuid.uuid4().hex[:8].upper()}"

    chosen_amb: Optional[Dict[str, Any]] = None
    chosen_leg1: Optional[Dict[str, Any]] = None
    for _, amb, leg1 in candidates:
        if db.atomic_claim_ambulance(amb["id"], incident_id, new_status="ASSIGNED"):
            chosen_amb = db.get_ambulance(amb["id"])
            chosen_leg1 = leg1
            break

    if not chosen_amb or not chosen_leg1:
        raise ValueError("Concurrent dispatch conflict: free ambulances were claimed simultaneously. Please retry.")

    # Rank nearby hospitals from pickup location
    hospital_rankings = rank_hospitals_from_node(city_graph, wgraph, pickup_node)
    preferred_hosp_id = req_data.get("preferred_hospital_id")
    selected_hospital: Optional[Dict[str, Any]] = None
    if preferred_hosp_id:
        for h in city_graph["hospitals"]:
            if h["id"] == preferred_hosp_id:
                selected_hospital = h
                break
    if selected_hospital is None:
        reachable_hosps = [r for r in hospital_rankings if r["reachable"]]
        chosen_hid = reachable_hosps[0]["hospital_id"] if reachable_hosps else city_graph["hospitals"][0]["id"]
        selected_hospital = next(h for h in city_graph["hospitals"] if h["id"] == chosen_hid)

    leg2 = _compute_leg_route(city_graph, wgraph, pickup_node, selected_hospital["node_id"], algorithm)
    if not leg2["success"]:
        # Fallback: release ambulance if hospital unreachable
        db.update_ambulance(chosen_amb["id"], status="FREE", current_incident_id=None)
        raise ValueError(f"Selected hospital {selected_hospital['name']} is unreachable from pickup location.")

    straight_km = round(
        haversine_m(chosen_amb["lat"], chosen_amb["lon"], pickup_coord["lat"], pickup_coord["lon"]) / 1000.0,
        2,
    )
    corridor_streets = _extract_corridor_streets(chosen_leg1, leg2)
    notify_police = bool(req_data.get("notify_traffic_police", True))
    total_eta_sec = round(chosen_leg1["travel_time_sec"] + leg2["travel_time_sec"], 1)
    total_km = round(chosen_leg1["distance_km"] + leg2["distance_km"], 2)

    record = {
        "id": incident_id,
        "tracking_token": tracking_token,
        "city_id": city_id,
        "status": "DISPATCHED",
        "caller_name": req_data["caller_name"],
        "caller_phone": req_data["caller_phone"],
        "pickup_lat": pickup_coord["lat"],
        "pickup_lon": pickup_coord["lon"],
        "pickup_address": pickup_address,
        "pickup_node_id": pickup_node,
        "patient_name": req_data.get("patient_name") or "Unknown Patient",
        "patient_age": req_data.get("patient_age"),
        "patient_gender": req_data.get("patient_gender") or "Unspecified",
        "emergency_type": req_data.get("emergency_type") or "Road Trauma / Accident",
        "severity": req_data.get("severity", "CRITICAL").upper(),
        "conscious": req_data.get("conscious") or "Unknown",
        "breathing": req_data.get("breathing") or "Unknown",
        "blood_group": req_data.get("blood_group") or "Unknown",
        "vitals": {"bp": "Pending EMT", "pulse_bpm": None, "spo2_pct": None, "emt_notes": ""},
        "symptoms_notes": req_data.get("symptoms_notes") or "",
        "assigned_ambulance_id": chosen_amb["id"],
        "hospital_id": selected_hospital["id"],
        "hospital_name": selected_hospital["name"],
        "hospital_lat": selected_hospital["lat"],
        "hospital_lon": selected_hospital["lon"],
        "hospital_node_id": selected_hospital["node_id"],
        "hospital_ack_status": "PENDING",
        "hospital_notes": "",
        "active_leg": "TO_PATIENT",
        "algorithm": algorithm,
        "traffic_scenario": traffic_scenario,
        "route_to_patient": chosen_leg1,
        "route_to_hospital": leg2,
        "hospital_rankings": hospital_rankings,
        "blocked_edges": [],
        "traffic_overrides": {},
        "eta_sec": chosen_leg1["travel_time_sec"],
        "distance_km": chosen_leg1["distance_km"],
        "straight_line_km": straight_km,
        "police_alert_sent": notify_police,
        "police_corridor_status": "ALERTED" if notify_police else "NONE",
        "police_unit": "108 Automated Corridor Dispatch" if notify_police else "",
        "police_notes": "Priority green-corridor clearance requested." if notify_police else "",
        "police_corridor_streets": corridor_streets,
    }

    incident = db.insert_incident(record)

    db.add_audit_event(
        incident_id,
        "CALLER",
        "REQUEST_CREATED",
        f"108 request by {req_data['caller_name']} at {pickup_address} ({record['severity']} - {record['emergency_type']}).",
    )
    db.add_audit_event(
        incident_id,
        "DISPATCH_CORE",
        "AMBULANCE_ASSIGNED",
        f"Assigned fastest free unit {chosen_amb['vehicle_number']} ({chosen_amb['driver_name']}) — Pickup ETA {round(chosen_leg1['travel_time_sec'])}s ({chosen_leg1['distance_km']} km), Total Mission {total_km} km / {round(total_eta_sec)}s.",
    )
    db.add_audit_event(
        incident_id,
        "HOSPITAL",
        "TRIAGE_PACKET_SENT",
        f"Pre-arrival patient details transmitted to {selected_hospital['name']} ER ({record['patient_name']}, {record['emergency_type']}).",
    )
    if notify_police:
        top_jams = [s["street"] for s in corridor_streets if s["congestion_level"] in {"jam", "slow"}][:3]
        jam_str = ", ".join(top_jams) if top_jams else "route corridor"
        db.add_audit_event(
            incident_id,
            "TRAFFIC_POLICE",
            "CORRIDOR_ALERT_SENT",
            f"Green-corridor clearance alert dispatched to Traffic Police for {jam_str}.",
        )

    return get_enriched_incident(incident["id"])  # type: ignore


def update_ambulance_telemetry(
    ambulance_id: str,
    lat: float,
    lon: float,
    speed_kmh: float = 35.0,
    heading_deg: float = 0.0,
) -> Dict[str, Any]:
    """Updates ambulance live GPS position and refreshes active incident remaining ETA."""
    amb = db.get_ambulance(ambulance_id)
    if not amb:
        raise ValueError(f"Ambulance '{ambulance_id}' not found.")

    city_graph = get_city_graph(amb["city_id"])
    snap_node = find_nearest_node(city_graph, lat, lon)
    updated_amb = db.update_ambulance(
        ambulance_id,
        lat=lat,
        lon=lon,
        node_id=snap_node,
        speed_kmh=speed_kmh,
        heading_deg=heading_deg,
    )

    updated_inc = None
    inc_id = amb.get("current_incident_id")
    if inc_id:
        inc = db.get_incident(inc_id)
        if inc and inc["status"] not in {"ARRIVED_HOSPITAL", "COMPLETED", "CANCELLED"}:
            target_node = inc["pickup_node_id"] if inc["active_leg"] == "TO_PATIENT" else inc["hospital_node_id"]
            if snap_node == target_node:
                updated_inc = db.update_incident(inc_id, eta_sec=0.0, distance_km=0.0)
            else:
                wgraph = prepare_weighted_graph(
                    city_graph,
                    traffic_scenario=inc["traffic_scenario"],
                    optimize_by="time",
                    blocked_edges=set(inc["blocked_edges"]),
                    traffic_overrides=inc["traffic_overrides"],
                )
                rem_route = _compute_leg_route(city_graph, wgraph, snap_node, target_node, inc["algorithm"])
                if rem_route["success"]:
                    updated_inc = db.update_incident(
                        inc_id,
                        eta_sec=rem_route["travel_time_sec"],
                        distance_km=rem_route["distance_km"],
                    )
                else:
                    updated_inc = inc
        elif inc:
            updated_inc = inc

    return {
        "ambulance": updated_amb,
        "incident": get_enriched_incident(updated_inc["id"]) if updated_inc else None,
    }


def update_emt_vitals(incident_id: str, vitals_data: Dict[str, Any]) -> Dict[str, Any]:
    inc = db.get_incident(incident_id)
    if not inc:
        raise ValueError(f"Incident '{incident_id}' not found.")

    vitals = dict(inc.get("vitals", {}))
    updates: Dict[str, Any] = {}
    summary_parts: List[str] = []

    if vitals_data.get("bp") is not None:
        vitals["bp"] = vitals_data["bp"]
        summary_parts.append(f"BP {vitals_data['bp']}")
    if vitals_data.get("pulse_bpm") is not None:
        vitals["pulse_bpm"] = vitals_data["pulse_bpm"]
        summary_parts.append(f"Pulse {vitals_data['pulse_bpm']} bpm")
    if vitals_data.get("spo2_pct") is not None:
        vitals["spo2_pct"] = vitals_data["spo2_pct"]
        summary_parts.append(f"SpO2 {vitals_data['spo2_pct']}%")
    if vitals_data.get("emt_notes") is not None:
        vitals["emt_notes"] = vitals_data["emt_notes"]
    if vitals_data.get("conscious"):
        updates["conscious"] = vitals_data["conscious"]
    if vitals_data.get("breathing"):
        updates["breathing"] = vitals_data["breathing"]

    updates["vitals"] = vitals
    db.update_incident(inc["id"], **updates)

    msg = "EMT updated live patient vitals prior to arrival"
    if summary_parts:
        msg += f" ({', '.join(summary_parts)})"
    db.add_audit_event(inc["id"], "AMBULANCE", "VITALS_UPDATED", msg + ".")
    return get_enriched_incident(inc["id"])  # type: ignore


def advance_incident_status(incident_id: str, action: str, notes: Optional[str] = None) -> Dict[str, Any]:
    inc = db.get_incident(incident_id)
    if not inc:
        raise ValueError(f"Incident '{incident_id}' not found.")

    amb_id = inc.get("assigned_ambulance_id")
    act = action.lower()

    if act == "en_route":
        db.update_incident(inc["id"], status="EN_ROUTE_TO_PATIENT", active_leg="TO_PATIENT")
        if amb_id:
            db.update_ambulance(amb_id, status="EN_ROUTE_TO_PATIENT")
        db.add_audit_event(inc["id"], "AMBULANCE", "EN_ROUTE", notes or "Ambulance departed toward patient location.")

    elif act == "arrived_scene":
        db.update_incident(inc["id"], status="AT_SCENE", eta_sec=0.0, distance_km=0.0)
        if amb_id:
            db.update_ambulance(
                amb_id,
                status="AT_SCENE",
                lat=inc["pickup_lat"],
                lon=inc["pickup_lon"],
                node_id=inc["pickup_node_id"],
                speed_kmh=0.0,
            )
        db.add_audit_event(inc["id"], "AMBULANCE", "ARRIVED_SCENE", notes or "Ambulance arrived at patient location.")

    elif act == "patient_picked_up":
        r2 = inc["route_to_hospital"]
        db.update_incident(
            inc["id"],
            status="TRANSPORTING",
            active_leg="TO_HOSPITAL",
            eta_sec=r2.get("travel_time_sec", 0.0),
            distance_km=r2.get("distance_km", 0.0),
        )
        if amb_id:
            db.update_ambulance(
                amb_id,
                status="TRANSPORTING_TO_HOSPITAL",
                lat=inc["pickup_lat"],
                lon=inc["pickup_lon"],
                node_id=inc["pickup_node_id"],
            )
        db.add_audit_event(
            inc["id"],
            "AMBULANCE",
            "PATIENT_PICKED_UP",
            notes or f"Patient onboarded. En route to {inc['hospital_name']} (ETA {round(r2.get('travel_time_sec', 0))}s).",
        )

    elif act == "arrived_hospital":
        db.update_incident(inc["id"], status="ARRIVED_HOSPITAL", eta_sec=0.0, distance_km=0.0)
        if amb_id:
            db.update_ambulance(
                amb_id,
                status="AT_HOSPITAL",
                lat=inc["hospital_lat"],
                lon=inc["hospital_lon"],
                node_id=inc["hospital_node_id"],
                speed_kmh=0.0,
            )
        db.add_audit_event(
            inc["id"],
            "AMBULANCE",
            "ARRIVED_HOSPITAL",
            notes or f"Patient handed over safely at {inc['hospital_name']} ER.",
        )

    elif act == "complete":
        db.update_incident(inc["id"], status="COMPLETED", eta_sec=0.0, distance_km=0.0)
        if amb_id:
            db.update_ambulance(amb_id, status="FREE", current_incident_id=None, speed_kmh=0.0)
        db.add_audit_event(inc["id"], "DISPATCH_CORE", "MISSION_COMPLETED", notes or "Mission closed; ambulance returned to FREE fleet pool.")

    elif act == "cancel":
        db.update_incident(inc["id"], status="CANCELLED")
        if amb_id:
            db.update_ambulance(amb_id, status="FREE", current_incident_id=None, speed_kmh=0.0)
        db.add_audit_event(inc["id"], "DISPATCH_CORE", "MISSION_CANCELLED", notes or "Request cancelled; ambulance released to FREE pool.")

    else:
        raise ValueError(f"Unsupported action '{action}'")

    return get_enriched_incident(inc["id"])  # type: ignore


def hospital_acknowledge(incident_id: str, hospital_id: str, ack_status: str, notes: str = "") -> Dict[str, Any]:
    inc = db.get_incident(incident_id)
    if not inc:
        raise ValueError(f"Incident '{incident_id}' not found.")

    if ack_status != "DIVERT_REQUESTED":
        db.update_incident(inc["id"], hospital_ack_status=ack_status, hospital_notes=notes)
        label = "ICU & Trauma Team Ready" if ack_status == "ICU_READY" else "ER Bed Confirmed"
        db.add_audit_event(
            inc["id"],
            "HOSPITAL",
            ack_status,
            f"{inc['hospital_name']} confirmed: {label}." + (f" ({notes})" if notes else ""),
        )
        return get_enriched_incident(inc["id"])  # type: ignore

    # Diversion requested: route to next fastest reachable hospital!
    city_graph = get_city_graph(inc["city_id"])
    wgraph = prepare_weighted_graph(
        city_graph,
        traffic_scenario=inc["traffic_scenario"],
        optimize_by="time",
        blocked_edges=set(inc["blocked_edges"]),
        traffic_overrides=inc["traffic_overrides"],
    )
    amb = db.get_ambulance(inc["assigned_ambulance_id"]) if inc.get("assigned_ambulance_id") else None
    anchor_node = (
        amb["node_id"]
        if (amb and inc["active_leg"] == "TO_HOSPITAL" and amb["node_id"] in city_graph["nodes"])
        else inc["pickup_node_id"]
    )
    rankings = rank_hospitals_from_node(city_graph, wgraph, anchor_node)
    alternates = [r for r in rankings if r["reachable"] and r["hospital_id"] != inc["hospital_id"]]
    if not alternates:
        raise ValueError("No alternate reachable hospital available for diversion.")

    next_hosp_rank = alternates[0]
    next_hosp = next(h for h in city_graph["hospitals"] if h["id"] == next_hosp_rank["hospital_id"])
    new_leg2 = _compute_leg_route(city_graph, wgraph, anchor_node, next_hosp["node_id"], inc["algorithm"])
    if not new_leg2["success"]:
        raise ValueError("Failed to compute diversion route to alternate hospital.")

    corridor_streets = _extract_corridor_streets(inc["route_to_patient"], new_leg2)
    update_fields: Dict[str, Any] = {
        "hospital_id": next_hosp["id"],
        "hospital_name": next_hosp["name"],
        "hospital_lat": next_hosp["lat"],
        "hospital_lon": next_hosp["lon"],
        "hospital_node_id": next_hosp["node_id"],
        "hospital_ack_status": "PENDING",
        "hospital_notes": f"Diverted from {inc['hospital_name']}: {notes}".strip(),
        "route_to_hospital": new_leg2,
        "hospital_rankings": rankings,
        "police_corridor_streets": corridor_streets,
    }
    if inc["active_leg"] == "TO_HOSPITAL":
        update_fields["eta_sec"] = new_leg2["travel_time_sec"]
        update_fields["distance_km"] = new_leg2["distance_km"]

    old_name = inc["hospital_name"]
    db.update_incident(inc["id"], **update_fields)
    db.add_audit_event(
        inc["id"],
        "HOSPITAL",
        "DIVERTED",
        f"{old_name} requested ER diversion. Ambulance automatically rerouted to next fastest hospital: {next_hosp['name']} (ETA {round(new_leg2['travel_time_sec'])}s).",
    )
    return get_enriched_incident(inc["id"])  # type: ignore


def traffic_police_action(
    incident_id: str,
    corridor_status: str,
    officer_unit: str = "Traffic Control Room",
    notes: str = "",
    clear_route_congestion: bool = False,
) -> Dict[str, Any]:
    inc = db.get_incident(incident_id)
    if not inc:
        raise ValueError(f"Incident '{incident_id}' not found.")

    city_graph = get_city_graph(inc["city_id"])
    overrides = dict(inc.get("traffic_overrides", {}))
    old_eta = float(inc.get("eta_sec", 0.0))

    if clear_route_congestion or corridor_status == "CORRIDOR_CLEAR":
        for route in (inc["route_to_patient"], inc["route_to_hospital"]):
            for edge in route.get("path_edges", []):
                overrides[edge["id"]] = 0.65  # Green wave speed priority along corridor

    wgraph = prepare_weighted_graph(
        city_graph,
        traffic_scenario=inc["traffic_scenario"],
        optimize_by="time",
        blocked_edges=set(inc["blocked_edges"]),
        traffic_overrides=overrides,
    )

    amb = db.get_ambulance(inc["assigned_ambulance_id"]) if inc.get("assigned_ambulance_id") else None
    amb_node = amb["node_id"] if (amb and amb["node_id"] in city_graph["nodes"]) else inc["pickup_node_id"]

    new_leg1 = (
        _compute_leg_route(city_graph, wgraph, amb_node, inc["pickup_node_id"], inc["algorithm"])
        if inc["active_leg"] == "TO_PATIENT"
        else inc["route_to_patient"]
    )
    hosp_start = amb_node if inc["active_leg"] == "TO_HOSPITAL" else inc["pickup_node_id"]
    new_leg2 = _compute_leg_route(city_graph, wgraph, hosp_start, inc["hospital_node_id"], inc["algorithm"])

    active_route = new_leg1 if inc["active_leg"] == "TO_PATIENT" else new_leg2
    new_eta = active_route["travel_time_sec"] if active_route["success"] else old_eta

    db.update_incident(
        inc["id"],
        police_alert_sent=True,
        police_corridor_status=corridor_status,
        police_unit=officer_unit,
        police_notes=notes,
        traffic_overrides=overrides,
        route_to_patient=new_leg1 if new_leg1["success"] else inc["route_to_patient"],
        route_to_hospital=new_leg2 if new_leg2["success"] else inc["route_to_hospital"],
        police_corridor_streets=_extract_corridor_streets(
            new_leg1 if new_leg1["success"] else inc["route_to_patient"],
            new_leg2 if new_leg2["success"] else inc["route_to_hospital"],
        ),
        eta_sec=new_eta,
    )

    saved_sec = max(0, round(old_eta - new_eta))
    action_msg = f"{officer_unit} set corridor status to {corridor_status}."
    if clear_route_congestion or corridor_status == "CORRIDOR_CLEAR":
        action_msg += f" Green wave active — active ETA reduced by {saved_sec}s (now {round(new_eta)}s)."
    if notes:
        action_msg += f" Note: {notes}"

    db.add_audit_event(inc["id"], "TRAFFIC_POLICE", f"POLICE_{corridor_status}", action_msg)
    return get_enriched_incident(inc["id"])  # type: ignore


def toggle_incident_roadblock(
    incident_id: str,
    edge_id: Optional[str] = None,
    unblock: bool = False,
    reported_by: str = "AMBULANCE",
) -> Dict[str, Any]:
    inc = db.get_incident(incident_id)
    if not inc:
        raise ValueError(f"Incident '{incident_id}' not found.")

    city_graph = get_city_graph(inc["city_id"])
    blocked = set(inc.get("blocked_edges", []))

    active_route = inc["route_to_patient"] if inc["active_leg"] == "TO_PATIENT" else inc["route_to_hospital"]
    target_edge_id = edge_id
    if not target_edge_id:
        edges = active_route.get("path_edges", [])
        if not edges:
            raise ValueError("No active route edges left to block.")
        target_edge_id = edges[min(len(edges) - 1, max(0, len(edges) // 2))]["id"]

    target_edge = next((e for e in city_graph["edges"] if e["id"] == target_edge_id), None)
    if not target_edge:
        raise ValueError(f"Street edge '{target_edge_id}' not found in city graph.")

    twins = [
        e["id"]
        for e in city_graph["edges"]
        if e["id"] == target_edge["id"]
        or (e["u"] == target_edge["v"] and e["v"] == target_edge["u"] and e["name"] == target_edge["name"])
    ]
    for tid in twins:
        if unblock:
            blocked.discard(tid)
        else:
            blocked.add(tid)

    wgraph = prepare_weighted_graph(
        city_graph,
        traffic_scenario=inc["traffic_scenario"],
        optimize_by="time",
        blocked_edges=blocked,
        traffic_overrides=inc["traffic_overrides"],
    )

    amb = db.get_ambulance(inc["assigned_ambulance_id"]) if inc.get("assigned_ambulance_id") else None
    amb_node = amb["node_id"] if (amb and amb["node_id"] in city_graph["nodes"]) else inc["pickup_node_id"]

    new_leg1 = (
        _compute_leg_route(city_graph, wgraph, amb_node, inc["pickup_node_id"], inc["algorithm"])
        if inc["active_leg"] == "TO_PATIENT"
        else inc["route_to_patient"]
    )
    hosp_start = amb_node if inc["active_leg"] == "TO_HOSPITAL" else inc["pickup_node_id"]
    new_leg2 = _compute_leg_route(city_graph, wgraph, hosp_start, inc["hospital_node_id"], inc["algorithm"])

    if inc["active_leg"] == "TO_PATIENT" and not new_leg1["success"]:
        raise ValueError(f"Blocking {target_edge['name']} leaves no reachable route to the patient!")
    if not new_leg2["success"]:
        raise ValueError(f"Blocking {target_edge['name']} leaves no reachable route to {inc['hospital_name']}!")

    active_res = new_leg1 if inc["active_leg"] == "TO_PATIENT" else new_leg2
    db.update_incident(
        inc["id"],
        blocked_edges=sorted(blocked),
        route_to_patient=new_leg1,
        route_to_hospital=new_leg2,
        police_corridor_streets=_extract_corridor_streets(new_leg1, new_leg2),
        eta_sec=active_res["travel_time_sec"],
        distance_km=active_res["distance_km"],
    )

    verb = "re-opened" if unblock else "blocked"
    db.add_audit_event(
        inc["id"],
        reported_by,
        "ROADBLOCK_REPLAN",
        f"{target_edge['name']} {verb} by {reported_by}. Live detour active: remaining {active_res['distance_km']} km (ETA {round(active_res['travel_time_sec'])}s).",
    )
    return get_enriched_incident(inc["id"])  # type: ignore
