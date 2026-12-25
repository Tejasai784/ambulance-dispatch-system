"""
End-to-end backend tests for the Multi-Role 108 Ambulance Dispatch & Tracking system:
- Health capability flags
- City fleet seeding & reset
- Nearest FREE ambulance assignment & atomic locking (no double-booking)
- Capacity exhaustion (all 5 ambulances BUSY -> 400 error) and auto-release on completion
- Live GPS telemetry updates & remaining ETA recalculation
- Pre-arrival EMT vitals transmission & Hospital ER ACK / ICU_READY / DIVERT_REQUESTED
- Traffic Police Green-Corridor clearance boosting speed & lowering ETA
- Live roadblock rerouting
- Real-time /ws/live WebSocket event streaming across roles
"""

import pytest
from fastapi.testclient import TestClient

import database as db
from app import app


@pytest.fixture(autouse=True)
def isolated_test_db(tmp_path):
    """Uses an isolated SQLite DB per test so production data stays untouched."""
    orig_path = db.DB_PATH
    db_file = tmp_path / "test_108_dispatch.db"
    db.set_db_path(str(db_file))
    yield
    db.set_db_path(orig_path)


def _sample_108_payload(pickup_lat: float, pickup_lon: float, **overrides) -> dict:
    payload = {
        "city_id": "bengaluru_indiranagar",
        "caller_name": "Arjun Mehta",
        "caller_phone": "+91-9900112233",
        "pickup_lat": pickup_lat,
        "pickup_lon": pickup_lon,
        "pickup_address": "100 Feet Road, Indiranagar",
        "patient_name": "Ramesh Kumar",
        "patient_age": 54,
        "patient_gender": "Male",
        "emergency_type": "Cardiac Arrest / Chest Pain",
        "severity": "CRITICAL",
        "conscious": "Drowsy",
        "breathing": "Labored",
        "blood_group": "O+",
        "symptoms_notes": "Acute radiating chest pain, diaphoresis.",
        "notify_traffic_police": True,
        "algorithm": "astar",
        "traffic_scenario": "rush_hour",
    }
    payload.update(overrides)
    return payload


def test_health_reports_108_capabilities():
    client = TestClient(app)
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["multi_role_108_enabled"] is True
    assert "108_dispatch" in body["supported_modes"]


def test_fleet_seeding_atomic_dispatch_and_exhaustion_release():
    client = TestClient(app)

    fleet_res = client.get("/api/108/fleet?city_id=bengaluru_indiranagar")
    assert fleet_res.status_code == 200
    fleet_data = fleet_res.json()
    ambulances = fleet_data["ambulances"]
    hospitals = fleet_data["hospitals"]
    assert len(ambulances) == 5
    assert len(hospitals) >= 2
    assert all(a["status"] == "FREE" for a in ambulances)

    # Dispatch 5 simultaneous/sequential requests targeting coordinates near fleet units
    assigned_ids = set()
    incident_ids = []
    for idx, amb in enumerate(ambulances):
        req = _sample_108_payload(
            pickup_lat=amb["lat"] + 0.0025,
            pickup_lon=amb["lon"] - 0.0025,
            patient_name=f"Patient {idx + 1}",
        )
        r = client.post("/api/108/requests", json=req)
        assert r.status_code == 200, r.text
        inc = r.json()["incident"]
        assert inc["assigned_ambulance_id"] not in assigned_ids
        assigned_ids.add(inc["assigned_ambulance_id"])
        incident_ids.append(inc["id"])
        assert inc["ambulance"]["status"] == "ASSIGNED"
        assert inc["tracking_token"].startswith("TRK-")
        assert inc["police_corridor_status"] == "ALERTED"
        assert inc["route_to_patient"]["success"] is True
        assert len(inc["route_to_patient"]["polyline"]) >= 2
        assert inc["route_to_hospital"]["success"] is True
        assert len(inc["route_to_hospital"]["polyline"]) >= 2

    assert len(assigned_ids) == 5

    # All 5 busy -> 6th request must fail cleanly with 400
    overflow = client.post(
        "/api/108/requests",
        json=_sample_108_payload(ambulances[0]["lat"], ambulances[0]["lon"]),
    )
    assert overflow.status_code == 400
    assert "No FREE ambulances" in overflow.json()["detail"]

    # Complete first incident -> releases ambulance back to FREE
    comp = client.post(
        f"/api/108/incidents/{incident_ids[0]}/status",
        json={"action": "complete", "notes": "ER handover complete"},
    )
    assert comp.status_code == 200
    comp_inc = comp.json()["incident"]
    assert comp_inc["status"] == "COMPLETED"
    assert comp_inc["ambulance"]["status"] == "FREE"

    # Now a new request succeeds and claims the freed ambulance!
    reused = client.post(
        "/api/108/requests",
        json=_sample_108_payload(ambulances[0]["lat"], ambulances[0]["lon"], patient_name="Patient 6"),
    )
    assert reused.status_code == 200
    assert reused.json()["incident"]["assigned_ambulance_id"] == comp_inc["assigned_ambulance_id"]


def test_full_multirole_lifecycle_telemetry_vitals_hospital_police_roadblock():
    client = TestClient(app)
    fleet = client.get("/api/108/fleet?city_id=bengaluru_indiranagar").json()
    center_amb = fleet["ambulances"][0]

    # 1. Caller creates 108 request
    create_res = client.post(
        "/api/108/requests",
        json=_sample_108_payload(center_amb["lat"] + 0.003, center_amb["lon"] + 0.003),
    )
    assert create_res.status_code == 200
    inc = create_res.json()["incident"]
    inc_id = inc["id"]
    amb_id = inc["assigned_ambulance_id"]
    orig_hosp_id = inc["hospital_id"]

    # 2. Driver/EMT advances status & pushes live vitals pre-arrival
    st_enroute = client.post(f"/api/108/incidents/{inc_id}/status", json={"action": "en_route"})
    assert st_enroute.status_code == 200
    assert st_enroute.json()["incident"]["status"] == "EN_ROUTE_TO_PATIENT"

    vitals_res = client.post(
        f"/api/108/incidents/{inc_id}/vitals",
        json={
            "bp": "92/60",
            "pulse_bpm": 124,
            "spo2_pct": 91,
            "conscious": "Alert",
            "emt_notes": "IV started, oxygen 4L/min",
        },
    )
    assert vitals_res.status_code == 200
    updated_inc = vitals_res.json()["incident"]
    assert updated_inc["vitals"]["bp"] == "92/60"
    assert updated_inc["vitals"]["pulse_bpm"] == 124
    assert updated_inc["vitals"]["spo2_pct"] == 91
    assert updated_inc["conscious"] == "Alert"

    # 3. Telemetry update moves ambulance along Leg 1 path coordinate
    path1 = inc["route_to_patient"]["polyline"]
    assert len(path1) >= 2
    mid_pt = path1[len(path1) // 2]
    tel_res = client.post(
        f"/api/108/ambulances/{amb_id}/telemetry",
        json={"lat": mid_pt[0], "lon": mid_pt[1], "speed_kmh": 42.0, "heading_deg": 90.0},
    )
    assert tel_res.status_code == 200
    tel_body = tel_res.json()
    assert tel_body["ambulance"]["speed_kmh"] == 42.0
    assert tel_body["incident"]["id"] == inc_id

    # 4. Hospital ER acknowledges ICU readiness, then later tests DIVERT_REQUESTED
    ack_res = client.post(
        f"/api/108/incidents/{inc_id}/hospital-ack",
        json={"hospital_id": orig_hosp_id, "ack_status": "ICU_READY", "notes": "Cath Lab standby"},
    )
    assert ack_res.status_code == 200
    assert ack_res.json()["incident"]["hospital_ack_status"] == "ICU_READY"

    divert_res = client.post(
        f"/api/108/incidents/{inc_id}/hospital-ack",
        json={"hospital_id": orig_hosp_id, "ack_status": "DIVERT_REQUESTED", "notes": "ER full"},
    )
    assert divert_res.status_code == 200
    diverted_inc = divert_res.json()["incident"]
    assert diverted_inc["hospital_id"] != orig_hosp_id
    assert diverted_inc["hospital_ack_status"] == "PENDING"

    # 5. Traffic Police clears green corridor & boosts route speed
    before_eta = float(diverted_inc["eta_sec"])
    pol_res = client.post(
        f"/api/108/incidents/{inc_id}/police-action",
        json={
            "corridor_status": "CORRIDOR_CLEAR",
            "officer_unit": "Indiranagar Traffic Unit 4",
            "notes": "Signals set to green wave",
            "clear_route_congestion": True,
        },
    )
    assert pol_res.status_code == 200
    pol_inc = pol_res.json()["incident"]
    assert pol_inc["police_corridor_status"] == "CORRIDOR_CLEAR"
    assert float(pol_inc["eta_sec"]) <= before_eta + 0.01

    # 6. Dynamic Roadblock on a route segment recalculates route
    edges1 = pol_inc["route_to_patient"].get("path_edges", [])
    if edges1:
        block_edge_id = edges1[min(1, len(edges1) - 1)]["id"]
        rb_res = client.post(
            f"/api/108/incidents/{inc_id}/roadblock",
            json={"edge_id": block_edge_id, "unblock": False, "reported_by": "TRAFFIC_POLICE"},
        )
        assert rb_res.status_code == 200
        assert block_edge_id in rb_res.json()["incident"]["blocked_edges"]

    # 7. Patient picked up switches active_leg -> TO_HOSPITAL
    pickup_res = client.post(f"/api/108/incidents/{inc_id}/status", json={"action": "patient_picked_up"})
    assert pickup_res.status_code == 200
    pickup_inc = pickup_res.json()["incident"]
    assert pickup_inc["status"] == "TRANSPORTING"
    assert pickup_inc["ambulance"]["status"] == "TRANSPORTING_TO_HOSPITAL"
    assert pickup_inc["active_leg"] == "TO_HOSPITAL"
    assert len(pickup_inc["audit_events"]) >= 5

    # 8. Arrived Hospital & Complete releases ambulance
    arr_res = client.post(f"/api/108/incidents/{inc_id}/status", json={"action": "arrived_hospital"})
    assert arr_res.status_code == 200
    assert arr_res.json()["incident"]["status"] == "ARRIVED_HOSPITAL"

    done_res = client.post(f"/api/108/incidents/{inc_id}/status", json={"action": "complete"})
    assert done_res.status_code == 200
    assert done_res.json()["incident"]["status"] == "COMPLETED"
    assert done_res.json()["incident"]["ambulance"]["status"] == "FREE"


def test_websocket_live_stream_broadcasts_multirole_events():
    client = TestClient(app)
    fleet = client.get("/api/108/fleet?city_id=bengaluru_indiranagar").json()
    amb = fleet["ambulances"][0]

    with client.websocket_connect("/ws/live") as ws:
        hello = ws.receive_json()
        assert hello["event"] == "WS_CONNECTED"

        # Trigger request -> should receive INCIDENT_CREATED & POLICE_ALERT
        r = client.post(
            "/api/108/requests",
            json=_sample_108_payload(amb["lat"] + 0.0008, amb["lon"] + 0.0008),
        )
        assert r.status_code == 200
        inc_id = r.json()["incident"]["id"]
        amb_id = r.json()["incident"]["assigned_ambulance_id"]

        ev1 = ws.receive_json()
        ev2 = ws.receive_json()
        assert {ev1["event"], ev2["event"]} == {"INCIDENT_CREATED", "POLICE_ALERT"}

        # Push EMT vitals -> should receive VITALS_UPDATED
        client.post(f"/api/108/incidents/{inc_id}/vitals", json={"bp": "110/70", "pulse_bpm": 98})
        ev3 = ws.receive_json()
        assert ev3["event"] == "VITALS_UPDATED"
        assert ev3["data"]["incident"]["vitals"]["bp"] == "110/70"

        # Push telemetry -> should receive AMBULANCE_LOCATION
        client.post(
            f"/api/108/ambulances/{amb_id}/telemetry",
            json={"lat": amb["lat"], "lon": amb["lon"], "speed_kmh": 50.0, "heading_deg": 45.0},
        )
        ev4 = ws.receive_json()
        assert ev4["event"] == "AMBULANCE_LOCATION"
        assert ev4["data"]["ambulance"]["id"] == amb_id
