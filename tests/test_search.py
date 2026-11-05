"""
Unit tests for the search engine:
- Verifies A*, Dijkstra, Greedy Best-First, and BFS
- Tests weighted terrain behavior (A* and Dijkstra avoid high-cost cells; BFS ignores weights)
- Tests diagonal corner-cutting prevention
- Tests intermediate waypoints (correct chaining, non-duplicated waypoint)
- Tests unreachable / blocked goals
- Tests high-resolution execution time and node expansion counts
"""

import pytest
import math
from search_engine import (
    get_neighbors,
    heuristic,
    search_segment,
    solve_path,
    compare_algorithms,
    calculate_path_cost,
    SQRT_2
)
from presets import create_empty_grid


def test_heuristic_admissibility():
    """Manhattan and Octile heuristics must never overestimate true distances."""
    # 4-dir Manhattan
    h4 = heuristic(0, 0, 3, 4, movement="4-dir")
    assert h4 == 7.0

    # 8-dir Octile
    # dr = 3, dc = 4 -> min=3, max=4 -> 4 + (sqrt(2)-1)*3 = 1 + 3*sqrt(2) approx 5.2426
    h8 = heuristic(0, 0, 3, 4, movement="8-dir")
    expected = 4 + (SQRT_2 - 1.0) * 3
    assert abs(h8 - expected) < 1e-5
    # Must be less than or equal to Manhattan
    assert h8 <= h4


def test_diagonal_corner_cutting_prevention():
    """Diagonal movement must not squeeze through blocked orthogonal corners."""
    # 3x3 grid with wall at (0, 1)
    grid = create_empty_grid(3, 1.0)
    grid[0][1] = -1.0  # Wall to the right of (0, 0)

    # From (0, 0) moving to (1, 1) diagonally
    # Orthogonal neighbors are (0, 1) [BLOCKED] and (1, 0) [OPEN]
    # Under strict corner-cutting prevention, moving to (1, 1) should be disallowed!
    neighbors = get_neighbors(0, 0, grid, movement="8-dir")
    neighbor_coords = [(nr, nc) for nr, nc, _ in neighbors]

    assert (1, 1) not in neighbor_coords, "Diagonal corner cutting should be prohibited when an orthogonal wall is present"
    assert (1, 0) in neighbor_coords, "Direct cardinal move to open cell must be allowed"

    # Wall at (1, 0) instead
    grid2 = create_empty_grid(3, 1.0)
    grid2[1][0] = -1.0
    neighbors2 = get_neighbors(0, 0, grid2, movement="8-dir")
    neighbor_coords2 = [(nr, nc) for nr, nc, _ in neighbors2]
    assert (1, 1) not in neighbor_coords2

    # Both open
    grid3 = create_empty_grid(3, 1.0)
    neighbors3 = get_neighbors(0, 0, grid3, movement="8-dir")
    neighbor_coords3 = [(nr, nc) for nr, nc, _ in neighbors3]
    assert (1, 1) in neighbor_coords3, "Diagonal move must be allowed when both orthogonal neighbors are free"


def test_four_algorithms_on_simple_grid():
    """All 4 algorithms should find a valid path on an unweighted open grid."""
    grid = create_empty_grid(25, 1.0)
    start = (2, 2)
    goal = (10, 10)

    for algo in ["astar", "dijkstra", "greedy", "bfs"]:
        res = solve_path(grid, start, goal, algorithm=algo, movement="4-dir")
        assert res["success"] is True, f"{algo} failed to find path"
        assert res["path"][0] == start
        assert res["path"][-1] == goal
        assert res["steps"] > 0
        assert res["total_cost"] > 0
        assert res["nodes_expanded"] > 0
        assert res["execution_time_ms"] >= 0


def test_weighted_terrain_behavior():
    """
    On a weighted grid, A* and Dijkstra must find the lower-cost detour,
    while BFS takes the straight line through heavy traffic because it minimizes hops.
    """
    # 5x5 grid:
    # Start at (2, 0), Goal at (2, 4)
    # Direct line row 2 has cost 10 for cells (2, 1), (2, 2), (2, 3) (total cost 30 + 1 = 31)
    # Row 1 is clear (cost 1). Detour: (2,0)->(1,0)->(1,1)->(1,2)->(1,3)->(1,4)->(2,4)
    # Detour steps: 6 steps of cost 1 = 6.
    grid = create_empty_grid(5, 1.0)
    grid[2][1] = 10.0
    grid[2][2] = 10.0
    grid[2][3] = 10.0

    start = (2, 0)
    goal = (2, 4)

    # 1. A* should take the cheap detour around the expensive heavy traffic
    res_astar = solve_path(grid, start, goal, algorithm="astar", movement="4-dir")
    assert res_astar["success"] is True
    # A* cost should be minimal (detour = 6 steps of cost 1 = 6.0)
    assert res_astar["total_cost"] == 6.0

    # 2. Dijkstra should also find optimal cost 6.0
    res_dijkstra = solve_path(grid, start, goal, algorithm="dijkstra", movement="4-dir")
    assert res_dijkstra["success"] is True
    assert res_dijkstra["total_cost"] == 6.0

    # 3. BFS minimizes steps (4 steps straight through row 2) even though cost is high (31.0)
    res_bfs = solve_path(grid, start, goal, algorithm="bfs", movement="4-dir")
    assert res_bfs["success"] is True
    assert res_bfs["steps"] == 4, "BFS must find shortest step path (4 hops)"
    assert res_bfs["total_cost"] > res_astar["total_cost"], "BFS total cost should be higher on weighted terrain"


def test_waypoint_chaining():
    """Waypoint routing must correctly solve Start -> Waypoint -> Goal and not duplicate waypoint."""
    grid = create_empty_grid(25, 1.0)
    start = (1, 1)
    waypoint = (5, 5)
    goal = (10, 10)

    res = solve_path(grid, start, goal, waypoint=waypoint, algorithm="astar", movement="4-dir")
    assert res["success"] is True
    path = res["path"]

    assert path[0] == start
    assert path[-1] == goal
    assert waypoint in path

    # Check waypoint appears exactly once in the combined path
    waypoint_count = sum(1 for p in path if p == waypoint)
    assert waypoint_count == 1, f"Waypoint should appear exactly once, got {waypoint_count}"

    # Total steps must equal len(path) - 1
    assert res["steps"] == len(path) - 1
    assert res["segments"] is not None
    assert len(res["segments"]) == 2
    assert res["segments"][0]["to_point"] == {"r": 5, "c": 5}
    assert res["segments"][1]["from_point"] == {"r": 5, "c": 5}


def test_unreachable_target():
    """When a target is surrounded by obstacles, search must return success=False cleanly."""
    grid = create_empty_grid(25, 1.0)
    # Enclose goal (10, 10) completely with walls
    for dr in [-1, 0, 1]:
        for dc in [-1, 0, 1]:
            if (dr, dc) != (0, 0):
                grid[10 + dr][10 + dc] = -1.0

    start = (2, 2)
    goal = (10, 10)

    for algo in ["astar", "dijkstra", "greedy", "bfs"]:
        res = solve_path(grid, start, goal, algorithm=algo, movement="4-dir")
        assert res["success"] is False
        assert "No path available" in res["message"] or "unreachable" in res["message"]
        assert len(res["path"]) == 0
        assert res["nodes_expanded"] > 0


def test_start_or_goal_on_obstacle():
    """Placing start or goal directly on an obstacle must be caught immediately."""
    grid = create_empty_grid(25, 1.0)
    grid[2][2] = -1.0

    res = solve_path(grid, (2, 2), (10, 10), algorithm="astar")
    assert res["success"] is False
    assert "Start position" in res["message"]

    res_goal = solve_path(grid, (0, 0), (2, 2), algorithm="astar")
    assert res_goal["success"] is False
    assert "Goal position" in res_goal["message"]


def test_compare_all_algorithms():
    """compare_algorithms must run all 4 algorithms on identical grid and populate comparative metrics."""
    grid = create_empty_grid(25, 1.0)
    start = (1, 1)
    goal = (15, 15)

    comp = compare_algorithms(grid, start, goal, movement="4-dir", mode="ambulance")
    assert comp["success"] is True
    assert "astar" in comp["results"]
    assert "dijkstra" in comp["results"]
    assert "greedy" in comp["results"]
    assert "bfs" in comp["results"]

    for key, item in comp["results"].items():
        assert item["success"] is True
        assert item["total_cost"] > 0
        assert item["steps"] > 0
        assert item["nodes_expanded"] > 0
        assert item["execution_time_ms"] >= 0
        assert len(item["path"]) > 0

    assert comp["best_cost_algorithm"] is not None
    assert comp["comparison_summary"] != ""
