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
from fastapi import FastAPI, HTTPException, status, Query
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from models import (
    SolveRequest,
    SolveResponse,
    ReplanRequest,
    CompareRequest,
    CompareResponse,
    Point
)
from search_engine import solve_path, compare_algorithms
from presets import (
    get_urban_rush_hour_preset,
    get_medical_warehouse_preset,
    get_maze_preset,
    generate_random_grid
)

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
        "supported_algorithms": ["astar", "dijkstra", "greedy", "bfs"],
        "supported_modes": ["ambulance", "warehouse"],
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
