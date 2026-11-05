"""
Presets for the Dynamic Emergency Ambulance & Medical Warehouse Robot Path Planner.
Includes:
1. Urban Rush-Hour (Ambulance Mode)
2. Medical Warehouse (Warehouse Mode)
3. Maze (Complex labyrinth testing search algorithms and heuristics)
4. Random Weighted Grid (Deterministic and reproducible via integer seed)
"""

import random
from typing import Dict, Any, List, Tuple


def create_empty_grid(size: int = 25, default_cost: float = 1.0) -> List[List[float]]:
    """Creates a 25x25 grid filled with default_cost."""
    return [[default_cost for _ in range(size)] for _ in range(size)]


def get_urban_rush_hour_preset() -> Dict[str, Any]:
    """
    Urban Rush-Hour:
    - Mode: Ambulance
    - Start: Dispatch Station (2, 2)
    - Waypoint: Accident Site (12, 12)
    - Goal: Emergency Hospital (22, 22)
    - Features: City blocks (-1), heavy traffic congestion (7), moderate traffic (3),
      express avenues (1), traffic signals (1).
    """
    grid = create_empty_grid(25, 1.0)
    signals: List[Tuple[int, int]] = []

    # City blocks (impassable buildings)
    blocks = [
        # Northwest quadrant
        (4, 8, 4, 8), (4, 8, 10, 14), (4, 8, 16, 20),
        # Mid quadrant
        (10, 14, 4, 8), (10, 14, 16, 20),
        # Southwest quadrant
        (16, 20, 4, 8), (16, 20, 10, 14), (16, 20, 16, 20),
    ]

    for r_start, r_end, c_start, c_end in blocks:
        for r in range(r_start, r_end + 1):
            for c in range(c_start, c_end + 1):
                grid[r][c] = -1.0  # Impassable building

    # Specific construction roadblocks
    roadblocks = [
        (3, 11), (3, 12), (3, 13),  # North artery partial block
        (15, 12), (15, 13),          # Central detour block
        (9, 2), (9, 3),              # West side barrier
        (21, 15), (21, 16),          # South approach divider
    ]
    for r, c in roadblocks:
        grid[r][c] = -1.0

    # Heavy traffic congestion zones (cost 7)
    # Typically along direct corridors forcing A* to find optimal alternate roads
    heavy_traffic = [
        # Downtown congestion strip
        (9, 9), (9, 10), (9, 11), (9, 12), (9, 13), (9, 14), (9, 15),
        (11, 9), (11, 10), (11, 11), (11, 13), (11, 14), (11, 15),
        (13, 9), (13, 10), (13, 11), (13, 13), (13, 14), (13, 15),
        # Bottleneck around south boulevard
        (18, 9), (18, 10), (18, 11), (18, 12), (18, 13), (18, 14),
        (19, 12), (20, 12)
    ]
    for r, c in heavy_traffic:
        if grid[r][c] != -1.0:
            grid[r][c] = 7.0

    # Moderate traffic zones (cost 3)
    moderate_traffic = [
        # Cross streets
        (2, 6), (2, 7), (2, 8), (2, 14), (2, 15),
        (6, 2), (7, 2), (8, 2), (12, 2), (13, 2), (14, 2),
        (22, 6), (22, 7), (22, 8), (22, 13), (22, 14),
        (6, 22), (7, 22), (8, 22), (13, 22), (14, 22),
        (15, 6), (15, 7), (15, 8), (15, 17), (15, 18), (15, 19),
        (7, 12), (8, 12), (16, 12), (17, 12)
    ]
    for r, c in moderate_traffic:
        if grid[r][c] != -1.0 and grid[r][c] != 7.0:
            grid[r][c] = 3.0

    # Key arterial intersections with Traffic Signals (visual green corridor indicators)
    signal_locations = [
        (2, 9), (2, 15), (9, 2), (9, 9), (9, 15), (9, 21),
        (12, 9), (12, 15), (15, 9), (15, 15), (21, 9), (21, 15), (22, 9)
    ]
    for r, c in signal_locations:
        if grid[r][c] != -1.0:
            grid[r][c] = 1.0  # Normal clear cost, marked as signal
            signals.append((r, c))

    # Protect key endpoints
    endpoints = [(2, 2), (12, 12), (22, 22)]
    for r, c in endpoints:
        grid[r][c] = 1.0

    return {
        "id": "urban_rush_hour",
        "name": "Urban Rush-Hour",
        "mode": "ambulance",
        "start": {"r": 2, "c": 2},
        "waypoint": {"r": 12, "c": 12},
        "goal": {"r": 22, "c": 22},
        "grid": grid,
        "signals": [{"r": r, "c": c} for r, c in signals],
        "description": "Dense metropolitan network featuring high-rise city blocks, severe bottleneck traffic, arterial express avenues, and synchronized green corridor intersections."
    }


def get_medical_warehouse_preset() -> Dict[str, Any]:
    """
    Medical Warehouse:
    - Mode: Warehouse
    - Start: Charging Dock (1, 1)
    - Waypoint: Medicine/Blood Rack (12, 18)
    - Goal: Emergency Triage Bay (23, 23)
    - Features: Storage racks (-1), busy worker corridors (5), narrow slow zones (3),
      open forklift aisles (1).
    """
    grid = create_empty_grid(25, 1.0)

    # Automated storage racks (vertical shelving units)
    # Rack aisles with cross passages
    rack_cols = [4, 5, 8, 9, 12, 13, 16, 17, 20, 21]
    for c in rack_cols:
        for r in range(2, 23):
            # Leave cross-aisles open at rows 7, 12, 17
            if r not in (7, 12, 17):
                grid[r][c] = -1.0

    # Structural pillars / utility risers
    pillars = [(7, 2), (7, 23), (17, 2), (17, 23)]
    for r, c in pillars:
        grid[r][c] = -1.0

    # Busy worker corridors & picking zones (cost 5)
    busy_zones = [
        # Cross aisle 12 (central picking zone)
        (12, 2), (12, 3), (12, 6), (12, 7), (12, 10), (12, 11), (12, 14), (12, 15),
        # Perimeter sorting line
        (1, 10), (1, 11), (1, 12), (1, 13), (1, 14),
        (23, 10), (23, 11), (23, 12), (23, 13), (23, 14),
        (10, 23), (11, 23), (13, 23), (14, 23)
    ]
    for r, c in busy_zones:
        if grid[r][c] != -1.0:
            grid[r][c] = 5.0

    # Narrow / speed-restricted zones (cost 3)
    narrow_zones = [
        (7, 3), (7, 6), (7, 7), (7, 10), (7, 11), (7, 14), (7, 15), (7, 18), (7, 19),
        (17, 3), (17, 6), (17, 7), (17, 10), (17, 11), (17, 14), (17, 15), (17, 18), (17, 19),
        (2, 1), (3, 1), (4, 1), (5, 1), (6, 1),
        (18, 23), (19, 23), (20, 23), (21, 23), (22, 23)
    ]
    for r, c in narrow_zones:
        if grid[r][c] != -1.0 and grid[r][c] != 5.0:
            grid[r][c] = 3.0

    # Clear target endpoints
    grid[1][1] = 1.0     # Charging Dock
    grid[12][18] = 1.0   # Medicine/Blood Rack
    grid[23][23] = 1.0   # Emergency Triage Bay

    return {
        "id": "medical_warehouse",
        "name": "Medical Warehouse",
        "mode": "warehouse",
        "start": {"r": 1, "c": 1},
        "waypoint": {"r": 12, "c": 18},
        "goal": {"r": 23, "c": 23},
        "grid": grid,
        "signals": [],
        "description": "Automated clinical fulfillment facility with high-density storage racks, busy human picking corridors, speed-restricted transfer aisles, and robot charging stations."
    }


def get_maze_preset() -> Dict[str, Any]:
    """
    Maze:
    - Mode: Works for both Ambulance and Warehouse
    - Start: (1, 1)
    - Waypoint: (12, 12)
    - Goal: (23, 23)
    - Features: Winding corridors, intentional dead-ends, challenging heuristics to showcase
      Greedy Best-First traps vs A* and Dijkstra robustness.
    """
    grid = create_empty_grid(25, 1.0)

    # Perimeter walls
    for c in range(25):
        grid[0][c] = -1.0
        grid[24][c] = -1.0
    for r in range(25):
        grid[r][0] = -1.0
        grid[r][24] = -1.0

    # Internal maze wall segments
    # Horizontal walls with gaps
    for c in range(2, 22):
        if c not in (6, 18):
            grid[3][c] = -1.0
        if c not in (4, 14):
            grid[6][c] = -1.0
        if c not in (10, 20):
            grid[9][c] = -1.0
        if c not in (6, 16):
            grid[15][c] = -1.0
        if c not in (4, 12):
            grid[18][c] = -1.0
        if c not in (8, 20):
            grid[21][c] = -1.0

    # Vertical dividing walls
    for r in range(4, 21):
        if r not in (7, 12, 17):
            grid[r][8] = -1.0
            grid[r][16] = -1.0

    # Obstacle traps in central area
    traps = [
        (11, 11), (11, 12), (11, 13),
        (13, 11), (13, 13)
    ]
    for r, c in traps:
        grid[r][c] = -1.0

    # Add diverse terrain costs in corridors
    for r in range(1, 24):
        for c in range(1, 24):
            if grid[r][c] != -1.0:
                if (r + c) % 7 == 0:
                    grid[r][c] = 3.0
                elif (r * c) % 19 == 0:
                    grid[r][c] = 5.0

    # Ensure start, waypoint, and goal are clear
    grid[1][1] = 1.0
    grid[12][12] = 1.0
    grid[23][23] = 1.0

    # Clear pathways adjacent to start, waypoint, goal
    grid[1][2] = 1.0
    grid[2][1] = 1.0
    grid[12][11] = 1.0
    grid[12][13] = 1.0
    grid[23][22] = 1.0
    grid[22][23] = 1.0

    return {
        "id": "maze",
        "name": "Maze Labyrinth",
        "mode": "ambulance",
        "start": {"r": 1, "c": 1},
        "waypoint": {"r": 12, "c": 12},
        "goal": {"r": 23, "c": 23},
        "grid": grid,
        "signals": [],
        "description": "Multi-corridor labyrinth with strategic wall barriers and dead-end cul-de-sacs designed to expose Greedy Best-First heuristic failure modes."
    }


def generate_random_grid(
    seed: int,
    mode: str = "ambulance",
    obstacle_density: float = 0.20
) -> Dict[str, Any]:
    """
    Generates a reproducible 25x25 grid using a seeded pseudo-random number generator.
    Guarantees that start (2,2), waypoint (12,12), and goal (22,22) plus their immediate
    surroundings remain unblocked.
    """
    rng = random.Random(seed)
    grid = create_empty_grid(25, 1.0)
    signals: List[Tuple[int, int]] = []

    start = (2, 2)
    waypoint = (12, 12)
    goal = (22, 22)

    protected_cells: Set[Tuple[int, int]] = set()
    for center in (start, waypoint, goal):
        cr, cc = center
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                nr, nc = cr + dr, cc + dc
                if 0 <= nr < 25 and 0 <= nc < 25:
                    protected_cells.add((nr, nc))

    heavy_cost = 7.0 if mode == "ambulance" else 5.0

    for r in range(25):
        for c in range(25):
            if (r, c) in protected_cells:
                grid[r][c] = 1.0
                continue

            roll = rng.random()
            if roll < obstacle_density:
                grid[r][c] = -1.0  # Obstacle
            elif roll < obstacle_density + 0.15:
                grid[r][c] = heavy_cost  # Heavy traffic / Busy corridor
            elif roll < obstacle_density + 0.35:
                grid[r][c] = 3.0         # Moderate traffic / Narrow aisle
            elif mode == "ambulance" and roll < obstacle_density + 0.40:
                grid[r][c] = 1.0         # Traffic signal
                signals.append((r, c))
            else:
                grid[r][c] = 1.0         # Clear / Open

    return {
        "id": "random_weighted",
        "name": f"Random Weighted (Seed: {seed})",
        "seed": seed,
        "mode": mode,
        "start": {"r": start[0], "c": start[1]},
        "waypoint": {"r": waypoint[0], "c": waypoint[1]},
        "goal": {"r": goal[0], "c": goal[1]},
        "grid": grid,
        "signals": [{"r": r, "c": c} for r, c in signals],
        "description": f"Procedurally generated reproducible terrain using seed {seed} with {int(obstacle_density * 100)}% obstacle density and weighted friction zones."
    }
