"""
API Integration tests for FastAPI endpoints:
- /api/health
- /api/presets & /api/presets/{preset_id}
- /api/solve
- /api/replan
- /api/compare
- Validation & error handling
"""

import pytest
from fastapi.testclient import TestClient
from app import app
from presets import create_empty_grid

client = TestClient(app)


def test_health_endpoint():
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert "grid_size" in data
    assert "supported_algorithms" in data


def test_presets_endpoints():
    # List presets
    response = client.get("/api/presets")
    assert response.status_code == 200
    presets = response.json()
    assert len(presets) >= 4
    preset_ids = [p["id"] for p in presets]
    assert "urban_rush_hour" in preset_ids
    assert "medical_warehouse" in preset_ids
    assert "maze" in preset_ids
    assert "random_weighted" in preset_ids

    # Fetch Urban Rush Hour
    resp_urban = client.get("/api/presets/urban_rush_hour")
    assert resp_urban.status_code == 200
    urban_data = resp_urban.json()
    assert len(urban_data["grid"]) == 25
    assert len(urban_data["grid"][0]) == 25
    assert urban_data["mode"] == "ambulance"

    # Fetch Random with seed
    resp_rand = client.get("/api/presets/random_weighted?seed=12345")
    assert resp_rand.status_code == 200
    rand_data = resp_rand.json()
    assert rand_data["seed"] == 12345


def test_solve_endpoint_valid():
    grid = create_empty_grid(25, 1.0)
    payload = {
        "grid": grid,
        "start": {"r": 0, "c": 0},
        "goal": {"r": 5, "c": 5},
        "waypoint": {"r": 2, "c": 3},
        "algorithm": "astar",
        "movement": "4-dir",
        "mode": "ambulance"
    }
    response = client.post("/api/solve", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert len(data["path"]) > 0
    assert data["path"][0] == {"r": 0, "c": 0}
    assert data["path"][-1] == {"r": 5, "c": 5}
    assert data["total_cost"] > 0
    assert data["steps"] == len(data["path"]) - 1
    assert data["nodes_expanded"] > 0


def test_replan_endpoint_with_dynamic_obstacle():
    grid = create_empty_grid(25, 1.0)
    # Moving from (2, 2) towards goal (2, 6)
    # New obstacle appears directly ahead at (2, 3)
    payload = {
        "grid": grid,
        "current_position": {"r": 2, "c": 2},
        "goal": {"r": 2, "c": 6},
        "waypoint": None,
        "waypoint_reached": True,
        "algorithm": "astar",
        "movement": "4-dir",
        "mode": "ambulance",
        "obstacle_added": {"r": 2, "c": 3}
    }
    response = client.post("/api/replan", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    # The new path must navigate around (2, 3)
    path_coords = [(p["r"], p["c"]) for p in data["path"]]
    assert (2, 3) not in path_coords, "Replanned route must not pass through newly added dynamic obstacle"
    assert data["path"][0] == {"r": 2, "c": 2}
    assert data["path"][-1] == {"r": 2, "c": 6}


def test_replan_rejects_obstacle_on_agent():
    grid = create_empty_grid(25, 1.0)
    payload = {
        "grid": grid,
        "current_position": {"r": 2, "c": 2},
        "goal": {"r": 2, "c": 6},
        "obstacle_added": {"r": 2, "c": 2}  # Directly on agent!
    }
    response = client.post("/api/replan", json=payload)
    assert response.status_code == 400
    assert "Cannot place a dynamic obstacle on top of the moving agent" in response.json()["detail"]


def test_compare_endpoint():
    grid = create_empty_grid(25, 1.0)
    payload = {
        "grid": grid,
        "start": {"r": 1, "c": 1},
        "goal": {"r": 8, "c": 8},
        "waypoint": None,
        "movement": "4-dir",
        "mode": "ambulance"
    }
    response = client.post("/api/compare", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert "astar" in data["results"]
    assert "dijkstra" in data["results"]
    assert "greedy" in data["results"]
    assert "bfs" in data["results"]
    assert data["best_cost_algorithm"] is not None


def test_invalid_grid_dimensions_validation():
    # Only 2 rows instead of 25
    bad_grid = [[1.0] * 25, [1.0] * 25]
    payload = {
        "grid": bad_grid,
        "start": {"r": 0, "c": 0},
        "goal": {"r": 1, "c": 1}
    }
    response = client.post("/api/solve", json=payload)
    assert response.status_code == 422  # Pydantic validation error


def test_solve_with_traffic_signals_delay_estimate():
    grid = create_empty_grid(25, 1.0)
    # Start at (0, 0), goal at (0, 4). Route: (0,0)->(0,1)->(0,2)->(0,3)->(0,4)
    # Place signals at (0, 1) and (0, 3)
    signals = [{"r": 0, "c": 1}, {"r": 0, "c": 3}]
    payload = {
        "grid": grid,
        "start": {"r": 0, "c": 0},
        "goal": {"r": 0, "c": 4},
        "algorithm": "astar",
        "movement": "4-dir",
        "mode": "ambulance",
        "signals": signals
    }
    response = client.post("/api/solve", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["signals_encountered"] == 2
    assert data["estimated_signal_delay_saved_sec"] == 30.0  # 2 * 15.0


def test_warehouse_mode_solve():
    grid = create_empty_grid(25, 1.0)
    # Put a corridor of cost 5
    grid[1][1] = 5.0
    payload = {
        "grid": grid,
        "start": {"r": 0, "c": 1},
        "goal": {"r": 2, "c": 1},
        "algorithm": "astar",
        "movement": "4-dir",
        "mode": "warehouse"
    }
    response = client.post("/api/solve", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["mode"] == "warehouse"

