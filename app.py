"""
FastAPI Application for Dynamic Emergency Ambulance & Medical Warehouse Robot Path Planner.
Provides REST API endpoints for:
- POST /api/solve: Execute single algorithm search with waypoint support
- POST /api/compare: Run and benchmark all 4 algorithms concurrently on identical grid
- POST /api/replan: Dynamic in-flight obstacle replanning from current agent position
- GET  /api/health: Service health and readiness
- GET  /api/presets: Available scenario presets
- GET  /api/presets/{id}: Scenario preset data by ID

Serves interactive responsive HTML/CSS/JS frontend on the root URL.
"""

import os
import time
from typing import Optional, Dict, Any, List
from fastapi import FastAPI, HTTPException, status, Query, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware

import database as db
import dispatch_service as svc
from models import (
    SolveRequest,
    SolveResponse,
    ReplanRequest,
    CompareRequest,
    CompareResponse,
    Point,
    VALID_ALGORITHMS,
    RoadDispatchRequest,
    RoadReplanRequest,
    RoadCompareRequest,
    RoadLoadLocationRequest,
    RoadGeocodeRequest,
    RoadCoordsRequest,
    Emergency108Request,
    AmbulanceTelemetryRequest,
    EmtVitalsRequest,
    IncidentStatusRequest,
    HospitalAckRequest,
    TrafficPoliceActionRequest,
    IncidentRoadblockRequest,
)
from search_engine import solve_path, compare_algorithms
from presets import (
    get_urban_rush_hour_preset,
    get_medical_warehouse_preset,
    get_maze_preset,
    generate_random_grid
)
from road_data import (
    list_cities,
    get_city_graph,
    fetch_live_city_area,
    fetch_live_city_by_coords,
    geocode_place,
    list_street_anchors,
)
from road_engine import solve_road_dispatch, replan_road_dispatch, compare_road_algorithms

SERVER_START_TIME = time.time()

app = FastAPI(
    title="Dynamic Emergency Ambulance & Medical Warehouse Robot Path Planner",
    description="Interactive AI Pathfinding Simulation for Academic Mini-Capstone project",
    version="1.0.0"
)

# Enable CORS for local testing flexibility
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health", tags=["System"])
def get_health() -> Dict[str, Any]:
    """Returns service health status, uptime, and engine capabilities."""
    uptime_sec = round(time.time() - SERVER_START_TIME, 2)
    return {
        "status": "healthy",
        "service": "Dynamic Path Planner API",
        "uptime_seconds": uptime_sec,
        "grid_size": "25x25",
        "road_map_enabled": True,
        "supported_algorithms": [
            "astar",
            "bidirectional_astar",
            "weighted_astar",
            "dijkstra",
            "bidirectional_dijkstra",
            "greedy",
            "beam",
            "bfs",
            "dfs",
        ],
        "supported_modes": ["108_dispatch", "road_map", "ambulance", "warehouse"],
        "multi_role_108_enabled": True,
        "supported_movement": ["4-dir", "8-dir"]
    }


@app.get("/api/presets", tags=["Presets"])
def list_presets() -> List[Dict[str, str]]:
    """Returns list of available pre-configured scenario presets."""
    return [
        {
            "id": "urban_rush_hour",
            "name": "Urban Rush-Hour",
            "mode": "ambulance",
            "description": "Dense city with high-rise blocks, traffic bottlenecks, and arterial signals."
        },
        {
            "id": "medical_warehouse",
            "name": "Medical Warehouse",
            "mode": "warehouse",
            "description": "Logistics hub with high-density shelving racks and busy worker corridors."
        },
        {
            "id": "maze",
            "name": "Maze Labyrinth",
            "mode": "ambulance",
            "description": "Challenging maze designed to highlight algorithmic heuristic differences."
        },
        {
            "id": "random_weighted",
            "name": "Random Weighted Grid",
            "mode": "ambulance",
            "description": "Reproducible procedural grid parameterized by an integer seed."
        }
    ]


@app.get("/api/presets/{preset_id}", tags=["Presets"])
def get_preset(
    preset_id: str,
    seed: int = Query(42, description="Seed for random grid generation"),
    mode: str = Query("ambulance", description="Simulation mode for random grid")
) -> Dict[str, Any]:
    """Returns full grid layout and endpoints for a specific scenario preset."""
    p_id = preset_id.lower()
    if p_id == "urban_rush_hour":
        return get_urban_rush_hour_preset()
    elif p_id == "medical_warehouse":
        return get_medical_warehouse_preset()
    elif p_id == "maze":
        return get_maze_preset()
    elif p_id == "random_weighted" or p_id == "random":
        return generate_random_grid(seed=seed, mode=mode)
    else:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Preset '{preset_id}' not found. Available presets: urban_rush_hour, medical_warehouse, maze, random_weighted"
        )


@app.post("/api/solve", response_model=SolveResponse, tags=["Search"])
def solve_route(req: SolveRequest) -> SolveResponse:
    """
    Executes pathfinding search for specified algorithm, terrain costs, and endpoints.
    Handles start -> waypoint -> goal sequencing seamlessly.
    """
    start_tuple = req.start.to_tuple()
    goal_tuple = req.goal.to_tuple()
    waypoint_tuple = req.waypoint.to_tuple() if req.waypoint else None

    # Verify start is not blocked
    if req.grid[start_tuple[0]][start_tuple[1]] == -1:
        return SolveResponse(
            success=False,
            message=f"Start position ({start_tuple[0]}, {start_tuple[1]}) is on an impassable obstacle.",
            algorithm=req.algorithm,
            movement=req.movement,
            mode=req.mode,
            path=[],
            explored_nodes=[]
        )

    # Verify goal is not blocked
    if req.grid[goal_tuple[0]][goal_tuple[1]] == -1:
        return SolveResponse(
            success=False,
            message=f"Goal position ({goal_tuple[0]}, {goal_tuple[1]}) is on an impassable obstacle.",
            algorithm=req.algorithm,
            movement=req.movement,
            mode=req.mode,
            path=[],
            explored_nodes=[]
        )

    # Verify waypoint is not blocked
    if waypoint_tuple and req.grid[waypoint_tuple[0]][waypoint_tuple[1]] == -1:
        return SolveResponse(
            success=False,
            message=f"Waypoint position ({waypoint_tuple[0]}, {waypoint_tuple[1]}) is on an impassable obstacle.",
            algorithm=req.algorithm,
            movement=req.movement,
            mode=req.mode,
            path=[],
            explored_nodes=[]
        )

    raw_res = solve_path(
        grid=req.grid,
        start=start_tuple,
        goal=goal_tuple,
        waypoint=waypoint_tuple,
        algorithm=req.algorithm,
        movement=req.movement,
        mode=req.mode
    )

    path_points = [Point(r=p[0], c=p[1]) for p in raw_res["path"]]
    explored_points = [Point(r=p[0], c=p[1]) for p in raw_res["explored_nodes"]]

    signals_count = 0
    if req.signals:
        sig_set = {(s.r, s.c) for s in req.signals}
        signals_count = sum(1 for p in raw_res["path"] if (p[0], p[1]) in sig_set)
    estimated_delay_saved = round(signals_count * 15.0, 1) if req.mode == "ambulance" else 0.0

    return SolveResponse(
        success=raw_res["success"],
        message=raw_res["message"],
        algorithm=raw_res["algorithm"],
        movement=raw_res["movement"],
        mode=raw_res["mode"],
        path=path_points,
        explored_nodes=explored_points,
        total_cost=raw_res["total_cost"],
        steps=raw_res["steps"],
        nodes_expanded=raw_res["nodes_expanded"],
        execution_time_ms=raw_res["execution_time_ms"],
        optimality_guarantee=raw_res["optimality_guarantee"],
        segments=raw_res.get("segments"),
        signals_encountered=signals_count,
        estimated_signal_delay_saved_sec=estimated_delay_saved
    )


@app.post("/api/replan", response_model=SolveResponse, tags=["Search"])
def replan_route(req: ReplanRequest) -> SolveResponse:
    """
    Performs dynamic in-flight replanning when a new obstacle appears while the agent is in transit.
    Replans from req.current_position to the remaining destination(s).
    """
    grid = [row[:] for row in req.grid]  # Deep copy grid

    # Handle newly added obstacle
    if req.obstacle_added is not None:
        obs_r, obs_c = req.obstacle_added.r, req.obstacle_added.c
        curr_r, curr_c = req.current_position.r, req.current_position.c

        # Disallow spawning obstacle on top of the moving agent
        if obs_r == curr_r and obs_c == curr_c:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot place a dynamic obstacle on top of the moving agent."
            )

        # Disallow spawning obstacle on top of goal
        if obs_r == req.goal.r and obs_c == req.goal.c:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot place a dynamic obstacle directly on the goal destination."
            )

        # Disallow spawning obstacle on top of active waypoint
        if not req.waypoint_reached and req.waypoint is not None:
            if obs_r == req.waypoint.r and obs_c == req.waypoint.c:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot place a dynamic obstacle directly on the intermediate waypoint."
                )

        grid[obs_r][obs_c] = -1.0  # Apply impassable obstacle

    # Determine remaining route sequence
    curr_tuple = req.current_position.to_tuple()
    goal_tuple = req.goal.to_tuple()

    remaining_waypoint = None
    if not req.waypoint_reached and req.waypoint is not None:
        remaining_waypoint = req.waypoint.to_tuple()

    raw_res = solve_path(
        grid=grid,
        start=curr_tuple,
        goal=goal_tuple,
        waypoint=remaining_waypoint,
        algorithm=req.algorithm,
        movement=req.movement,
        mode=req.mode
    )

    path_points = [Point(r=p[0], c=p[1]) for p in raw_res["path"]]
    explored_points = [Point(r=p[0], c=p[1]) for p in raw_res["explored_nodes"]]

    signals_count = 0
    if req.signals:
        sig_set = {(s.r, s.c) for s in req.signals}
        signals_count = sum(1 for p in raw_res["path"] if (p[0], p[1]) in sig_set)
    estimated_delay_saved = round(signals_count * 15.0, 1) if req.mode == "ambulance" else 0.0

    msg = raw_res["message"]
    if not raw_res["success"]:
        msg = f"⚠️ Dynamic obstacle blocked path! No alternate route available to destination."

    return SolveResponse(
        success=raw_res["success"],
        message=msg,
        algorithm=raw_res["algorithm"],
        movement=raw_res["movement"],
        mode=raw_res["mode"],
        path=path_points,
        explored_nodes=explored_points,
        total_cost=raw_res["total_cost"],
        steps=raw_res["steps"],
        nodes_expanded=raw_res["nodes_expanded"],
        execution_time_ms=raw_res["execution_time_ms"],
        optimality_guarantee=raw_res["optimality_guarantee"],
        segments=raw_res.get("segments"),
        signals_encountered=signals_count,
        estimated_signal_delay_saved_sec=estimated_delay_saved
    )


@app.post("/api/compare", response_model=CompareResponse, tags=["Search"])
def compare_all(req: CompareRequest) -> CompareResponse:
    """
    Executes all 4 search algorithms on the exact same grid, endpoints, and parameters.
    Returns comparative metrics and educational takeaways.
    """
    start_tuple = req.start.to_tuple()
    goal_tuple = req.goal.to_tuple()
    waypoint_tuple = req.waypoint.to_tuple() if req.waypoint else None

    # Check validity of endpoints
    if req.grid[start_tuple[0]][start_tuple[1]] == -1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Start position {start_tuple} is on an obstacle."
        )
    if req.grid[goal_tuple[0]][goal_tuple[1]] == -1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Goal position {goal_tuple} is on an obstacle."
        )
    if waypoint_tuple and req.grid[waypoint_tuple[0]][waypoint_tuple[1]] == -1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Waypoint position {waypoint_tuple} is on an obstacle."
        )

    res = compare_algorithms(
        grid=req.grid,
        start=start_tuple,
        goal=goal_tuple,
        waypoint=waypoint_tuple,
        movement=req.movement,
        mode=req.mode
    )

    return CompareResponse(
        success=res["success"],
        message=res["message"],
        movement=res["movement"],
        mode=res["mode"],
        results=res["results"],
        best_cost_algorithm=res["best_cost_algorithm"],
        fewest_expanded_algorithm=res["fewest_expanded_algorithm"],
        fastest_algorithm=res["fastest_algorithm"],
        shortest_steps_algorithm=res["shortest_steps_algorithm"],
        comparison_summary=res["comparison_summary"]
    )


# ==============================================================================
# Option B: Real-World Road Network (OpenStreetMap) Endpoints
# ==============================================================================


@app.get("/api/road/cities", tags=["Road Map"])
def get_road_cities() -> List[Dict[str, Any]]:
    """Lists all available real-world OpenStreetMap city road graphs."""
    return list_cities()


@app.get("/api/road/cities/{city_id}", tags=["Road Map"])
def get_road_city_detail(city_id: str) -> Dict[str, Any]:
    """Returns full street network geometry, hospitals, dispatch hubs, and street anchors for a city."""
    try:
        graph = get_city_graph(city_id)
        enriched = dict(graph)
        enriched["street_anchors"] = list_street_anchors(graph)
        return enriched
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@app.post("/api/road/load-location", tags=["Road Map"])
def load_live_osm_location(req: RoadLoadLocationRequest) -> Dict[str, Any]:
    """Fetches a live ~1.3km x 1.3km OpenStreetMap road network for any city/area."""
    try:
        graph = fetch_live_city_area(req.query)
        enriched = dict(graph)
        enriched["street_anchors"] = list_street_anchors(graph)
        return enriched
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to fetch live OpenStreetMap data: {exc}"
        )


@app.post("/api/road/geocode-location", tags=["Road Map"])
def geocode_current_location(req: RoadGeocodeRequest) -> Dict[str, Any]:
    """
    Resolves a typed Current Location (street or landmark). Matches local city street anchors
    first for zero-latency snapping; otherwise uses Nominatim and loads live OSM roads if outside bounds.
    """
    q_lower = req.query.strip().lower()
    if req.city_id:
        try:
            active_graph = get_city_graph(req.city_id)
            for anchor in list_street_anchors(active_graph, limit=150):
                if q_lower in anchor["name"].lower():
                    return {
                        "in_active_city": True,
                        "city_id": req.city_id,
                        "lat": anchor["lat"],
                        "lon": anchor["lon"],
                        "name": anchor["name"],
                    }
        except FileNotFoundError:
            active_graph = None
    else:
        active_graph = None

    try:
        geo = geocode_place(req.query)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Geocoding error: {exc}")

    lat, lon = geo["lat"], geo["lon"]
    if active_graph:
        b = active_graph["bounds"]
        if (b["min_lat"] - 0.002 <= lat <= b["max_lat"] + 0.002) and (b["min_lon"] - 0.002 <= lon <= b["max_lon"] + 0.002):
            return {
                "in_active_city": True,
                "city_id": req.city_id,
                "lat": lat,
                "lon": lon,
                "name": geo["short_name"],
            }

    try:
        new_graph = fetch_live_city_by_coords(lat, lon, label=geo["short_name"], country=geo["country"])
        enriched = dict(new_graph)
        enriched["street_anchors"] = list_street_anchors(new_graph)
        return {
            "in_active_city": False,
            "city_id": new_graph["id"],
            "lat": lat,
            "lon": lon,
            "name": geo["short_name"],
            "graph": enriched,
        }
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Failed loading OSM area: {exc}")


@app.post("/api/road/load-coords", tags=["Road Map"])
def load_live_osm_by_coords(req: RoadCoordsRequest) -> Dict[str, Any]:
    """Snaps GPS coordinates inside active city bounds or loads live OSM roads around GPS."""
    if req.city_id:
        try:
            active_graph = get_city_graph(req.city_id)
            b = active_graph["bounds"]
            if (b["min_lat"] - 0.002 <= req.lat <= b["max_lat"] + 0.002) and (b["min_lon"] - 0.002 <= req.lon <= b["max_lon"] + 0.002):
                return {"in_active_city": True, "city_id": req.city_id, "lat": req.lat, "lon": req.lon}
        except FileNotFoundError:
            pass

    try:
        new_graph = fetch_live_city_by_coords(req.lat, req.lon, label=req.label)
        enriched = dict(new_graph)
        enriched["street_anchors"] = list_street_anchors(new_graph)
        return {
            "in_active_city": False,
            "city_id": new_graph["id"],
            "lat": req.lat,
            "lon": req.lon,
            "graph": enriched,
        }
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Failed loading GPS OSM area: {exc}")


@app.post("/api/road/dispatch", tags=["Road Map"])
def road_dispatch(req: RoadDispatchRequest) -> Dict[str, Any]:
    """
    Minimal-input traffic-aware emergency routing on real city streets.
    Auto-selects nearest dispatch station and fastest-ETA hospital when omitted.
    """
    try:
        city_graph = get_city_graph(req.city_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))

    return solve_road_dispatch(
        city_graph=city_graph,
        accident_lat=req.accident.lat,
        accident_lon=req.accident.lon,
        origin_lat=req.origin.lat if req.origin else None,
        origin_lon=req.origin.lon if req.origin else None,
        hospital_id=req.hospital_id,
        include_accident_waypoint=req.include_accident_waypoint,
        algorithm=req.algorithm,
        traffic_scenario=req.traffic_scenario,
        optimize_by=req.optimize_by,
        blocked_edges=req.blocked_edges,
        traffic_overrides=req.traffic_overrides,
    )


@app.post("/api/road/replan", tags=["Road Map"])
def road_replan(req: RoadReplanRequest) -> Dict[str, Any]:
    """Dynamic in-flight roadblock replanning from the ambulance's live position."""
    try:
        city_graph = get_city_graph(req.city_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))

    return replan_road_dispatch(
        city_graph=city_graph,
        current_lat=req.current_coord.lat,
        current_lon=req.current_coord.lon,
        hospital_id=req.hospital_id,
        accident_lat=req.accident.lat if req.accident else None,
        accident_lon=req.accident.lon if req.accident else None,
        waypoint_reached=req.waypoint_reached,
        algorithm=req.algorithm,
        traffic_scenario=req.traffic_scenario,
        optimize_by=req.optimize_by,
        blocked_edges=req.blocked_edges,
        new_blocked_edge=req.new_blocked_edge,
        traffic_overrides=req.traffic_overrides,
    )


@app.post("/api/road/compare", tags=["Road Map"])
def road_compare(req: RoadCompareRequest) -> Dict[str, Any]:
    """Benchmarks all 9 AI search algorithms on the identical real-world street network."""
    try:
        city_graph = get_city_graph(req.city_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))

    return compare_road_algorithms(
        city_graph=city_graph,
        accident_lat=req.accident.lat,
        accident_lon=req.accident.lon,
        origin_lat=req.origin.lat if req.origin else None,
        origin_lon=req.origin.lon if req.origin else None,
        hospital_id=req.hospital_id,
        include_accident_waypoint=req.include_accident_waypoint,
        traffic_scenario=req.traffic_scenario,
        optimize_by=req.optimize_by,
        blocked_edges=req.blocked_edges,
        traffic_overrides=req.traffic_overrides,
    )


# ==============================================================================
# Multi-Role 108 Ambulance Dispatch & Live WebSocket Hub
# ==============================================================================

db.init_db()


class LiveDispatchWebSocketManager:
    """Manages active WebSocket subscribers for real-time 108 multi-role sync."""

    def __init__(self) -> None:
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, event_type: str, data: Dict[str, Any]) -> None:
        payload = {
            "event": event_type,
            "timestamp": round(time.time(), 3),
            "data": data,
        }
        stale: List[WebSocket] = []
        for ws in list(self.active_connections):
            try:
                await ws.send_json(payload)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self.disconnect(ws)


ws_manager = LiveDispatchWebSocketManager()


@app.websocket("/ws/live")
async def live_dispatch_websocket(websocket: WebSocket) -> None:
    """Streams real-time 108 dispatch, GPS telemetry, hospital & police updates."""
    await ws_manager.connect(websocket)
    try:
        await websocket.send_json({
            "event": "WS_CONNECTED",
            "timestamp": round(time.time(), 3),
            "data": {"message": "Connected to 108 Live Dispatch Stream"},
        })
        while True:
            msg = await websocket.receive_text()
            if msg.strip().lower() == "ping":
                await websocket.send_json({
                    "event": "PONG",
                    "timestamp": round(time.time(), 3),
                    "data": {},
                })
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception:
        ws_manager.disconnect(websocket)


@app.get("/api/108/fleet", tags=["108 Dispatch"])
def get_108_fleet(city_id: Optional[str] = Query(None, description="City road graph ID")) -> Dict[str, Any]:
    """Returns fleet ambulances (auto-seeding for the city if needed) and nearby hospitals."""
    target_city = city_id or "bengaluru_indiranagar"
    try:
        city_graph = get_city_graph(target_city)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    db.ensure_city_fleet(city_graph)
    ambulances = db.list_ambulances(city_id=target_city if city_id else None)
    return {
        "city_id": target_city,
        "ambulances": ambulances,
        "hospitals": city_graph.get("hospitals", []),
    }


@app.post("/api/108/fleet/reset", tags=["108 Dispatch"])
async def reset_108_fleet(city_id: str = Query("bengaluru_indiranagar", description="City road graph ID")) -> Dict[str, Any]:
    """Resets city ambulances to FREE at base stations for clean live demos."""
    try:
        city_graph = get_city_graph(city_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    fleet = db.ensure_city_fleet(city_graph, force_reset=True)
    await ws_manager.broadcast("FLEET_RESET", {"city_id": city_id, "ambulances": fleet})
    return {
        "success": True,
        "city_id": city_id,
        "ambulances": fleet,
    }


@app.post("/api/108/requests", tags=["108 Dispatch"])
async def create_108_request(req: Emergency108Request) -> Dict[str, Any]:
    """Captures caller GPS/location & triage details, assigns nearest FREE ambulance atomically."""
    try:
        incident = svc.create_emergency_request(req.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    await ws_manager.broadcast("INCIDENT_CREATED", {"incident": incident})
    if req.notify_traffic_police:
        await ws_manager.broadcast("POLICE_ALERT", {"incident": incident})

    return {"success": True, "incident": incident}


@app.get("/api/108/incidents", tags=["108 Dispatch"])
def list_108_incidents(
    city_id: Optional[str] = None,
    hospital_id: Optional[str] = None,
    active_only: bool = False,
) -> Dict[str, Any]:
    """Lists 108 dispatch incidents enriched with assigned ambulance & audit log."""
    incidents = svc.list_enriched_incidents(
        city_id=city_id,
        hospital_id=hospital_id,
        active_only=active_only,
    )
    return {"incidents": incidents, "count": len(incidents)}


@app.get("/api/108/incidents/{incident_id}", tags=["108 Dispatch"])
def get_108_incident(incident_id: str) -> Dict[str, Any]:
    """Fetches full live state of a specific 108 incident for Family/Hospital/Police/Driver views."""
    incident = svc.get_enriched_incident(incident_id)
    if not incident:
        raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")
    return {"incident": incident}


@app.post("/api/108/ambulances/{ambulance_id}/telemetry", tags=["108 Dispatch"])
async def push_ambulance_telemetry(ambulance_id: str, req: AmbulanceTelemetryRequest) -> Dict[str, Any]:
    """Receives live ambulance GPS telemetry and broadcasts updated ETA to all trackers."""
    try:
        result = svc.update_ambulance_telemetry(
            ambulance_id=ambulance_id,
            lat=req.lat,
            lon=req.lon,
            speed_kmh=req.speed_kmh,
            heading_deg=req.heading_deg,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    await ws_manager.broadcast("AMBULANCE_LOCATION", result)
    return {"success": True, **result}


@app.post("/api/108/incidents/{incident_id}/vitals", tags=["108 Dispatch"])
async def update_108_vitals(incident_id: str, req: EmtVitalsRequest) -> Dict[str, Any]:
    """Updates pre-arrival patient vitals from Ambulance EMT directly to Hospital ER."""
    try:
        incident = svc.update_emt_vitals(
            incident_id,
            req.model_dump(exclude_unset=True, exclude_none=True),
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    await ws_manager.broadcast("VITALS_UPDATED", {"incident": incident})
    return {"success": True, "incident": incident}


@app.post("/api/108/incidents/{incident_id}/status", tags=["108 Dispatch"])
async def update_108_status(incident_id: str, req: IncidentStatusRequest) -> Dict[str, Any]:
    """Advances mission phase (en_route, arrived_scene, patient_picked_up, arrived_hospital, complete, cancel)."""
    try:
        incident = svc.advance_incident_status(incident_id, req.action, req.notes)
    except ValueError as exc:
        code = 404 if "not found" in str(exc).lower() else 400
        raise HTTPException(status_code=code, detail=str(exc))

    await ws_manager.broadcast("INCIDENT_STATUS_CHANGED", {"incident": incident, "action": req.action})
    return {"success": True, "incident": incident}


@app.post("/api/108/incidents/{incident_id}/hospital-ack", tags=["108 Dispatch"])
async def submit_hospital_ack(incident_id: str, req: HospitalAckRequest) -> Dict[str, Any]:
    """Hospital ER confirms bed/ICU readiness or requests diversion to next fastest hospital."""
    try:
        incident = svc.hospital_acknowledge(incident_id, req.hospital_id, req.ack_status, req.notes)
    except ValueError as exc:
        code = 404 if "not found" in str(exc).lower() else 400
        raise HTTPException(status_code=code, detail=str(exc))

    await ws_manager.broadcast("HOSPITAL_ACK", {"incident": incident, "ack_status": req.ack_status})
    return {"success": True, "incident": incident}


@app.post("/api/108/incidents/{incident_id}/police-action", tags=["108 Dispatch"])
async def submit_police_action(incident_id: str, req: TrafficPoliceActionRequest) -> Dict[str, Any]:
    """Traffic Police acknowledge or clear Green Corridor congestion along the route."""
    try:
        incident = svc.traffic_police_action(
            incident_id=incident_id,
            corridor_status=req.corridor_status,
            officer_unit=req.officer_unit,
            notes=req.notes,
            clear_route_congestion=req.clear_route_congestion,
        )
    except ValueError as exc:
        code = 404 if "not found" in str(exc).lower() else 400
        raise HTTPException(status_code=code, detail=str(exc))

    await ws_manager.broadcast(
        "POLICE_CORRIDOR_UPDATED",
        {"incident": incident, "corridor_status": req.corridor_status},
    )
    return {"success": True, "incident": incident}


@app.post("/api/108/incidents/{incident_id}/roadblock", tags=["108 Dispatch"])
async def toggle_108_roadblock(incident_id: str, req: IncidentRoadblockRequest) -> Dict[str, Any]:
    """Blocks/unblocks a route street segment and reroutes active ambulance live."""
    try:
        incident = svc.toggle_incident_roadblock(
            incident_id=incident_id,
            edge_id=req.edge_id,
            unblock=req.unblock,
            reported_by=req.reported_by,
        )
    except ValueError as exc:
        code = 404 if "not found" in str(exc).lower() else 400
        raise HTTPException(status_code=code, detail=str(exc))

    await ws_manager.broadcast("ROUTE_RECALCULATED", {"incident": incident})
    return {"success": True, "incident": incident}


# Static Files & Frontend Mount
static_dir = os.path.join(os.path.dirname(__file__), "static")
if not os.path.exists(static_dir):
    os.makedirs(static_dir, exist_ok=True)

app.mount("/static", StaticFiles(directory=static_dir), name="static")


@app.get("/")
def serve_index() -> FileResponse:
    """Serves the main application single-page dashboard."""
    index_path = os.path.join(static_dir, "index.html")
    if os.path.exists(index_path):
        return FileResponse(index_path)
    return JSONResponse(
        content={"message": "Frontend static/index.html is being prepared."},
        status_code=status.HTTP_200_OK
    )
