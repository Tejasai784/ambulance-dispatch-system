"""
High-Performance Search Engine for Dynamic Emergency Ambulance & Medical Warehouse Robot Path Planner.
Implements 9 AI search algorithms from scratch:
1. Traffic-Aware A* (f(n) = g(n) + h(n))
2. Bidirectional A* (consistent symmetric potential, simultaneous forward/backward search)
3. Weighted A* (f(n) = g(n) + 1.5 * h(n), bounded sub-optimal)
4. Dijkstra / Uniform Cost Search (f(n) = g(n))
5. Bidirectional Dijkstra (simultaneous forward/backward UCS)
6. Greedy Best-First Search (f(n) = h(n))
7. Beam Search (memory-bounded top-k heuristic search, k=20)
8. Breadth-First Search (FIFO queue)
9. Depth-First Search (LIFO stack)

Supports 4-direction and 8-direction movement with diagonal corner-cutting prevention,
weighted cell costs, waypoints, high-resolution performance timers, and optimality metrics.
"""

import math
import time
import heapq
from collections import deque
from typing import List, Tuple, Dict, Optional, Any, Set


SQRT_2 = math.sqrt(2)


def get_neighbors(
    r: int,
    c: int,
    grid: List[List[float]],
    movement: str = "4-dir"
) -> List[Tuple[int, int, float]]:
    """
    Returns valid accessible neighbors as (nr, nc, step_cost).
    Prevents diagonal corner-cutting through blocked cells.
    """
    rows = len(grid)
    cols = len(grid[0])
    neighbors: List[Tuple[int, int, float]] = []

    # 4 cardinal directions (dr, dc)
    cardinals = [(-1, 0), (1, 0), (0, -1), (0, 1)]

    for dr, dc in cardinals:
        nr, nc = r + dr, c + dc
        if 0 <= nr < rows and 0 <= nc < cols:
            cell_cost = grid[nr][nc]
            if cell_cost != -1:  # Not impassable
                neighbors.append((nr, nc, float(cell_cost)))

    if movement == "8-dir":
        # 4 diagonal directions
        diagonals = [(-1, -1), (-1, 1), (1, -1), (1, 1)]
        for dr, dc in diagonals:
            nr, nc = r + dr, c + dc
            if 0 <= nr < rows and 0 <= nc < cols:
                cell_cost = grid[nr][nc]
                if cell_cost == -1:
                    continue  # Target is blocked

                # Corner-cutting check:
                # To move diagonally from (r, c) to (r+dr, c+dc),
                # orthogonal neighbors (r+dr, c) and (r, c+dc) must NOT be blocked (-1).
                ortho1_blocked = (grid[r + dr][c] == -1)
                ortho2_blocked = (grid[r][c + dc] == -1)

                if ortho1_blocked or ortho2_blocked:
                    # Prevent squeezing through corners
                    continue

                # Diagonal step cost: sqrt(2) * cell_cost
                step_cost = SQRT_2 * float(cell_cost)
                neighbors.append((nr, nc, step_cost))

    return neighbors


def get_reverse_neighbors(
    r: int,
    c: int,
    grid: List[List[float]],
    movement: str = "4-dir"
) -> List[Tuple[int, int, float]]:
    """
    Returns predecessor cells (pr, pc, forward_step_cost) from which (r, c) can be reached
    in a single valid forward transition. Essential because entering (r, c) costs grid[r][c],
    making directed grid edge costs asymmetric when cell weights differ.
    """
    rows = len(grid)
    cols = len(grid[0])
    target_cost = float(grid[r][c])
    if target_cost == -1:
        return []

    predecessors: List[Tuple[int, int, float]] = []
    for dr, dc in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
        pr, pc = r + dr, c + dc
        if 0 <= pr < rows and 0 <= pc < cols and grid[pr][pc] != -1:
            predecessors.append((pr, pc, target_cost))

    if movement == "8-dir":
        diag_cost = SQRT_2 * target_cost
        for dr, dc in [(-1, -1), (-1, 1), (1, -1), (1, 1)]:
            pr, pc = r + dr, c + dc
            if 0 <= pr < rows and 0 <= pc < cols and grid[pr][pc] != -1:
                if grid[pr][c] == -1 or grid[r][pc] == -1:
                    continue
                predecessors.append((pr, pc, diag_cost))

    return predecessors


def heuristic(r1: int, c1: int, r2: int, c2: int, movement: str = "4-dir") -> float:
    """
    Calculates admissible heuristic distance.
    - 4-dir: Manhattan distance
    - 8-dir: Octile distance
    Minimum cell entry cost is assumed to be 1.0.
    """
    dr = abs(r1 - r2)
    dc = abs(c1 - c2)
    if movement == "8-dir":
        # Octile distance: diagonal movement cost is sqrt(2), cardinal is 1
        return max(dr, dc) + (SQRT_2 - 1.0) * min(dr, dc)
    else:
        # Manhattan distance
        return float(dr + dc)


def reconstruct_path(came_from: Dict[Tuple[int, int], Tuple[int, int]], current: Tuple[int, int]) -> List[Tuple[int, int]]:
    """Reconstructs path from start to goal via parent pointers."""
    path = [current]
    while current in came_from:
        current = came_from[current]
        path.append(current)
    path.reverse()
    return path


def calculate_path_cost(path: List[Tuple[int, int]], grid: List[List[float]], movement: str = "4-dir") -> float:
    """Calculates cumulative cost along a reconstructed path."""
    if len(path) <= 1:
        return 0.0
    total = 0.0
    for i in range(1, len(path)):
        pr, pc = path[i - 1]
        cr, cc = path[i]
        dr = abs(cr - pr)
        dc = abs(cc - pc)
        cell_cost = float(grid[cr][cc])
        if dr == 1 and dc == 1:
            total += SQRT_2 * cell_cost
        else:
            total += cell_cost
    return round(total, 4)


def _best_first_weighted_search(
    grid: List[List[float]],
    start: Tuple[int, int],
    goal: Tuple[int, int],
    movement: str,
    heuristic_weight: float
) -> Tuple[bool, List[Tuple[int, int]], Dict[Tuple[int, int], Tuple[int, int]]]:
    """
    Shared optimal/sub-optimal priority-queue solver for Dijkstra (w=0.0),
    Traffic-Aware A* (w=1.0), and Weighted A* (w=1.5).
    """
    explored_nodes: List[Tuple[int, int]] = []
    came_from: Dict[Tuple[int, int], Tuple[int, int]] = {}
    tie_counter = 0
    h_start = heuristic(start[0], start[1], goal[0], goal[1], movement) * heuristic_weight
    open_set: List[Tuple[float, int, int, int]] = [(h_start, tie_counter, start[0], start[1])]
    g_scores: Dict[Tuple[int, int], float] = {start: 0.0}
    closed_set: Set[Tuple[int, int]] = set()

    while open_set:
        _, _, r, c = heapq.heappop(open_set)
        curr = (r, c)
        if curr in closed_set:
            continue

        closed_set.add(curr)
        explored_nodes.append(curr)

        if curr == goal:
            return True, explored_nodes, came_from

        for nr, nc, step_cost in get_neighbors(r, c, grid, movement):
            nbr = (nr, nc)
            if nbr in closed_set:
                continue

            tentative_g = g_scores[curr] + step_cost
            if tentative_g < g_scores.get(nbr, float("inf")):
                g_scores[nbr] = tentative_g
                came_from[nbr] = curr
                tie_counter += 1
                h = heuristic(nr, nc, goal[0], goal[1], movement) * heuristic_weight
                heapq.heappush(open_set, (tentative_g + h, tie_counter, nr, nc))

    return False, explored_nodes, came_from


def _bidirectional_grid_search(
    grid: List[List[float]],
    start: Tuple[int, int],
    goal: Tuple[int, int],
    movement: str,
    use_heuristic: bool
) -> Tuple[bool, List[Tuple[int, int]], List[Tuple[int, int]]]:
    """
    Bidirectional Dijkstra / Bidirectional A* using consistent symmetric potentials
    p_f(v) = (h(v, goal) - h(start, v)) / 2 and p_b(v) = -p_f(v).
    Returns (found, explored_nodes, full_path).
    """
    def pot_f(node: Tuple[int, int]) -> float:
        if not use_heuristic:
            return 0.0
        return 0.5 * (
            heuristic(node[0], node[1], goal[0], goal[1], movement)
            - heuristic(start[0], start[1], node[0], node[1], movement)
        )

    def clean_top(heap: List[Tuple[float, int, int, int]], closed: Set[Tuple[int, int]]) -> None:
        while heap and (heap[0][2], heap[0][3]) in closed:
            heapq.heappop(heap)

    explored_nodes: List[Tuple[int, int]] = []
    g_f: Dict[Tuple[int, int], float] = {start: 0.0}
    g_b: Dict[Tuple[int, int], float] = {goal: 0.0}
    came_from_f: Dict[Tuple[int, int], Tuple[int, int]] = {}
    came_from_b: Dict[Tuple[int, int], Tuple[int, int]] = {}
    closed_f: Set[Tuple[int, int]] = set()
    closed_b: Set[Tuple[int, int]] = set()

    tie_f = 0
    tie_b = 0
    open_f: List[Tuple[float, int, int, int]] = [(pot_f(start), tie_f, start[0], start[1])]
    open_b: List[Tuple[float, int, int, int]] = [(-pot_f(goal), tie_b, goal[0], goal[1])]

    mu = float("inf")
    meet_node: Optional[Tuple[int, int]] = None

    while open_f and open_b:
        clean_top(open_f, closed_f)
        clean_top(open_b, closed_b)
        if not open_f or not open_b:
            break

        if open_f[0][0] + open_b[0][0] >= mu - 1e-9:
            break

        if len(open_f) <= len(open_b):
            _, _, r, c = heapq.heappop(open_f)
            curr = (r, c)
            closed_f.add(curr)
            explored_nodes.append(curr)

            if curr in g_b and g_f[curr] + g_b[curr] < mu:
                mu = g_f[curr] + g_b[curr]
                meet_node = curr

            for nr, nc, step_cost in get_neighbors(r, c, grid, movement):
                nbr = (nr, nc)
                if nbr in closed_f:
                    continue
                tentative_g = g_f[curr] + step_cost
                if tentative_g < g_f.get(nbr, float("inf")):
                    g_f[nbr] = tentative_g
                    came_from_f[nbr] = curr
                    tie_f += 1
                    heapq.heappush(open_f, (tentative_g + pot_f(nbr), tie_f, nr, nc))
                    if nbr in g_b and tentative_g + g_b[nbr] < mu:
                        mu = tentative_g + g_b[nbr]
                        meet_node = nbr
        else:
            _, _, r, c = heapq.heappop(open_b)
            curr = (r, c)
            closed_b.add(curr)
            explored_nodes.append(curr)

            if curr in g_f and g_f[curr] + g_b[curr] < mu:
                mu = g_f[curr] + g_b[curr]
                meet_node = curr

            for pr, pc, step_cost in get_reverse_neighbors(r, c, grid, movement):
                pred = (pr, pc)
                if pred in closed_b:
                    continue
                tentative_g = g_b[curr] + step_cost
                if tentative_g < g_b.get(pred, float("inf")):
                    g_b[pred] = tentative_g
                    came_from_b[pred] = curr
                    tie_b += 1
                    heapq.heappush(open_b, (tentative_g - pot_f(pred), tie_b, pr, pc))
                    if pred in g_f and g_f[pred] + tentative_g < mu:
                        mu = g_f[pred] + tentative_g
                        meet_node = pred

    if meet_node is None:
        return False, explored_nodes, []

    fwd = reconstruct_path(came_from_f, meet_node)
    bwd: List[Tuple[int, int]] = []
    cur = meet_node
    while cur in came_from_b:
        cur = came_from_b[cur]
        bwd.append(cur)

    return True, explored_nodes, fwd + bwd


def _beam_grid_search(
    grid: List[List[float]],
    start: Tuple[int, int],
    goal: Tuple[int, int],
    movement: str,
    beam_width: int = 20
) -> Tuple[bool, List[Tuple[int, int]], Dict[Tuple[int, int], Tuple[int, int]]]:
    """Memory-bounded Beam Search retaining only top-k lowest f(n) frontier nodes per depth."""
    explored_nodes: List[Tuple[int, int]] = []
    came_from: Dict[Tuple[int, int], Tuple[int, int]] = {}
    g_scores: Dict[Tuple[int, int], float] = {start: 0.0}
    visited: Set[Tuple[int, int]] = {start}
    beam: List[Tuple[int, int]] = [start]

    while beam:
        next_candidates: List[Tuple[float, Tuple[int, int]]] = []
        for curr in beam:
            explored_nodes.append(curr)
            if curr == goal:
                return True, explored_nodes, came_from

            for nr, nc, step_cost in get_neighbors(curr[0], curr[1], grid, movement):
                nbr = (nr, nc)
                tentative_g = g_scores[curr] + step_cost
                if nbr not in visited:
                    visited.add(nbr)
                    g_scores[nbr] = tentative_g
                    came_from[nbr] = curr
                    f_val = tentative_g + heuristic(nr, nc, goal[0], goal[1], movement)
                    next_candidates.append((f_val, nbr))

        next_candidates.sort(key=lambda item: item[0])
        beam = [node for _, node in next_candidates[:beam_width]]

    return False, explored_nodes, came_from


def search_segment(
    grid: List[List[float]],
    start: Tuple[int, int],
    goal: Tuple[int, int],
    algorithm: str = "astar",
    movement: str = "4-dir"
) -> Dict[str, Any]:
    """
    Executes a single search segment from start to goal using the selected algorithm.
    Returns dictionary with path, explored_nodes, cost, steps, nodes_expanded, runtime_ms, and guarantee.
    """
    t_start = time.perf_counter()

    # Pre-validation
    if grid[start[0]][start[1]] == -1:
        return {
            "success": False,
            "message": f"Start position {start} is on an impassable obstacle.",
            "path": [],
            "explored_nodes": [],
            "cost": 0.0,
            "steps": 0,
            "nodes_expanded": 0,
            "execution_time_ms": round((time.perf_counter() - t_start) * 1000, 3),
            "optimality_guarantee": "N/A"
        }

    if grid[goal[0]][goal[1]] == -1:
        return {
            "success": False,
            "message": f"Goal position {goal} is on an impassable obstacle.",
            "path": [],
            "explored_nodes": [],
            "cost": 0.0,
            "steps": 0,
            "nodes_expanded": 0,
            "execution_time_ms": round((time.perf_counter() - t_start) * 1000, 3),
            "optimality_guarantee": "N/A"
        }

    if start == goal:
        return {
            "success": True,
            "message": "Start and goal are identical.",
            "path": [start],
            "explored_nodes": [start],
            "cost": 0.0,
            "steps": 0,
            "nodes_expanded": 1,
            "execution_time_ms": round((time.perf_counter() - t_start) * 1000, 3),
            "optimality_guarantee": "Trivial single-cell path"
        }

    algo = algorithm.lower()
    explored_nodes: List[Tuple[int, int]] = []
    came_from: Dict[Tuple[int, int], Tuple[int, int]] = {}
    direct_path: Optional[List[Tuple[int, int]]] = None
    found = False

    if algo == "astar":
        optimality = "Guaranteed Optimal (Weighted Cost) — Admissible and consistent heuristic guides search with minimal cost guarantee."
        found, explored_nodes, came_from = _best_first_weighted_search(grid, start, goal, movement, 1.0)

    elif algo == "weighted_astar":
        optimality = "Bounded Sub-Optimal (w = 1.5) — Trades up to 1.5x cost bound for faster directed expansion."
        found, explored_nodes, came_from = _best_first_weighted_search(grid, start, goal, movement, 1.5)

    elif algo == "dijkstra":
        optimality = "Guaranteed Optimal (Weighted Cost) — Expands lowest cumulative cost frontier; optimal for all non-negative weights."
        found, explored_nodes, came_from = _best_first_weighted_search(grid, start, goal, movement, 0.0)

    elif algo == "bidirectional_astar":
        optimality = "Guaranteed Optimal (Weighted Cost) — Dual forward/backward A* waves meet in the middle using consistent potential."
        found, explored_nodes, direct_path = _bidirectional_grid_search(grid, start, goal, movement, use_heuristic=True)

    elif algo == "bidirectional_dijkstra":
        optimality = "Guaranteed Optimal (Weighted Cost) — Simultaneous forward/backward Uniform Cost frontiers meet cleanly."
        found, explored_nodes, direct_path = _bidirectional_grid_search(grid, start, goal, movement, use_heuristic=False)

    elif algo == "greedy":
        optimality = "Not Guaranteed Optimal — Prioritizes nodes closest to goal by heuristic distance; susceptible to costly traffic traps."
        tie_counter = 0
        h_start = heuristic(start[0], start[1], goal[0], goal[1], movement)
        open_set = [(h_start, tie_counter, start[0], start[1])]
        visited: Set[Tuple[int, int]] = {start}

        while open_set:
            _, _, r, c = heapq.heappop(open_set)
            curr = (r, c)
            explored_nodes.append(curr)

            if curr == goal:
                found = True
                break

            for nr, nc, _ in get_neighbors(r, c, grid, movement):
                nbr = (nr, nc)
                if nbr not in visited:
                    visited.add(nbr)
                    came_from[nbr] = curr
                    tie_counter += 1
                    h_nbr = heuristic(nr, nc, goal[0], goal[1], movement)
                    heapq.heappush(open_set, (h_nbr, tie_counter, nr, nc))

    elif algo == "beam":
        optimality = "Not Guaranteed Optimal / Incomplete — Memory-bounded heuristic search pruning each layer to top k=20 nodes."
        found, explored_nodes, came_from = _beam_grid_search(grid, start, goal, movement, beam_width=20)

    elif algo == "bfs":
        optimality = "Optimal in Step Count Only — Minimizes number of hops/grid cells traversed, but completely ignores terrain weights."
        queue: deque[Tuple[int, int]] = deque([start])
        visited = {start}

        while queue:
            r, c = queue.popleft()
            curr = (r, c)
            explored_nodes.append(curr)

            if curr == goal:
                found = True
                break

            for nr, nc, _ in get_neighbors(r, c, grid, movement):
                nbr = (nr, nc)
                if nbr not in visited:
                    visited.add(nbr)
                    came_from[nbr] = curr
                    queue.append(nbr)

    elif algo == "dfs":
        optimality = "Not Guaranteed Optimal — Uninformed LIFO deep exploration; wanders without cost or distance awareness."
        stack: List[Tuple[int, int]] = [start]
        visited = {start}

        while stack:
            curr = stack.pop()
            explored_nodes.append(curr)

            if curr == goal:
                found = True
                break

            for nr, nc, _ in reversed(get_neighbors(curr[0], curr[1], grid, movement)):
                nbr = (nr, nc)
                if nbr not in visited:
                    visited.add(nbr)
                    came_from[nbr] = curr
                    stack.append(nbr)

    else:
        return {
            "success": False,
            "message": f"Unknown algorithm '{algo}'",
            "path": [],
            "explored_nodes": [],
            "cost": 0.0,
            "steps": 0,
            "nodes_expanded": 0,
            "execution_time_ms": round((time.perf_counter() - t_start) * 1000, 3),
            "optimality_guarantee": "N/A"
        }

    t_end = time.perf_counter()
    runtime_ms = round((t_end - t_start) * 1000, 3)

    if not found:
        return {
            "success": False,
            "message": "No path available. The target is unreachable under current obstacles/beam constraints.",
            "path": [],
            "explored_nodes": explored_nodes,
            "cost": 0.0,
            "steps": 0,
            "nodes_expanded": len(explored_nodes),
            "execution_time_ms": runtime_ms,
            "optimality_guarantee": optimality
        }

    path = direct_path if direct_path is not None else reconstruct_path(came_from, goal)
    cost = calculate_path_cost(path, grid, movement)

    return {
        "success": True,
        "message": f"Path discovered successfully using {algo.upper()}.",
        "path": path,
        "explored_nodes": explored_nodes,
        "cost": cost,
        "steps": len(path) - 1,
        "nodes_expanded": len(explored_nodes),
        "execution_time_ms": runtime_ms,
        "optimality_guarantee": optimality
    }


def solve_path(
    grid: List[List[float]],
    start: Tuple[int, int],
    goal: Tuple[int, int],
    waypoint: Optional[Tuple[int, int]] = None,
    algorithm: str = "astar",
    movement: str = "4-dir",
    mode: str = "ambulance"
) -> Dict[str, Any]:
    """
    Solves full path with optional intermediate waypoint.
    If waypoint is provided:
      Segment 1: Start -> Waypoint
      Segment 2: Waypoint -> Goal
      Combines path without duplicating waypoint.
    """
    t_start = time.perf_counter()

    # Case 1: No waypoint
    if waypoint is None:
        seg_res = search_segment(grid, start, goal, algorithm, movement)
        if not seg_res["success"]:
            return {
                "success": False,
                "message": seg_res["message"],
                "algorithm": algorithm,
                "movement": movement,
                "mode": mode,
                "path": [],
                "explored_nodes": seg_res["explored_nodes"],
                "total_cost": 0.0,
                "steps": 0,
                "nodes_expanded": seg_res["nodes_expanded"],
                "execution_time_ms": seg_res["execution_time_ms"],
                "optimality_guarantee": seg_res["optimality_guarantee"],
                "segments": None,
                "signals_encountered": 0,
                "estimated_signal_delay_saved_sec": 0.0
            }

        # Count traffic signals (if in ambulance mode and signal cells cost == 1 with signal flag)
        signals_count = 0
        path = seg_res["path"]

        return {
            "success": True,
            "message": f"Successfully calculated route using {algorithm.upper()} in {movement} mode.",
            "algorithm": algorithm,
            "movement": movement,
            "mode": mode,
            "path": path,
            "explored_nodes": seg_res["explored_nodes"],
            "total_cost": round(seg_res["cost"], 2),
            "steps": seg_res["steps"],
            "nodes_expanded": seg_res["nodes_expanded"],
            "execution_time_ms": seg_res["execution_time_ms"],
            "optimality_guarantee": seg_res["optimality_guarantee"],
            "segments": [
                {
                    "segment_name": "Direct Route",
                    "from_point": {"r": start[0], "c": start[1]},
                    "to_point": {"r": goal[0], "c": goal[1]},
                    "success": True,
                    "cost": round(seg_res["cost"], 2),
                    "steps": seg_res["steps"],
                    "nodes_expanded": seg_res["nodes_expanded"],
                    "execution_time_ms": seg_res["execution_time_ms"]
                }
            ],
            "signals_encountered": signals_count,
            "estimated_signal_delay_saved_sec": 0.0
        }

    # Case 2: Waypoint provided
    # Segment 1: Start -> Waypoint
    seg1 = search_segment(grid, start, waypoint, algorithm, movement)
    if not seg1["success"]:
        return {
            "success": False,
            "message": f"Waypoint unreachable: {seg1['message']}",
            "algorithm": algorithm,
            "movement": movement,
            "mode": mode,
            "path": [],
            "explored_nodes": seg1["explored_nodes"],
            "total_cost": 0.0,
            "steps": 0,
            "nodes_expanded": seg1["nodes_expanded"],
            "execution_time_ms": seg1["execution_time_ms"],
            "optimality_guarantee": seg1["optimality_guarantee"],
            "segments": None,
            "signals_encountered": 0,
            "estimated_signal_delay_saved_sec": 0.0
        }

    # Segment 2: Waypoint -> Goal
    seg2 = search_segment(grid, waypoint, goal, algorithm, movement)
    if not seg2["success"]:
        return {
            "success": False,
            "message": f"Goal unreachable from waypoint: {seg2['message']}",
            "algorithm": algorithm,
            "movement": movement,
            "mode": mode,
            "path": seg1["path"],  # Partial path to waypoint
            "explored_nodes": seg1["explored_nodes"] + seg2["explored_nodes"],
            "total_cost": round(seg1["cost"], 2),
            "steps": seg1["steps"],
            "nodes_expanded": seg1["nodes_expanded"] + seg2["nodes_expanded"],
            "execution_time_ms": round(seg1["execution_time_ms"] + seg2["execution_time_ms"], 3),
            "optimality_guarantee": seg2["optimality_guarantee"],
            "segments": None,
            "signals_encountered": 0,
            "estimated_signal_delay_saved_sec": 0.0
        }

    # Seamless concatenation: seg1 + seg2[1:] (avoid duplicate waypoint)
    full_path = seg1["path"] + seg2["path"][1:]
    combined_explored = seg1["explored_nodes"] + seg2["explored_nodes"]
    total_cost = round(seg1["cost"] + seg2["cost"], 2)
    total_steps = len(full_path) - 1
    total_time_ms = round((time.perf_counter() - t_start) * 1000, 3)

    target_name1 = "Accident Site" if mode == "ambulance" else "Medicine/Blood Rack"
    target_name2 = "Emergency Hospital" if mode == "ambulance" else "Emergency Triage Bay"

    return {
        "success": True,
        "message": f"Multi-segment route solved ({target_name1} -> {target_name2}) using {algorithm.upper()}.",
        "algorithm": algorithm,
        "movement": movement,
        "mode": mode,
        "path": full_path,
        "explored_nodes": combined_explored,
        "total_cost": total_cost,
        "steps": total_steps,
        "nodes_expanded": len(combined_explored),
        "execution_time_ms": total_time_ms,
        "optimality_guarantee": seg1["optimality_guarantee"],
        "segments": [
            {
                "segment_name": f"Leg 1: Origin to {target_name1}",
                "from_point": {"r": start[0], "c": start[1]},
                "to_point": {"r": waypoint[0], "c": waypoint[1]},
                "success": True,
                "cost": round(seg1["cost"], 2),
                "steps": seg1["steps"],
                "nodes_expanded": seg1["nodes_expanded"],
                "execution_time_ms": seg1["execution_time_ms"]
            },
            {
                "segment_name": f"Leg 2: {target_name1} to {target_name2}",
                "from_point": {"r": waypoint[0], "c": waypoint[1]},
                "to_point": {"r": goal[0], "c": goal[1]},
                "success": True,
                "cost": round(seg2["cost"], 2),
                "steps": seg2["steps"],
                "nodes_expanded": seg2["nodes_expanded"],
                "execution_time_ms": seg2["execution_time_ms"]
            }
        ],
        "signals_encountered": 0,
        "estimated_signal_delay_saved_sec": 0.0
    }


def compare_algorithms(
    grid: List[List[float]],
    start: Tuple[int, int],
    goal: Tuple[int, int],
    waypoint: Optional[Tuple[int, int]] = None,
    movement: str = "4-dir",
    mode: str = "ambulance"
) -> Dict[str, Any]:
    """
    Executes all 4 search algorithms on the exact same grid, endpoints, and settings.
    Gathers metrics, highlights the winning algorithms per category, and generates an educational summary.
    """
    algos = [
        ("astar", "Traffic-Aware A*"),
        ("bidirectional_astar", "Bidirectional A*"),
        ("weighted_astar", "Weighted A* (w=1.5)"),
        ("dijkstra", "Dijkstra / UCS"),
        ("bidirectional_dijkstra", "Bidirectional Dijkstra"),
        ("greedy", "Greedy Best-First"),
        ("beam", "Beam Search (k=20)"),
        ("bfs", "Breadth-First Search (BFS)"),
        ("dfs", "Depth-First Search (DFS)")
    ]

    results: Dict[str, Any] = {}
    best_cost = float("inf")
    best_cost_algo = None

    fewest_expanded = float("inf")
    fewest_expanded_algo = None

    fastest_time = float("inf")
    fastest_algo = None

    shortest_steps = float("inf")
    shortest_steps_algo = None

    for key, name in algos:
        res = solve_path(grid, start, goal, waypoint, algorithm=key, movement=movement, mode=mode)
        results[key] = {
            "algorithm": key,
            "algorithm_name": name,
            "success": res["success"],
            "total_cost": res["total_cost"] if res["success"] else 0.0,
            "steps": res["steps"] if res["success"] else 0,
            "nodes_expanded": res["nodes_expanded"],
            "execution_time_ms": res["execution_time_ms"],
            "optimality_guarantee": res["optimality_guarantee"],
            "path": [{"r": p[0], "c": p[1]} for p in res["path"]]
        }

        if res["success"]:
            if res["total_cost"] < best_cost:
                best_cost = res["total_cost"]
                best_cost_algo = name
            if res["nodes_expanded"] < fewest_expanded:
                fewest_expanded = res["nodes_expanded"]
                fewest_expanded_algo = name
            if res["execution_time_ms"] < fastest_time:
                fastest_time = res["execution_time_ms"]
                fastest_algo = name
            if res["steps"] < shortest_steps:
                shortest_steps = res["steps"]
                shortest_steps_algo = name

    # Build comparative summary
    summary_parts = []
    if best_cost_algo:
        summary_parts.append(f"Lowest movement cost achieved by {best_cost_algo} ({best_cost}).")
    if fewest_expanded_algo:
        summary_parts.append(f"Fewest nodes expanded by {fewest_expanded_algo} ({fewest_expanded} nodes).")
    if shortest_steps_algo:
        summary_parts.append(f"Shortest path in hops/steps: {shortest_steps_algo} ({shortest_steps} steps).")
    if fastest_algo:
        summary_parts.append(f"Fastest execution: {fastest_algo} ({fastest_time:.2f} ms).")

    summary = " ".join(summary_parts)

    return {
        "success": True,
        "message": f"All {len(algos)} algorithms successfully benchmarked on identical grid state.",
        "movement": movement,
        "mode": mode,
        "results": results,
        "best_cost_algorithm": best_cost_algo,
        "fewest_expanded_algorithm": fewest_expanded_algo,
        "fastest_algorithm": fastest_algo,
        "shortest_steps_algorithm": shortest_steps_algo,
        "comparison_summary": summary
    }
