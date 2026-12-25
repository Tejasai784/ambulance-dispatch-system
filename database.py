"""
SQLite Persistence & Atomic Fleet Locking for 108 Ambulance Dispatch & Tracking.
Stores:
- ambulances: Live fleet roster, GPS coordinates, status, crew info
- incidents: 108 requests, captured locations, pre-arrival patient triage details,
             assigned ambulance, target hospital ack, routes, and traffic police alerts
- audit_events: Timestamped cross-role activity log
"""

import json
import os
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional

DATA_ROOT = os.path.join(os.path.dirname(__file__), "data")
os.makedirs(DATA_ROOT, exist_ok=True)
DB_PATH = os.path.join(DATA_ROOT, "dispatch_system.db")

_DB_LOCK = threading.RLock()


def set_db_path(path: str) -> None:
    global DB_PATH
    with _DB_LOCK:
        DB_PATH = path
        init_db()


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db() -> None:
    with _DB_LOCK:
        os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
        conn = get_connection()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS ambulances (
                    id TEXT PRIMARY KEY,
                    city_id TEXT NOT NULL,
                    vehicle_number TEXT NOT NULL,
                    vehicle_type TEXT NOT NULL,
                    driver_name TEXT NOT NULL,
                    driver_phone TEXT NOT NULL,
                    paramedic_name TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'FREE',
                    lat REAL NOT NULL,
                    lon REAL NOT NULL,
                    node_id TEXT NOT NULL,
                    heading_deg REAL NOT NULL DEFAULT 0.0,
                    speed_kmh REAL NOT NULL DEFAULT 0.0,
                    home_lat REAL NOT NULL,
                    home_lon REAL NOT NULL,
                    home_node_id TEXT NOT NULL,
                    current_incident_id TEXT,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS incidents (
                    id TEXT PRIMARY KEY,
                    tracking_token TEXT NOT NULL UNIQUE,
                    city_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    caller_name TEXT NOT NULL,
                    caller_phone TEXT NOT NULL,
                    pickup_lat REAL NOT NULL,
                    pickup_lon REAL NOT NULL,
                    pickup_address TEXT NOT NULL,
                    pickup_node_id TEXT NOT NULL,

                    patient_name TEXT NOT NULL,
                    patient_age INTEGER,
                    patient_gender TEXT NOT NULL,
                    emergency_type TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    conscious TEXT NOT NULL,
                    breathing TEXT NOT NULL,
                    blood_group TEXT NOT NULL,
                    vitals_json TEXT NOT NULL,
                    symptoms_notes TEXT NOT NULL,

                    assigned_ambulance_id TEXT,
                    hospital_id TEXT NOT NULL,
                    hospital_name TEXT NOT NULL,
                    hospital_lat REAL NOT NULL,
                    hospital_lon REAL NOT NULL,
                    hospital_node_id TEXT NOT NULL,
                    hospital_ack_status TEXT NOT NULL DEFAULT 'PENDING',
                    hospital_notes TEXT NOT NULL DEFAULT '',

                    active_leg TEXT NOT NULL DEFAULT 'TO_PATIENT',
                    algorithm TEXT NOT NULL DEFAULT 'astar',
                    traffic_scenario TEXT NOT NULL DEFAULT 'rush_hour',
                    route_to_patient_json TEXT NOT NULL,
                    route_to_hospital_json TEXT NOT NULL,
                    hospital_rankings_json TEXT NOT NULL DEFAULT '[]',
                    blocked_edges_json TEXT NOT NULL DEFAULT '[]',
                    traffic_overrides_json TEXT NOT NULL DEFAULT '{}',

                    eta_sec REAL NOT NULL DEFAULT 0.0,
                    distance_km REAL NOT NULL DEFAULT 0.0,
                    straight_line_km REAL NOT NULL DEFAULT 0.0,

                    police_alert_sent INTEGER NOT NULL DEFAULT 0,
                    police_corridor_status TEXT NOT NULL DEFAULT 'NONE',
                    police_unit TEXT NOT NULL DEFAULT '',
                    police_notes TEXT NOT NULL DEFAULT '',
                    police_corridor_streets_json TEXT NOT NULL DEFAULT '[]',

                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    incident_id TEXT NOT NULL,
                    actor_role TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                """
            )
            conn.commit()
        finally:
            conn.close()


def _row_to_ambulance(row: sqlite3.Row) -> Dict[str, Any]:
    return dict(row)


def _row_to_incident(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    d["vitals"] = json.loads(d.pop("vitals_json") or "{}")
    d["route_to_patient"] = json.loads(d.pop("route_to_patient_json") or "{}")
    d["route_to_hospital"] = json.loads(d.pop("route_to_hospital_json") or "{}")
    d["hospital_rankings"] = json.loads(d.pop("hospital_rankings_json") or "[]")
    d["blocked_edges"] = json.loads(d.pop("blocked_edges_json") or "[]")
    d["traffic_overrides"] = json.loads(d.pop("traffic_overrides_json") or "{}")
    d["police_corridor_streets"] = json.loads(d.pop("police_corridor_streets_json") or "[]")
    d["police_alert_sent"] = bool(d["police_alert_sent"])
    return d


def ensure_city_fleet(city_graph: Dict[str, Any], force_reset: bool = False) -> List[Dict[str, Any]]:
    """
    Ensures 5 realistic ambulances are stationed across the city's road intersections.
    If force_reset is True, resets fleet ambulances for this city back to FREE at home bases
    and cancels any open incidents for that city.
    """
    city_id = city_graph["id"]
    nodes = city_graph["nodes"]
    b = city_graph["bounds"]
    min_lat, max_lat = b["min_lat"], b["max_lat"]
    min_lon, max_lon = b["min_lon"], b["max_lon"]

    def nearest_node(lat: float, lon: float) -> str:
        from road_data import haversine_m

        best_nid = next(iter(nodes.keys()))
        best_d = float("inf")
        for nid, c in nodes.items():
            d = haversine_m(lat, lon, c["lat"], c["lon"])
            if d < best_d:
                best_d = d
                best_nid = nid
        return best_nid

    fleet_specs = [
        ("101", "ALS-ICU", "Rakesh Sharma", "+91-98450-10801", "Dr. Kavya Nair", 0.50, 0.50),
        ("102", "Cardiac Care", "Suresh Babu", "+91-98450-10802", "Paramedic Arjun R", 0.22, 0.25),
        ("103", "ALS-Trauma", "Imran Khan", "+91-98450-10803", "Paramedic Meera K", 0.78, 0.26),
        ("104", "BLS-Rapid", "Vikram Patel", "+91-98450-10804", "EMT Deepak S", 0.24, 0.78),
        ("105", "ALS-ICU", "Anand Rao", "+91-98450-10805", "Dr. Priya Verma", 0.78, 0.76),
    ]

    with _DB_LOCK:
        conn = get_connection()
        try:
            existing = conn.execute(
                "SELECT * FROM ambulances WHERE city_id = ? ORDER BY id",
                (city_id,),
            ).fetchall()
            if existing and not force_reset:
                return [_row_to_ambulance(r) for r in existing]

            if force_reset:
                conn.execute("DELETE FROM ambulances WHERE city_id = ?", (city_id,))
                conn.execute(
                    "UPDATE incidents SET status = 'CANCELLED', updated_at = ? WHERE city_id = ? AND status NOT IN ('COMPLETED', 'CANCELLED')",
                    (time.time(), city_id),
                )

            now = time.time()
            for code, vtype, dname, dphone, pname, fy, fx in fleet_specs:
                target_lat = min_lat + fy * (max_lat - min_lat)
                target_lon = min_lon + fx * (max_lon - min_lon)
                nid = nearest_node(target_lat, target_lon)
                coord = nodes[nid]
                amb_id = f"{city_id[:6].upper()}-AMB-{code}"
                veh_num = f"EMS-108-{code}"
                conn.execute(
                    """
                    INSERT OR REPLACE INTO ambulances (
                        id, city_id, vehicle_number, vehicle_type, driver_name, driver_phone,
                        paramedic_name, status, lat, lon, node_id, heading_deg, speed_kmh,
                        home_lat, home_lon, home_node_id, current_incident_id, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'FREE', ?, ?, ?, 0.0, 0.0, ?, ?, ?, NULL, ?)
                    """,
                    (
                        amb_id,
                        city_id,
                        veh_num,
                        vtype,
                        dname,
                        dphone,
                        pname,
                        coord["lat"],
                        coord["lon"],
                        nid,
                        coord["lat"],
                        coord["lon"],
                        nid,
                        now,
                    ),
                )
            conn.commit()
            rows = conn.execute(
                "SELECT * FROM ambulances WHERE city_id = ? ORDER BY id",
                (city_id,),
            ).fetchall()
            return [_row_to_ambulance(r) for r in rows]
        finally:
            conn.close()


def list_ambulances(city_id: Optional[str] = None, status_filter: Optional[str] = None) -> List[Dict[str, Any]]:
    with _DB_LOCK:
        conn = get_connection()
        try:
            sql = "SELECT * FROM ambulances WHERE 1=1"
            params: List[Any] = []
            if city_id:
                sql += " AND city_id = ?"
                params.append(city_id)
            if status_filter:
                sql += " AND status = ?"
                params.append(status_filter)
            sql += " ORDER BY id"
            rows = conn.execute(sql, params).fetchall()
            return [_row_to_ambulance(r) for r in rows]
        finally:
            conn.close()


def get_ambulance(ambulance_id: str) -> Optional[Dict[str, Any]]:
    with _DB_LOCK:
        conn = get_connection()
        try:
            row = conn.execute("SELECT * FROM ambulances WHERE id = ?", (ambulance_id,)).fetchone()
            return _row_to_ambulance(row) if row else None
        finally:
            conn.close()


def update_ambulance(ambulance_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
    if not fields:
        return get_ambulance(ambulance_id)
    fields["updated_at"] = time.time()
    with _DB_LOCK:
        conn = get_connection()
        try:
            cols = ", ".join(f"{k} = ?" for k in fields.keys())
            vals = list(fields.values()) + [ambulance_id]
            conn.execute(f"UPDATE ambulances SET {cols} WHERE id = ?", vals)
            conn.commit()
            row = conn.execute("SELECT * FROM ambulances WHERE id = ?", (ambulance_id,)).fetchone()
            return _row_to_ambulance(row) if row else None
        finally:
            conn.close()


def atomic_claim_ambulance(ambulance_id: str, incident_id: str, new_status: str = "ASSIGNED") -> bool:
    """Atomically claims a FREE ambulance inside an IMMEDIATE SQLite transaction."""
    now = time.time()
    with _DB_LOCK:
        conn = get_connection()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            cur = conn.execute(
                """
                UPDATE ambulances
                SET status = ?, current_incident_id = ?, updated_at = ?
                WHERE id = ? AND status = 'FREE'
                """,
                (new_status, incident_id, now, ambulance_id),
            )
            conn.commit()
            return cur.rowcount == 1
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def insert_incident(record: Dict[str, Any]) -> Dict[str, Any]:
    now = time.time()
    with _DB_LOCK:
        conn = get_connection()
        try:
            conn.execute(
                """
                INSERT INTO incidents (
                    id, tracking_token, city_id, status,
                    caller_name, caller_phone, pickup_lat, pickup_lon, pickup_address, pickup_node_id,
                    patient_name, patient_age, patient_gender, emergency_type, severity,
                    conscious, breathing, blood_group, vitals_json, symptoms_notes,
                    assigned_ambulance_id, hospital_id, hospital_name, hospital_lat, hospital_lon, hospital_node_id,
                    hospital_ack_status, hospital_notes,
                    active_leg, algorithm, traffic_scenario,
                    route_to_patient_json, route_to_hospital_json, hospital_rankings_json,
                    blocked_edges_json, traffic_overrides_json,
                    eta_sec, distance_km, straight_line_km,
                    police_alert_sent, police_corridor_status, police_unit, police_notes, police_corridor_streets_json,
                    created_at, updated_at
                ) VALUES (
                    ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?,
                    ?, ?,
                    ?, ?, ?,
                    ?, ?, ?,
                    ?, ?,
                    ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?
                )
                """,
                (
                    record["id"],
                    record["tracking_token"],
                    record["city_id"],
                    record["status"],
                    record["caller_name"],
                    record["caller_phone"],
                    record["pickup_lat"],
                    record["pickup_lon"],
                    record["pickup_address"],
                    record["pickup_node_id"],
                    record["patient_name"],
                    record.get("patient_age"),
                    record["patient_gender"],
                    record["emergency_type"],
                    record["severity"],
                    record["conscious"],
                    record["breathing"],
                    record["blood_group"],
                    json.dumps(record.get("vitals", {})),
                    record.get("symptoms_notes", ""),
                    record.get("assigned_ambulance_id"),
                    record["hospital_id"],
                    record["hospital_name"],
                    record["hospital_lat"],
                    record["hospital_lon"],
                    record["hospital_node_id"],
                    record.get("hospital_ack_status", "PENDING"),
                    record.get("hospital_notes", ""),
                    record.get("active_leg", "TO_PATIENT"),
                    record.get("algorithm", "astar"),
                    record.get("traffic_scenario", "rush_hour"),
                    json.dumps(record.get("route_to_patient", {})),
                    json.dumps(record.get("route_to_hospital", {})),
                    json.dumps(record.get("hospital_rankings", [])),
                    json.dumps(record.get("blocked_edges", [])),
                    json.dumps(record.get("traffic_overrides", {})),
                    record.get("eta_sec", 0.0),
                    record.get("distance_km", 0.0),
                    record.get("straight_line_km", 0.0),
                    1 if record.get("police_alert_sent") else 0,
                    record.get("police_corridor_status", "NONE"),
                    record.get("police_unit", ""),
                    record.get("police_notes", ""),
                    json.dumps(record.get("police_corridor_streets", [])),
                    now,
                    now,
                ),
            )
            conn.commit()
            return get_incident(record["id"])  # type: ignore
        finally:
            conn.close()


def get_incident(incident_id: str) -> Optional[Dict[str, Any]]:
    with _DB_LOCK:
        conn = get_connection()
        try:
            row = conn.execute(
                "SELECT * FROM incidents WHERE id = ? OR tracking_token = ?",
                (incident_id, incident_id),
            ).fetchone()
            return _row_to_incident(row) if row else None
        finally:
            conn.close()


def list_incidents(
    city_id: Optional[str] = None,
    hospital_id: Optional[str] = None,
    active_only: bool = False,
) -> List[Dict[str, Any]]:
    with _DB_LOCK:
        conn = get_connection()
        try:
            sql = "SELECT * FROM incidents WHERE 1=1"
            params: List[Any] = []
            if city_id:
                sql += " AND city_id = ?"
                params.append(city_id)
            if hospital_id:
                sql += " AND hospital_id = ?"
                params.append(hospital_id)
            if active_only:
                sql += " AND status NOT IN ('COMPLETED', 'CANCELLED')"
            sql += " ORDER BY created_at DESC"
            rows = conn.execute(sql, params).fetchall()
            return [_row_to_incident(r) for r in rows]
        finally:
            conn.close()


def update_incident(incident_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
    json_map = {
        "vitals": "vitals_json",
        "route_to_patient": "route_to_patient_json",
        "route_to_hospital": "route_to_hospital_json",
        "hospital_rankings": "hospital_rankings_json",
        "blocked_edges": "blocked_edges_json",
        "traffic_overrides": "traffic_overrides_json",
        "police_corridor_streets": "police_corridor_streets_json",
    }
    db_fields: Dict[str, Any] = {"updated_at": time.time()}
    for k, v in fields.items():
        if k in json_map:
            db_fields[json_map[k]] = json.dumps(v)
        elif k == "police_alert_sent":
            db_fields[k] = 1 if v else 0
        else:
            db_fields[k] = v

    with _DB_LOCK:
        conn = get_connection()
        try:
            cols = ", ".join(f"{k} = ?" for k in db_fields.keys())
            vals = list(db_fields.values()) + [incident_id]
            conn.execute(f"UPDATE incidents SET {cols} WHERE id = ?", vals)
            conn.commit()
            return get_incident(incident_id)
        finally:
            conn.close()


def add_audit_event(incident_id: str, actor_role: str, event_type: str, message: str) -> Dict[str, Any]:
    now = time.time()
    with _DB_LOCK:
        conn = get_connection()
        try:
            cur = conn.execute(
                """
                INSERT INTO audit_events (incident_id, actor_role, event_type, message, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (incident_id, actor_role, event_type, message, now),
            )
            conn.commit()
            return {
                "id": cur.lastrowid,
                "incident_id": incident_id,
                "actor_role": actor_role,
                "event_type": event_type,
                "message": message,
                "created_at": now,
            }
        finally:
            conn.close()


def list_audit_events(incident_id: str, limit: int = 60) -> List[Dict[str, Any]]:
    with _DB_LOCK:
        conn = get_connection()
        try:
            rows = conn.execute(
                "SELECT * FROM audit_events WHERE incident_id = ? ORDER BY id DESC LIMIT ?",
                (incident_id, limit),
            ).fetchall()
            return [dict(r) for r in reversed(rows)]
        finally:
            conn.close()
