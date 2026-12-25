"""
Real-World Road Network AI Search Engine (Option B).
Implements 9 graph search algorithms from scratch on OpenStreetMap directed street networks:
1. Traffic-Aware A* (f(n) = g(n) + h(n), geodesic Haversine time/distance heuristic)
2. Bidirectional A* (symmetric potential forward + backward search along reverse edges)
3. Weighted A* (f(n) = g(n) + 1.5 * h(n), bounded sub-optimal)
4. Dijkstra / Uniform Cost Search (f(n) = g(n))
5. Bidirectional Dijkstra (simultaneous forward/backward UCS)
6. Greedy Best-First Search (f(n) = h(n))
7. Beam Search (memory-bounded top-k layer pruning, k=35)
8. Breadth-First Search (FIFO queue, minimizes intersection hops)
9. Depth-First Search (LIFO stack, uninformed deep traversal)

Supports live traffic scenarios, dynamic roadblock edge closures, minimal-input
auto-selection of nearest Dispatch Station & fastest-ETA Hospital, and concurrent
multi-algorithm benchmarking.
"""

import heapq
import time
from collections import deque
from typing import Any, Dict, List, Optional, Set, Tuple

from road_data import haversine_m, describe_node_location


ROAD_ALGORITHMS: List[Tuple[str, str]] = [
    ("astar", "Traffic-Aware A*"),
    ("bidirectional_astar", "Bidirectional A*"),
    ("weighted_astar", "Weighted A* (w=1.5)"),
    ("dijkstra", "Dijkstra / UCS"),
    ("bidirectional_dijkstra", "Bidirectional Dijkstra"),
    ("greedy", "Greedy Best-First"),
    ("beam", "Beam Search (k=35)"),
    ("bfs", "Breadth-First Search (BFS)"),
    ("dfs", "Depth-First Search (DFS)"),
]


def _scenario_congestion(edge: Dict[str, Any], scenario: str, overrides: Dict[str, float]) -> float:
    """Computes effective congestion factor (>= 1.0 unless overridden) for a street edge."""
    eid = edge["id"]
    if eid in overrides:
        return max(0.5, float(overrides[eid]))

    rush = float(edge.get("rush_factor", 1.5))
    sc = (scenario or "rush_hour").lower()
    if sc == "free_flow":
        return 1.0
    if sc == "moderate":
        return 1.0 + 0.45 * max(0.0, rush - 1.0)
    if sc == "storm":
        return 1.35 * max(1.0, rush)
    return max(1.0, rush)


def _congestion_level(congestion_factor: float) -> str:
    if congestion_factor >= 2.2:
        return "jam"
    if congestion_factor >= 1.45:
        return "slow"
    return "normal"


def prepare_weighted_graph(
    city_graph: Dict[str, Any],
    traffic_scenario: str = "rush_hour",
    optimize_by: str = "time",
    blocked_edges: Optional[Set[str]] = None,
    traffic_overrides: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """
    Builds forward and reverse adjacency lists with live edge costs (seconds or meters)
    and computes strict upper-bound speed v_max_mps so Haversine heuristics stay admissible.
    """
    blocked = blocked_edges or set()
    overrides = traffic_overrides or {}
    nodes = city_graph["nodes"]
    adj: Dict[str, List[Tuple[str, float, Dict[str, Any]]]] = {nid: [] for nid in nodes}
    rev_adj: Dict[str, List[Tuple[str, float, Dict[str, Any]]]] = {nid: [] for nid in nodes}
    max_eff_speed_mps = 1.0

    for edge in city_graph["edges"]:
        eid = edge["id"]
        if eid in blocked:
            continue

        u = edge["u"]
        v = edge["v"]
        if u not in nodes or v not in nodes:
            continue

        length_m = float(edge["length_m"])
        free_speed_mps = max(1.0, float(edge.get("free_speed_kmh", 30.0)) / 3.6)
        congestion = _scenario_congestion(edge, traffic_scenario, overrides)
        eff_speed_mps = free_speed_mps / congestion
        max_eff_speed_mps = max(max_eff_speed_mps, eff_speed_mps)

        travel_time_sec = length_m / eff_speed_mps
        free_time_sec = length_m / free_speed_mps
        weight = travel_time_sec if optimize_by == "time" else length_m

        enriched = {
            "id": eid,
            "u": u,
            "v": v,
            "name": edge.get("name", "Street"),
            "highway": edge.get("highway", "residential"),
            "length_m": round(length_m, 1),
            "travel_time_sec": round(travel_time_sec, 2),
            "free_time_sec": round(free_time_sec, 2),
            "congestion_factor": round(congestion, 2),
            "congestion_level": _congestion_level(congestion),
            "oneway": bool(edge.get("oneway", False)),
            "geometry": edge["geometry"],
        }

        adj[u].append((v, weight, enriched))
        rev_adj[v].append((u, weight, enriched))

    return {
        "nodes": nodes,
        "adj": adj,
        "rev_adj": rev_adj,
        "v_max_mps": max(max_eff_speed_mps, 30.0),
        "optimize_by": optimize_by,
    }


def road_heuristic(
    n1: str,
    n2: str,
    nodes: Dict[str, Dict[str, float]],
    v_max_mps: float,
    optimize_by: str,
) -> float:
    """Admissible and consistent geodesic Haversine heuristic (seconds or meters)."""
    if n1 == n2:
        return 0.0
    c1, c2 = nodes[n1], nodes[n2]
    dist_m = haversine_m(c1["lat"], c1["lon"], c2["lat"], c2["lon"])
    return (dist_m / v_max_mps) if optimize_by == "time" else dist_m


def find_nearest_node(city_graph: Dict[str, Any], lat: float, lon: float) -> str:
    """Snaps any geographic coordinate (lat, lon) to the nearest road intersection node."""
    best_id = ""
    best_dist = float("inf")
    for nid, coord in city_graph["nodes"].items():
        d = haversine_m(lat, lon, coord["lat"], coord["lon"])
        if d < best_dist:
            best_dist = d
            best_id = nid
    return best_id


def _reconstruct_road_edges(
    came_from: Dict[str, Tuple[str, Dict[str, Any]]],
    start: str,
    goal: str,
) -> Tuple[List[str], List[Dict[str, Any]]]:
    node_ids: List[str] = [goal]
    edges: List[Dict[str, Any]] = []
    cur = goal
    while cur != start and cur in came_from:
        parent, edge = came_from[cur]
        edges.append(edge)
        node_ids.append(parent)
        cur = parent
    node_ids.reverse()
    edges.reverse()
    return node_ids, edges


def _search_road_segment(
    wgraph: Dict[str, Any],
    start: str,
    goal: str,
    algorithm: str,
) -> Dict[str, Any]:
    """Runs one of the 9 AI search algorithms between two intersection node IDs."""
    t_start = time.perf_counter()
    nodes = wgraph["nodes"]
    adj = wgraph["adj"]
    rev_adj = wgraph["rev_adj"]
    v_max = wgraph["v_max_mps"]
    opt_by = wgraph["optimize_by"]

    if start == goal:
        return {
            "success": True,
            "message": "Origin and destination map to the same intersection.",
            "node_ids": [start],
            "edges": [],
            "explored_edges": [],
            "nodes_expanded": 1,
            "execution_time_ms": round((time.perf_counter() - t_start) * 1000, 3),
            "optimality_guarantee": "Trivial single-intersection route",
        }

    algo = algorithm.lower()
    explored_edges: List[List[List[float]]] = []
    nodes_expanded = 0
    found = False
    path_nodes: List[str] = []
    path_edges: List[Dict[str, Any]] = []
    optimality = ""

    def h_fn(u: str, v: str) -> float:
        return road_heuristic(u, v, nodes, v_max, opt_by)

    # 1, 3, 4: Weighted Best-First Search (A*, Weighted A*, Dijkstra)
    if algo in {"astar", "weighted_astar", "dijkstra"}:
        if algo == "astar":
            w = 1.0
            optimality = "Guaranteed Optimal (Traffic ETA / Distance) — Admissible Haversine geodesic heuristic."
        elif algo == "weighted_astar":
            w = 1.5
            optimality = "Bounded Sub-Optimal (w=1.5) — Faster greedy-biased A* within 1.5x optimal bound."
        else:
            w = 0.0
            optimality = "Guaranteed Optimal (Traffic ETA / Distance) — Uniform Cost radial expansion."

        tie = 0
        open_set: List[Tuple[float, int, str]] = [(h_fn(start, goal) * w, tie, start)]
        g_scores: Dict[str, float] = {start: 0.0}
        came_from: Dict[str, Tuple[str, Dict[str, Any]]] = {}
        closed: Set[str] = set()

        while open_set:
            _, _, curr = heapq.heappop(open_set)
            if curr in closed:
                continue
            closed.add(curr)
            nodes_expanded += 1
            if curr in came_from:
                explored_edges.append(came_from[curr][1]["geometry"])

            if curr == goal:
                found = True
                break

            for nbr, cost, edge in adj.get(curr, []):
                if nbr in closed:
                    continue
                tentative_g = g_scores[curr] + cost
                if tentative_g < g_scores.get(nbr, float("inf")):
                    g_scores[nbr] = tentative_g
                    came_from[nbr] = (curr, edge)
                    tie += 1
                    f_score = tentative_g + (h_fn(nbr, goal) * w if w > 0 else 0.0)
                    heapq.heappush(open_set, (f_score, tie, nbr))

        if found:
            path_nodes, path_edges = _reconstruct_road_edges(came_from, start, goal)

    # 2, 5: Bidirectional A* / Bidirectional Dijkstra
    elif algo in {"bidirectional_astar", "bidirectional_dijkstra"}:
        use_h = algo == "bidirectional_astar"
        optimality = (
            "Guaranteed Optimal (Traffic ETA / Distance) — Dual A* frontiers with consistent symmetric potential."
            if use_h
            else "Guaranteed Optimal (Traffic ETA / Distance) — Dual Uniform Cost waves meeting cleanly."
        )

        def pot_f(u: str) -> float:
            if not use_h:
                return 0.0
            return 0.5 * (h_fn(u, goal) - h_fn(start, u))

        def clean_top(heap: List[Tuple[float, int, str]], closed_set: Set[str]) -> None:
            while heap and heap[0][2] in closed_set:
                heapq.heappop(heap)

        g_f: Dict[str, float] = {start: 0.0}
        g_b: Dict[str, float] = {goal: 0.0}
        came_f: Dict[str, Tuple[str, Dict[str, Any]]] = {}
        came_b: Dict[str, Tuple[str, Dict[str, Any]]] = {}
        closed_f: Set[str] = set()
        closed_b: Set[str] = set()

        tie_f = 0
        tie_b = 0
        open_f: List[Tuple[float, int, str]] = [(pot_f(start), tie_f, start)]
        open_b: List[Tuple[float, int, str]] = [(-pot_f(goal), tie_b, goal)]

        mu = float("inf")
        meet_node: Optional[str] = None

        while open_f and open_b:
            clean_top(open_f, closed_f)
            clean_top(open_b, closed_b)
            if not open_f or not open_b:
                break

            if open_f[0][0] + open_b[0][0] >= mu - 1e-9:
                break

            if len(open_f) <= len(open_b):
                _, _, curr = heapq.heappop(open_f)
                closed_f.add(curr)
                nodes_expanded += 1
                if curr in came_f:
                    explored_edges.append(came_f[curr][1]["geometry"])

                if curr in g_b and g_f[curr] + g_b[curr] < mu:
                    mu = g_f[curr] + g_b[curr]
                    meet_node = curr

                for nbr, cost, edge in adj.get(curr, []):
                    if nbr in closed_f:
                        continue
                    tg = g_f[curr] + cost
                    if tg < g_f.get(nbr, float("inf")):
                        g_f[nbr] = tg
                        came_f[nbr] = (curr, edge)
                        tie_f += 1
                        heapq.heappush(open_f, (tg + pot_f(nbr), tie_f, nbr))
                        if nbr in g_b and tg + g_b[nbr] < mu:
                            mu = tg + g_b[nbr]
                            meet_node = nbr
            else:
                _, _, curr = heapq.heappop(open_b)
                closed_b.add(curr)
                nodes_expanded += 1
                if curr in came_b:
                    explored_edges.append(came_b[curr][1]["geometry"])

                if curr in g_f and g_f[curr] + g_b[curr] < mu:
                    mu = g_f[curr] + g_b[curr]
                    meet_node = curr

                for pred, cost, edge in rev_adj.get(curr, []):
                    if pred in closed_b:
                        continue
                    tg = g_b[curr] + cost
                    if tg < g_b.get(pred, float("inf")):
                        g_b[pred] = tg
                        came_b[pred] = (curr, edge)
                        tie_b += 1
                        heapq.heappush(open_b, (tg - pot_f(pred), tie_b, pred))
                        if pred in g_f and g_f[pred] + tg < mu:
                            mu = g_f[pred] + tg
                            meet_node = pred

        if meet_node is not None:
            found = True
            fwd_nodes, fwd_edges = _reconstruct_road_edges(came_f, start, meet_node)
            bwd_nodes: List[str] = []
            bwd_edges: List[Dict[str, Any]] = []
            cur = meet_node
            while cur != goal and cur in came_b:
                nxt, edge = came_b[cur]
                bwd_edges.append(edge)
                bwd_nodes.append(nxt)
                cur = nxt
            path_nodes = fwd_nodes + bwd_nodes
            path_edges = fwd_edges + bwd_edges

    # 6. Greedy Best-First
    elif algo == "greedy":
        optimality = "Not Guaranteed Optimal — Follows geodesic direction toward hospital regardless of heavy traffic."
        tie = 0
        open_set = [(h_fn(start, goal), tie, start)]
        visited: Set[str] = {start}
        came_from = {}

        while open_set:
            _, _, curr = heapq.heappop(open_set)
            nodes_expanded += 1
            if curr in came_from:
                explored_edges.append(came_from[curr][1]["geometry"])

            if curr == goal:
                found = True
                break

            for nbr, _, edge in adj.get(curr, []):
                if nbr not in visited:
                    visited.add(nbr)
                    came_from[nbr] = (curr, edge)
                    tie += 1
                    heapq.heappush(open_set, (h_fn(nbr, goal), tie, nbr))

        if found:
            path_nodes, path_edges = _reconstruct_road_edges(came_from, start, goal)

    # 7. Beam Search (k=35)
    elif algo == "beam":
        optimality = "Not Guaranteed Optimal / Incomplete — Memory-bounded heuristic pruning to top k=35 nodes per depth."
        beam_width = 35
        g_scores = {start: 0.0}
        visited = {start}
        came_from = {}
        beam: List[str] = [start]

        while beam and not found:
            candidates: List[Tuple[float, str]] = []
            for curr in beam:
                nodes_expanded += 1
                if curr in came_from:
                    explored_edges.append(came_from[curr][1]["geometry"])
                if curr == goal:
                    found = True
                    break

                for nbr, cost, edge in adj.get(curr, []):
                    if nbr not in visited:
                        visited.add(nbr)
                        tg = g_scores[curr] + cost
                        g_scores[nbr] = tg
                        came_from[nbr] = (curr, edge)
                        candidates.append((tg + h_fn(nbr, goal), nbr))

            if found:
                break
            candidates.sort(key=lambda item: item[0])
            beam = [nid for _, nid in candidates[:beam_width]]

        if found:
            path_nodes, path_edges = _reconstruct_road_edges(came_from, start, goal)

    # 8. Breadth-First Search (BFS)
    elif algo == "bfs":
        optimality = "Optimal in Intersection Hops Only — Minimizes turns/intersections, ignoring street length and traffic."
        queue: deque[str] = deque([start])
        visited = {start}
        came_from = {}

        while queue:
            curr = queue.popleft()
            nodes_expanded += 1
            if curr in came_from:
                explored_edges.append(came_from[curr][1]["geometry"])

            if curr == goal:
                found = True
                break

            for nbr, _, edge in adj.get(curr, []):
                if nbr not in visited:
                    visited.add(nbr)
                    came_from[nbr] = (curr, edge)
                    queue.append(nbr)

        if found:
            path_nodes, path_edges = _reconstruct_road_edges(came_from, start, goal)

    # 9. Depth-First Search (DFS)
    elif algo == "dfs":
        optimality = "Not Guaranteed Optimal — Uninformed LIFO deep exploration along arbitrary street corridors."
        stack: List[str] = [start]
        visited = {start}
        came_from = {}

        while stack:
            curr = stack.pop()
            nodes_expanded += 1
            if curr in came_from:
                explored_edges.append(came_from[curr][1]["geometry"])

            if curr == goal:
                found = True
                break

            for nbr, _, edge in reversed(adj.get(curr, [])):
                if nbr not in visited:
                    visited.add(nbr)
                    came_from[nbr] = (curr, edge)
                    stack.append(nbr)

        if found:
            path_nodes, path_edges = _reconstruct_road_edges(came_from, start, goal)

    else:
        return {
            "success": False,
            "message": f"Unknown algorithm '{algorithm}'",
            "node_ids": [],
            "edges": [],
            "explored_edges": [],
            "nodes_expanded": 0,
            "execution_time_ms": round((time.perf_counter() - t_start) * 1000, 3),
            "optimality_guarantee": "N/A",
        }

    runtime_ms = round((time.perf_counter() - t_start) * 1000, 3)

    if not found:
        return {
            "success": False,
            "message": "No drivable road path available between points (blocked by road closures or beam pruning).",
            "node_ids": [],
            "edges": [],
            "explored_edges": explored_edges,
            "nodes_expanded": nodes_expanded,
            "execution_time_ms": runtime_ms,
            "optimality_guarantee": optimality,
        }

    return {
        "success": True,
        "message": f"Route solved via {algo.upper()}.",
        "node_ids": path_nodes,
        "edges": path_edges,
        "explored_edges": explored_edges,
        "nodes_expanded": nodes_expanded,
        "execution_time_ms": runtime_ms,
        "optimality_guarantee": optimality,
    }


def _summarize_route_metrics(edges: List[Dict[str, Any]]) -> Dict[str, Any]:
    total_dist = sum(e["length_m"] for e in edges)
    total_time = sum(e["travel_time_sec"] for e in edges)
    free_time = sum(e["free_time_sec"] for e in edges)
    delay_sec = max(0.0, total_time - free_time)

    # Condense consecutive segments sharing the same street name into clean directions
    directions: List[Dict[str, Any]] = []
    for e in edges:
        if directions and directions[-1]["street"] == e["name"]:
            directions[-1]["length_m"] = round(directions[-1]["length_m"] + e["length_m"], 1)
            directions[-1]["travel_time_sec"] = round(directions[-1]["travel_time_sec"] + e["travel_time_sec"], 1)
            if e["congestion_level"] == "jam":
                directions[-1]["congestion_level"] = "jam"
            elif e["congestion_level"] == "slow" and directions[-1]["congestion_level"] == "normal":
                directions[-1]["congestion_level"] = "slow"
        else:
            directions.append({
                "street": e["name"],
                "highway": e["highway"],
                "length_m": e["length_m"],
                "travel_time_sec": e["travel_time_sec"],
                "congestion_level": e["congestion_level"],
            })

    # Flatten continuous polyline coordinates for smooth ambulance interpolation
    polyline: List[List[float]] = []
    for idx, e in enumerate(edges):
        geom = e["geometry"]
        if idx == 0:
            polyline.extend(geom)
        else:
            polyline.extend(geom[1:] if len(geom) > 1 else geom)

    return {
        "distance_m": round(total_dist, 1),
        "travel_time_sec": round(total_time, 1),
        "free_flow_time_sec": round(free_time, 1),
        "traffic_delay_sec": round(delay_sec, 1),
        "hops": len(edges),
        "directions": directions,
        "polyline": polyline,
    }


def rank_hospitals_from_node(
    city_graph: Dict[str, Any],
    wgraph: Dict[str, Any],
    from_node: str,
) -> List[Dict[str, Any]]:
    """
    Evaluates all hospitals in the city from `from_node` using traffic-aware A*
    so the app automatically picks the hospital with the fastest live-traffic ETA.
    """
    rankings: List[Dict[str, Any]] = []
    for hosp in city_graph["hospitals"]:
        res = _search_road_segment(wgraph, from_node, hosp["node_id"], "astar")
        if res["success"]:
            metrics = _summarize_route_metrics(res["edges"])
            straight_m = haversine_m(
                city_graph["nodes"][from_node]["lat"],
                city_graph["nodes"][from_node]["lon"],
                hosp["lat"],
                hosp["lon"],
            )
            rankings.append({
                "hospital_id": hosp["id"],
                "name": hosp["name"],
                "lat": hosp["lat"],
                "lon": hosp["lon"],
                "node_id": hosp["node_id"],
                "reachable": True,
                "eta_sec": metrics["travel_time_sec"],
                "distance_m": metrics["distance_m"],
                "straight_line_m": round(straight_m, 1),
                "traffic_delay_sec": metrics["traffic_delay_sec"],
            })
        else:
            rankings.append({
                "hospital_id": hosp["id"],
                "name": hosp["name"],
                "lat": hosp["lat"],
                "lon": hosp["lon"],
                "node_id": hosp["node_id"],
                "reachable": False,
                "eta_sec": None,
                "distance_m": 0.0,
                "straight_line_m": 0.0,
                "traffic_delay_sec": 0.0,
            })

    rankings.sort(key=lambda r: (0 if r["reachable"] else 1, r["eta_sec"] if r["eta_sec"] is not None else 1e12))
    return rankings


def select_best_dispatch_station(
    city_graph: Dict[str, Any],
    accident_node: str,
) -> Dict[str, Any]:
    """Automatically selects the nearest EMS dispatch station to the accident location."""
    acc_coord = city_graph["nodes"][accident_node]
    best_station = city_graph["dispatch_stations"][0]
    best_dist = float("inf")
    for st in city_graph["dispatch_stations"]:
        d = haversine_m(acc_coord["lat"], acc_coord["lon"], st["lat"], st["lon"])
        if d < best_dist:
            best_dist = d
            best_station = st
    return best_station


def _build_approach_plan(
    origin_label: str,
    accident_label: str,
    hospital_name: str,
    include_accident_waypoint: bool,
    summary: Dict[str, Any],
    straight_line_m: float,
    segments: List[Dict[str, Any]],
    algorithm: str,
    traffic_scenario: str,
) -> Dict[str, Any]:
    """
    Generates an educational situation approach brief & simulated patient response
    window assessment from real road graph route metrics.
    """
    dist_km = round(summary["distance_m"] / 1000.0, 2)
    straight_km = round(straight_line_m / 1000.0, 2)
    eta_sec = float(summary["travel_time_sec"])
    delay_sec = float(summary["traffic_delay_sec"])

    # Simulated 8-minute (480s) urban critical-care golden-window target
    target_sec = 480.0
    margin_sec = round(target_sec - eta_sec, 1)

    if eta_sec <= 300.0:
        status_code = "HIGH_WINDOW"
        status_label = "🟢 High Survival Window — Rapid Arrival (≤ 5 min)"
    elif eta_sec <= target_sec:
        status_code = "ON_TARGET"
        status_label = "🟡 Within 8-Min Target — Maintain Priority Corridor"
    else:
        status_code = "CRITICAL_DELAY"
        status_label = "🔴 Traffic Delay Exceeds 8-Min Target — Reroute / Pre-Stabilize"

    top_streets = [d["street"] for d in summary["directions"][:4]]
    corridor_str = " → ".join(top_streets) if top_streets else "local streets"

    jam_streets = [d["street"] for d in summary["directions"] if d["congestion_level"] == "jam"]
    slow_streets = [d["street"] for d in summary["directions"] if d["congestion_level"] == "slow"]

    steps: List[str] = []
    if include_accident_waypoint and len(segments) == 2:
        leg1_km = round(segments[0]["distance_m"] / 1000.0, 2)
        leg2_km = round(segments[1]["distance_m"] / 1000.0, 2)
        steps.append(
            f"1. Two-Stage Response ({dist_km:.2f} km total | {straight_km:.2f} km direct): "
            f"Reach patient/accident near {accident_label} ({leg1_km:.2f} km), stabilize, "
            f"then transport {leg2_km:.2f} km to {hospital_name} via {corridor_str}."
        )
    else:
        steps.append(
            f"1. Direct Emergency Transport ({dist_km:.2f} km road | {straight_km:.2f} km straight-line): "
            f"Proceed from {origin_label} directly to {hospital_name} via {corridor_str}."
        )

    if jam_streets:
        unique_jams = list(dict.fromkeys(jam_streets))[:2]
        steps.append(
            f"2. Congestion & Bottleneck Handling (+{round(delay_sec)}s delay in {traffic_scenario.replace('_', ' ')}): "
            f"Heavy slowdown on {', '.join(unique_jams)}. Use siren/emergency lane priority or click any jammed street on the map to force a live detour."
        )
    elif slow_streets:
        unique_slows = list(dict.fromkeys(slow_streets))[:2]
        steps.append(
            f"2. Traffic Strategy (+{round(delay_sec)}s minor delay): "
            f"Moderate congestion near {', '.join(unique_slows)}; {algorithm.upper()} selected the lowest-ETA arterial path."
        )
    else:
        steps.append(
            f"2. Traffic Strategy: Corridor is flowing smoothly across {summary['hops']} street segments with minimal delay (+{round(delay_sec)}s)."
        )

    if eta_sec <= target_sec:
        steps.append(
            f"3. Hospital Pre-Alert & Patient Care: Notify {hospital_name} ER immediately (ETA {int(eta_sec // 60)}m {int(eta_sec % 60)}s). "
            f"Arrival is {int(abs(margin_sec) // 60)}m {int(abs(margin_sec) % 60)}s ahead of the simulated 8-min critical benchmark, maximizing patient stabilization chances."
        )
    else:
        steps.append(
            f"3. Critical Delay Mitigation: ETA exceeds the simulated 8-min benchmark by {int(abs(margin_sec) // 60)}m {int(abs(margin_sec) % 60)}s. "
            f"Initiate continuous on-board life support/tele-triage with {hospital_name} ER and evaluate switching to Direct Transport or alternate less-congested nearby hospitals."
        )

    return {
        "survival_status": status_code,
        "survival_label": status_label,
        "golden_window_target_sec": target_sec,
        "time_margin_sec": margin_sec,
        "distance_km": dist_km,
        "straight_line_km": straight_km,
        "approach_steps": steps,
        "disclaimer": "Simulated academic response benchmark (not clinical/medical advice).",
    }


def solve_road_dispatch(
    city_graph: Dict[str, Any],
    accident_lat: float,
    accident_lon: float,
    origin_lat: Optional[float] = None,
    origin_lon: Optional[float] = None,
    hospital_id: Optional[str] = None,
    include_accident_waypoint: bool = True,
    algorithm: str = "astar",
    traffic_scenario: str = "rush_hour",
    optimize_by: str = "time",
    blocked_edges: Optional[List[str]] = None,
    traffic_overrides: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """
    Minimal-input smart dispatch solver:
    - Snap accident coordinate to nearest road intersection.
    - Auto-select Dispatch Station if origin not specified.
    - Auto-select Hospital with fastest live-traffic ETA if hospital_id not specified.
    - Solve Origin -> Accident -> Hospital (or Direct) with requested AI algorithm.
    """
    t_total_start = time.perf_counter()
    blocked_set = set(blocked_edges or [])
    wgraph = prepare_weighted_graph(
        city_graph,
        traffic_scenario=traffic_scenario,
        optimize_by=optimize_by,
        blocked_edges=blocked_set,
        traffic_overrides=traffic_overrides,
    )

    accident_node = find_nearest_node(city_graph, accident_lat, accident_lon)

    if origin_lat is not None and origin_lon is not None:
        origin_node = find_nearest_node(city_graph, origin_lat, origin_lon)
        origin_place = describe_node_location(city_graph, origin_node)
        origin_info = {
            "name": origin_place,
            "lat": city_graph["nodes"][origin_node]["lat"],
            "lon": city_graph["nodes"][origin_node]["lon"],
            "node_id": origin_node,
        }
    else:
        station = select_best_dispatch_station(city_graph, accident_node)
        origin_node = station["node_id"]
        origin_place = station["name"]
        origin_info = station

    accident_place = describe_node_location(city_graph, accident_node)

    eval_anchor = accident_node if include_accident_waypoint else origin_node
    hospital_rankings = rank_hospitals_from_node(city_graph, wgraph, eval_anchor)

    selected_hospital: Optional[Dict[str, Any]] = None
    if hospital_id:
        for h in city_graph["hospitals"]:
            if h["id"] == hospital_id:
                selected_hospital = h
                break
    if selected_hospital is None:
        reachable = [r for r in hospital_rankings if r["reachable"]]
        chosen_id = reachable[0]["hospital_id"] if reachable else city_graph["hospitals"][0]["id"]
        selected_hospital = next(h for h in city_graph["hospitals"] if h["id"] == chosen_id)

    goal_node = selected_hospital["node_id"]

    if include_accident_waypoint:
        leg1 = _search_road_segment(wgraph, origin_node, accident_node, algorithm)
        if not leg1["success"]:
            return {
                "success": False,
                "message": f"Cannot reach accident site: {leg1['message']}",
                "algorithm": algorithm,
                "origin": origin_info,
                "accident": {
                    "lat": city_graph["nodes"][accident_node]["lat"],
                    "lon": city_graph["nodes"][accident_node]["lon"],
                    "node_id": accident_node,
                },
                "hospital": selected_hospital,
                "hospital_rankings": hospital_rankings,
                "explored_edges": leg1["explored_edges"],
                "nodes_expanded": leg1["nodes_expanded"],
                "execution_time_ms": leg1["execution_time_ms"],
                "optimality_guarantee": leg1["optimality_guarantee"],
                "path_edges": [],
                "polyline": [],
                "directions": [],
                "distance_m": 0.0,
                "travel_time_sec": 0.0,
                "free_flow_time_sec": 0.0,
                "traffic_delay_sec": 0.0,
                "hops": 0,
            }

        leg2 = _search_road_segment(wgraph, accident_node, goal_node, algorithm)
        if not leg2["success"]:
            return {
                "success": False,
                "message": f"Cannot reach {selected_hospital['name']} from accident site: {leg2['message']}",
                "algorithm": algorithm,
                "origin": origin_info,
                "accident": {
                    "lat": city_graph["nodes"][accident_node]["lat"],
                    "lon": city_graph["nodes"][accident_node]["lon"],
                    "node_id": accident_node,
                },
                "hospital": selected_hospital,
                "hospital_rankings": hospital_rankings,
                "explored_edges": leg1["explored_edges"] + leg2["explored_edges"],
                "nodes_expanded": leg1["nodes_expanded"] + leg2["nodes_expanded"],
                "execution_time_ms": round(leg1["execution_time_ms"] + leg2["execution_time_ms"], 3),
                "optimality_guarantee": leg2["optimality_guarantee"],
                "path_edges": [],
                "polyline": [],
                "directions": [],
                "distance_m": 0.0,
                "travel_time_sec": 0.0,
                "free_flow_time_sec": 0.0,
                "traffic_delay_sec": 0.0,
                "hops": 0,
            }

        combined_edges = leg1["edges"] + leg2["edges"]
        combined_explored = leg1["explored_edges"] + leg2["explored_edges"]
        nodes_expanded = leg1["nodes_expanded"] + leg2["nodes_expanded"]
        optimality = leg1["optimality_guarantee"]
        leg1_summary = _summarize_route_metrics(leg1["edges"])
        leg2_summary = _summarize_route_metrics(leg2["edges"])
        segments = [
            {
                "segment_name": f"Leg 1: {origin_info['name']} → Accident Site",
                "distance_m": leg1_summary["distance_m"],
                "travel_time_sec": leg1_summary["travel_time_sec"],
                "hops": leg1_summary["hops"],
                "nodes_expanded": leg1["nodes_expanded"],
            },
            {
                "segment_name": f"Leg 2: Accident Site → {selected_hospital['name']}",
                "distance_m": leg2_summary["distance_m"],
                "travel_time_sec": leg2_summary["travel_time_sec"],
                "hops": leg2_summary["hops"],
                "nodes_expanded": leg2["nodes_expanded"],
            },
        ]
    else:
        leg = _search_road_segment(wgraph, origin_node, goal_node, algorithm)
        if not leg["success"]:
            return {
                "success": False,
                "message": leg["message"],
                "algorithm": algorithm,
                "origin": origin_info,
                "accident": {
                    "lat": city_graph["nodes"][accident_node]["lat"],
                    "lon": city_graph["nodes"][accident_node]["lon"],
                    "node_id": accident_node,
                },
                "hospital": selected_hospital,
                "hospital_rankings": hospital_rankings,
                "explored_edges": leg["explored_edges"],
                "nodes_expanded": leg["nodes_expanded"],
                "execution_time_ms": leg["execution_time_ms"],
                "optimality_guarantee": leg["optimality_guarantee"],
                "path_edges": [],
                "polyline": [],
                "directions": [],
                "distance_m": 0.0,
                "travel_time_sec": 0.0,
                "free_flow_time_sec": 0.0,
                "traffic_delay_sec": 0.0,
                "hops": 0,
            }

        combined_edges = leg["edges"]
        combined_explored = leg["explored_edges"]
        nodes_expanded = leg["nodes_expanded"]
        optimality = leg["optimality_guarantee"]
        direct_summary = _summarize_route_metrics(combined_edges)
        segments = [
            {
                "segment_name": f"Direct: {origin_info['name']} → {selected_hospital['name']}",
                "distance_m": direct_summary["distance_m"],
                "travel_time_sec": direct_summary["travel_time_sec"],
                "hops": direct_summary["hops"],
                "nodes_expanded": nodes_expanded,
            }
        ]

    summary = _summarize_route_metrics(combined_edges)
    total_runtime_ms = round((time.perf_counter() - t_total_start) * 1000, 3)

    straight_m = haversine_m(
        city_graph["nodes"][origin_node]["lat"],
        city_graph["nodes"][origin_node]["lon"],
        selected_hospital["lat"],
        selected_hospital["lon"],
    )
    approach_plan = _build_approach_plan(
        origin_label=origin_place,
        accident_label=accident_place,
        hospital_name=selected_hospital["name"],
        include_accident_waypoint=include_accident_waypoint,
        summary=summary,
        straight_line_m=straight_m,
        segments=segments,
        algorithm=algorithm,
        traffic_scenario=traffic_scenario,
    )

    return {
        "success": True,
        "message": f"Dispatched {origin_info['name']} → {selected_hospital['name']} via {algorithm.upper()}.",
        "algorithm": algorithm,
        "traffic_scenario": traffic_scenario,
        "optimize_by": optimize_by,
        "origin": origin_info,
        "origin_place": origin_place,
        "accident": {
            "lat": city_graph["nodes"][accident_node]["lat"],
            "lon": city_graph["nodes"][accident_node]["lon"],
            "node_id": accident_node,
            "place_name": accident_place,
        },
        "accident_place": accident_place,
        "hospital": selected_hospital,
        "hospital_rankings": hospital_rankings,
        "segments": segments,
        "path_edges": combined_edges,
        "explored_edges": combined_explored,
        "polyline": summary["polyline"],
        "directions": summary["directions"],
        "distance_m": summary["distance_m"],
        "distance_km": round(summary["distance_m"] / 1000.0, 2),
        "straight_line_m": round(straight_m, 1),
        "straight_line_km": round(straight_m / 1000.0, 2),
        "travel_time_sec": summary["travel_time_sec"],
        "free_flow_time_sec": summary["free_flow_time_sec"],
        "traffic_delay_sec": summary["traffic_delay_sec"],
        "hops": summary["hops"],
        "nodes_expanded": nodes_expanded,
        "execution_time_ms": total_runtime_ms,
        "optimality_guarantee": optimality,
        "approach_plan": approach_plan,
    }


def compare_road_algorithms(
    city_graph: Dict[str, Any],
    accident_lat: float,
    accident_lon: float,
    origin_lat: Optional[float] = None,
    origin_lon: Optional[float] = None,
    hospital_id: Optional[str] = None,
    include_accident_waypoint: bool = True,
    traffic_scenario: str = "rush_hour",
    optimize_by: str = "time",
    blocked_edges: Optional[List[str]] = None,
    traffic_overrides: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """Benchmarks all 9 AI search algorithms on the identical real-world street graph and endpoints."""
    blocked_set = set(blocked_edges or [])
    wgraph = prepare_weighted_graph(
        city_graph,
        traffic_scenario=traffic_scenario,
        optimize_by=optimize_by,
        blocked_edges=blocked_set,
        traffic_overrides=traffic_overrides,
    )

    accident_node = find_nearest_node(city_graph, accident_lat, accident_lon)
    if origin_lat is not None and origin_lon is not None:
        origin_node = find_nearest_node(city_graph, origin_lat, origin_lon)
    else:
        origin_node = select_best_dispatch_station(city_graph, accident_node)["node_id"]

    eval_anchor = accident_node if include_accident_waypoint else origin_node
    rankings = rank_hospitals_from_node(city_graph, wgraph, eval_anchor)
    selected_hospital_id = hospital_id
    if not selected_hospital_id:
        reachable = [r for r in rankings if r["reachable"]]
        selected_hospital_id = reachable[0]["hospital_id"] if reachable else city_graph["hospitals"][0]["id"]
    goal_node = next(h["node_id"] for h in city_graph["hospitals"] if h["id"] == selected_hospital_id)

    results: Dict[str, Any] = {}
    best_eta = float("inf")
    best_eta_algo = None
    best_dist = float("inf")
    best_dist_algo = None
    fewest_nodes = float("inf")
    fewest_nodes_algo = None
    fastest_ms = float("inf")
    fastest_algo = None

    for key, name in ROAD_ALGORITHMS:
        if include_accident_waypoint:
            l1 = _search_road_segment(wgraph, origin_node, accident_node, key)
            l2 = _search_road_segment(wgraph, accident_node, goal_node, key) if l1["success"] else None
            success = bool(l1["success"] and l2 and l2["success"])
            edges = (l1["edges"] + l2["edges"]) if success else []
            nodes_exp = l1["nodes_expanded"] + (l2["nodes_expanded"] if l2 else 0)
            runtime_ms = round(l1["execution_time_ms"] + (l2["execution_time_ms"] if l2 else 0.0), 3)
            guarantee = l1["optimality_guarantee"]
        else:
            l1 = _search_road_segment(wgraph, origin_node, goal_node, key)
            success = bool(l1["success"])
            edges = l1["edges"] if success else []
            nodes_exp = l1["nodes_expanded"]
            runtime_ms = l1["execution_time_ms"]
            guarantee = l1["optimality_guarantee"]

        summary = _summarize_route_metrics(edges) if success else {
            "distance_m": 0.0,
            "travel_time_sec": 0.0,
            "traffic_delay_sec": 0.0,
            "hops": 0,
            "polyline": [],
        }

        results[key] = {
            "algorithm": key,
            "algorithm_name": name,
            "success": success,
            "travel_time_sec": summary["travel_time_sec"],
            "distance_m": summary["distance_m"],
            "traffic_delay_sec": summary["traffic_delay_sec"],
            "hops": summary["hops"],
            "nodes_expanded": nodes_exp,
            "execution_time_ms": runtime_ms,
            "optimality_guarantee": guarantee,
            "path_edges": edges,
            "polyline": summary["polyline"],
        }

        if success:
            if summary["travel_time_sec"] < best_eta:
                best_eta = summary["travel_time_sec"]
                best_eta_algo = name
            if summary["distance_m"] < best_dist:
                best_dist = summary["distance_m"]
                best_dist_algo = name
            if nodes_exp < fewest_nodes:
                fewest_nodes = nodes_exp
                fewest_nodes_algo = name
            if runtime_ms < fastest_ms:
                fastest_ms = runtime_ms
                fastest_algo = name

    if best_eta_algo:
        summary_text = (
            f"Fastest ETA: {best_eta_algo} ({best_eta:.1f}s). "
            f"Shortest distance: {best_dist_algo} ({best_dist:.0f}m). "
            f"Fewest intersections expanded: {fewest_nodes_algo} ({fewest_nodes}). "
            f"Fastest compute: {fastest_algo} ({fastest_ms:.2f} ms)."
        )
    else:
        summary_text = "No reachable route found under current road closures."

    return {
        "success": True,
        "city_id": city_graph["id"],
        "traffic_scenario": traffic_scenario,
        "optimize_by": optimize_by,
        "results": results,
        "best_eta_algorithm": best_eta_algo,
        "best_distance_algorithm": best_dist_algo,
        "fewest_expanded_algorithm": fewest_nodes_algo,
        "fastest_algorithm": fastest_algo,
        "comparison_summary": summary_text,
    }


def replan_road_dispatch(
    city_graph: Dict[str, Any],
    current_lat: float,
    current_lon: float,
    hospital_id: str,
    accident_lat: Optional[float] = None,
    accident_lon: Optional[float] = None,
    waypoint_reached: bool = True,
    algorithm: str = "astar",
    traffic_scenario: str = "rush_hour",
    optimize_by: str = "time",
    blocked_edges: Optional[List[str]] = None,
    new_blocked_edge: Optional[str] = None,
    traffic_overrides: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """
    Dynamic in-flight road replanning from the ambulance's current GPS position.
    Applies any newly blocked street segment and preserves an unvisited accident waypoint.
    """
    updated_blocked = list(blocked_edges or [])
    if new_blocked_edge and new_blocked_edge not in updated_blocked:
        updated_blocked.append(new_blocked_edge)

    use_waypoint = (not waypoint_reached) and (accident_lat is not None) and (accident_lon is not None)
    acc_lat = accident_lat if accident_lat is not None else current_lat
    acc_lon = accident_lon if accident_lon is not None else current_lon

    result = solve_road_dispatch(
        city_graph=city_graph,
        accident_lat=acc_lat,
        accident_lon=acc_lon,
        origin_lat=current_lat,
        origin_lon=current_lon,
        hospital_id=hospital_id,
        include_accident_waypoint=use_waypoint,
        algorithm=algorithm,
        traffic_scenario=traffic_scenario,
        optimize_by=optimize_by,
        blocked_edges=updated_blocked,
        traffic_overrides=traffic_overrides,
    )
    result["blocked_edges"] = updated_blocked
    return result
