"""
Comprehensive tests for:
1. All 9 AI search algorithms on 25x25 weighted grids (A*, Bidirectional A*, Weighted A*,
   Dijkstra, Bidirectional Dijkstra, Greedy, Beam Search, BFS, DFS).
2. Optimality verification: Bidirectional A* and Bidirectional Dijkstra must match Dijkstra's
   exact optimal cost on asymmetric weighted grids (4-dir and 8-dir) AND real directed OSM roads.
3. Real-world OpenStreetMap street graph endpoints (/api/road/cities, /api/road/dispatch,
   /api/road/replan, /api/road/compare).
4. Minimal-input auto-selection (auto dispatch station & fastest-ETA hospital under rush-hour traffic).
"""

import random
from fastapi.testclient import TestClient

from app import app
from presets import create_empty_grid
from search_engine import solve_path, compare_algorithms
from road_data import get_city_graph
from road_engine import solve_road_dispatch, replan_road_dispatch, compare_road_algorithms

client = TestClient(app)


ALL_9_ALGOS = [
    "astar",
    "bidirectional_astar",
    "weighted_astar",
    "dijkstra",
    "bidirectional_dijkstra",
    "greedy",
    "beam",
    "bfs",
    "dfs",
]


def test_grid_all_nine_algorithms_solve_open_grid():
    grid = create_empty_grid(25, 1.0)
    start = (1, 1)
    goal = (20, 20)

    for algo in ALL_9_ALGOS:
        res = solve_path(grid, start, goal, algorithm=algo, movement="4-dir")
        assert res["success"] is True, f"Algorithm {algo} failed on open grid"
        assert res["path"][0] == start
        assert res["path"][-1] == goal
        assert res["total_cost"] > 0


def test_grid_bidirectional_optimality_matches_dijkstra_on_weighted_grids():
    """Bidirectional A* and Bidirectional Dijkstra must match Dijkstra exact cost on asymmetric weighted grids."""
    rng = random.Random(2026)
    for movement in ("4-dir", "8-dir"):
        grid = create_empty_grid(25, 1.0)
        for r in range(25):
            for c in range(25):
                if (r, c) in {(1, 1), (22, 22)}:
                    continue
                roll = rng.random()
                if roll < 0.18:
                    grid[r][c] = -1.0
                elif roll < 0.45:
                    grid[r][c] = float(rng.choice([3, 5, 7]))

        res_dijk = solve_path(grid, (1, 1), (22, 22), algorithm="dijkstra", movement=movement)
        res_bi_dijk = solve_path(grid, (1, 1), (22, 22), algorithm="bidirectional_dijkstra", movement=movement)
        res_astar = solve_path(grid, (1, 1), (22, 22), algorithm="astar", movement=movement)
        res_bi_astar = solve_path(grid, (1, 1), (22, 22), algorithm="bidirectional_astar", movement=movement)
        res_wastar = solve_path(grid, (1, 1), (22, 22), algorithm="weighted_astar", movement=movement)

        assert res_dijk["success"] is True
        assert res_bi_dijk["success"] is True
        assert res_astar["success"] is True
        assert res_bi_astar["success"] is True
        assert res_wastar["success"] is True

        opt_cost = res_dijk["total_cost"]
        assert abs(res_astar["total_cost"] - opt_cost) < 1e-2
        assert abs(res_bi_dijk["total_cost"] - opt_cost) < 1e-2
        assert abs(res_bi_astar["total_cost"] - opt_cost) < 1e-2
        assert res_wastar["total_cost"] <= opt_cost * 1.5 + 1e-2


def test_grid_compare_returns_all_nine_algorithms():
    grid = create_empty_grid(25, 1.0)
    comp = compare_algorithms(grid, (2, 2), (18, 18), movement="4-dir")
    assert comp["success"] is True
    for algo in ALL_9_ALGOS:
        assert algo in comp["results"], f"Missing {algo} in compare_algorithms output"


def test_road_cities_endpoint_and_graph_integrity():
    res = client.get("/api/road/cities")
    assert res.status_code == 200
    cities = res.json()
    assert len(cities) >= 1
    city_ids = [c["id"] for c in cities]
    assert "bengaluru_indiranagar" in city_ids

    detail_res = client.get("/api/road/cities/bengaluru_indiranagar")
    assert detail_res.status_code == 200
    graph = detail_res.json()
    assert len(graph["nodes"]) > 100
    assert len(graph["edges"]) > 200
    assert len(graph["hospitals"]) >= 3
    assert len(graph["dispatch_stations"]) >= 2


def test_road_all_nine_algorithms_and_bidirectional_optimality():
    graph = get_city_graph("bengaluru_indiranagar")
    acc = graph["default_accident"]

    dijk = solve_road_dispatch(
        graph,
        accident_lat=acc["lat"],
        accident_lon=acc["lon"],
        algorithm="dijkstra",
        traffic_scenario="rush_hour",
    )
    assert dijk["success"] is True

    for algo in ALL_9_ALGOS:
        res = solve_road_dispatch(
            graph,
            accident_lat=acc["lat"],
            accident_lon=acc["lon"],
            hospital_id=dijk["hospital"]["id"],
            algorithm=algo,
            traffic_scenario="rush_hour",
        )
        assert res["success"] is True, f"Road algorithm {algo} failed"
        assert res["distance_m"] > 0
        assert res["travel_time_sec"] > 0
        assert len(res["polyline"]) >= 2

        if algo in {"astar", "bidirectional_astar", "bidirectional_dijkstra"}:
            assert abs(res["travel_time_sec"] - dijk["travel_time_sec"]) < 0.5, (
                f"{algo} ETA {res['travel_time_sec']} diverged from Dijkstra {dijk['travel_time_sec']}"
            )
        if algo == "weighted_astar":
            assert res["travel_time_sec"] <= dijk["travel_time_sec"] * 1.5 + 0.5


def test_road_minimal_input_dispatch_and_replan_endpoints():
    graph = get_city_graph("bengaluru_indiranagar")
    acc = graph["default_accident"]

    # Minimal-input dispatch: only city_id + accident lat/lon!
    dispatch_res = client.post("/api/road/dispatch", json={
        "city_id": "bengaluru_indiranagar",
        "accident": {"lat": acc["lat"], "lon": acc["lon"]},
        "algorithm": "astar",
        "traffic_scenario": "rush_hour",
    })
    assert dispatch_res.status_code == 200
    d_data = dispatch_res.json()
    assert d_data["success"] is True
    assert d_data["origin"]["node_id"] is not None
    assert d_data["hospital"]["id"] is not None
    assert len(d_data["hospital_rankings"]) >= 3
    assert len(d_data["path_edges"]) >= 2

    # Block an edge halfway along the returned route and verify replanning avoids it
    mid_edge = d_data["path_edges"][len(d_data["path_edges"]) // 2]
    blocked_id = mid_edge["id"]
    cur_pt = d_data["polyline"][0]

    replan_res = client.post("/api/road/replan", json={
        "city_id": "bengaluru_indiranagar",
        "current_coord": {"lat": cur_pt[0], "lon": cur_pt[1]},
        "accident": {"lat": acc["lat"], "lon": acc["lon"]},
        "waypoint_reached": False,
        "hospital_id": d_data["hospital"]["id"],
        "algorithm": "bidirectional_astar",
        "traffic_scenario": "rush_hour",
        "blocked_edges": [],
        "new_blocked_edge": blocked_id,
    })
    assert replan_res.status_code == 200
    r_data = replan_res.json()
    assert r_data["success"] is True
    new_edge_ids = {e["id"] for e in r_data["path_edges"]}
    assert blocked_id not in new_edge_ids, "Replanned street path must avoid blocked road segment"


def test_road_compare_endpoint():
    graph = get_city_graph("nyc_midtown")
    acc = graph["default_accident"]

    res = client.post("/api/road/compare", json={
        "city_id": "nyc_midtown",
        "accident": {"lat": acc["lat"], "lon": acc["lon"]},
        "traffic_scenario": "rush_hour",
    })
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    for algo in ALL_9_ALGOS:
        assert algo in data["results"]
    assert data["best_eta_algorithm"] is not None
    assert data["fewest_expanded_algorithm"] is not None


def test_road_current_location_distance_km_and_approach_plan():
    # Verify city detail includes street_anchors for local autocomplete
    detail = client.get("/api/road/cities/bengaluru_indiranagar").json()
    assert len(detail.get("street_anchors", [])) > 10

    # Geocode local street anchor without hitting network
    geo_res = client.post("/api/road/geocode-location", json={
        "query": "100 Feet Road",
        "city_id": "bengaluru_indiranagar",
    })
    assert geo_res.status_code == 200
    geo = geo_res.json()
    assert geo["in_active_city"] is True
    assert "100 Feet Road" in geo["name"]

    # Direct transport from Current Location -> Nearby Hospital
    dispatch_res = client.post("/api/road/dispatch", json={
        "city_id": "bengaluru_indiranagar",
        "origin": {"lat": geo["lat"], "lon": geo["lon"]},
        "accident": {"lat": geo["lat"], "lon": geo["lon"]},
        "include_accident_waypoint": False,
        "algorithm": "astar",
        "traffic_scenario": "rush_hour",
    })
    assert dispatch_res.status_code == 200
    d_data = dispatch_res.json()
    assert d_data["success"] is True
    assert d_data["distance_km"] > 0
    assert d_data["straight_line_km"] > 0
    assert "approach_plan" in d_data
    plan = d_data["approach_plan"]
    assert plan["survival_status"] in {"HIGH_WINDOW", "ON_TARGET", "CRITICAL_DELAY"}
    assert len(plan["approach_steps"]) == 3
    assert "km" in plan["approach_steps"][0]

