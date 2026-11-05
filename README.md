# Dynamic Emergency Ambulance & Medical Warehouse Robot Path Planner

> **AI Mini-Capstone Project**  
> An educational web application demonstrating informed and uninformed artificial intelligence search on an interactive 25×25 weighted 2D lattice. Built with **Python FastAPI** and **HTML5 Canvas** without any external pathfinding libraries.

---

## 🚀 Quick Start & Launch Commands

### Prerequisites
- Python 3.10+ (Tested on Python 3.14)
- Web browser (Chrome, Firefox, Edge, Safari)

### 1. Install Dependencies
```bash
pip install -r requirements.txt
```

### 2. Run the Automated Test Suite
Verify that all 17 unit and API integration tests pass:
```bash
python -m pytest tests
```

### 3. Start the Web Server
Launch the application with Uvicorn:
```bash
python -m uvicorn app:app --host 127.0.0.1 --port 8000 --reload
```
Once started, open your web browser and navigate to:
👉 **[http://127.0.0.1:8000](http://127.0.0.1:8000)**

---

## 📋 Architectural Overview

The project is structured into modular Python backend services and a vanilla JavaScript / HTML5 Canvas frontend served directly from the single FastAPI instance:

```
.
├── app.py              # FastAPI endpoints, static hosting, request validation, CORS
├── models.py           # Pydantic schemas (Point, SolveRequest, ReplanRequest, CompareRequest, etc.)
├── search_engine.py    # A*, Dijkstra, Greedy Best-First, and BFS algorithms from scratch
├── presets.py          # 4 scenario presets (Urban, Warehouse, Maze, Seeded Random)
├── requirements.txt    # Production dependencies
├── README.md           # Project documentation and mathematical formulations
├── static/
│   ├── index.html      # Responsive dashboard UI, HUD overlays, modals, and palettes
│   ├── styles.css      # Dark-mode command-center CSS (Ambulance & Warehouse themes)
│   └── script.js       # Interactive canvas engine, animation loop, replanning, charts
└── tests/
    ├── __init__.py
    ├── test_search.py  # Unit tests for heuristics, corner-cutting, weights, waypoints
    └── test_api.py     # End-to-end FastAPI endpoint integration tests
```

---

## 🧠 Search Engine & Mathematical Formulations

All algorithms operate directly on a 25×25 weighted grid where cells represent traversal friction:
- `-1.0`: Impassable wall / building / structural pillar
- `1.0`: Base clear road / open aisle / traffic signal
- `3.0`: Moderate traffic / narrow slow zone
- `5.0`: Busy worker corridor (Warehouse mode)
- `7.0`: Heavy traffic congestion bottleneck (Ambulance mode)

### 1. Traffic-Aware A* (Informed Search)
- **Evaluation Function:**  
  $$f(n) = g(n) + h(n)$$  
  where $g(n)$ is the exact cumulative cost to reach node $n$ (sum of cell entry costs), and $h(n)$ is the admissible heuristic distance to the target.
- **Optimality:** Guaranteed optimal traversal cost when $h(n)$ is admissible ($h(n) \le h^*(n)$) and consistent.
- **Movement Costs:** Orthogonal step cost $= 1.0 \times \text{cell\_cost}$; Diagonal step cost $= \sqrt{2} \times \text{cell\_cost}$.

### 2. Dijkstra / Uniform Cost Search (Uninformed Search)
- **Evaluation Function:**  
  $$f(n) = g(n)$$  
  (Equivalent to A* with $h(n) = 0$).
- **Queue Strategy:** Min-priority queue ordered strictly by cumulative path cost.
- **Optimality:** Guaranteed optimal traversal cost for non-negative weights; expands nodes in concentric cost contours.

### 3. Greedy Best-First Search (Informed Search)
- **Evaluation Function:**  
  $$f(n) = h(n)$$
- **Queue Strategy:** Min-priority queue ordered solely by estimated distance to goal.
- **Optimality:** **Not guaranteed optimal**. Rushes directly toward target; frequently falls into dead-end cul-de-sacs or traverses high-cost heavy traffic zones.

### 4. Breadth-First Search (BFS) (Uninformed Search)
- **Queue Strategy:** First-In, First-Out (FIFO) queue via `collections.deque`.
- **Optimality:** Optimal in **step count (hops)** only. Explores level-by-level but ignores weighted terrain, resulting in significantly higher travel costs on weighted grids.

---

## 📐 Heuristics & Movement Topologies

The engine supports switching between 4-direction and 8-direction movement:

### 4-Direction Movement (Manhattan Distance)
$$\Delta r = |r_1 - r_2|, \quad \Delta c = |c_1 - c_2|$$
$$h(n) = (\Delta r + \Delta c) \times \min(\text{cost}) = \Delta r + \Delta c$$

### 8-Direction Movement (Octile Distance)
Diagonal transitions are allowed with an exact Euclidean factor of $\sqrt{2} \approx 1.4142$:
$$h(n) = \max(\Delta r, \Delta c) + (\sqrt{2} - 1) \min(\Delta r, \Delta c)$$
Because minimum orthogonal cost is $1.0$ and minimum diagonal cost is $\sqrt{2}$, Octile distance is strictly admissible and consistent.

### 🚫 Diagonal Corner-Cutting Prevention Rule
When moving diagonally from $(r, c)$ to $(r + \Delta r, c + \Delta c)$, the engine checks the two adjacent orthogonal cells:
$$\text{grid}[r + \Delta r][c] \quad \text{and} \quad \text{grid}[r][c + \Delta c]$$
If **either** orthogonal neighbor is blocked (`-1`), the diagonal transition is rejected. This prevents the agent from teleporting through corner junctions between walls.

---

## 🚑 Two Simulation Modes

Toggle between modes via the top navigation bar:

| Feature | 🚑 Ambulance Dispatch Mode | 🤖 Medical Warehouse Robot Mode |
|---|---|---|
| **Origin (Start)** | 🚑 Dispatch Station | 🔌 Charging Dock |
| **Waypoint** | 📍 Accident Site | 📦 Medicine/Blood Rack |
| **Destination (Goal)** | 🏥 Emergency Hospital | 🩺 Emergency Triage Bay |
| **Terrain Level 1** | Clear Road (Cost 1) | Open Aisle (Cost 1) |
| **Terrain Level 2** | Moderate Traffic (Cost 3) | Narrow / Slow Zone (Cost 3) |
| **Terrain Level 3** | Heavy Congestion (Cost 7) | Busy Worker Corridor (Cost 5) |
| **Impassable** | Buildings & Roadblocks ($\infty$) | Storage Racks & Pillars ($\infty$) |
| **Signals** | 🚦 Green Corridor Intersections | N/A |
| **Dynamic Hazard** | 💥 Collision / Sudden Roadblock | 🛑 Stopped Forklift / Spill |

---

## ⚡ Dynamic Obstacle Re-planning

The application simulates real-time replanning when an obstacle unexpectedly blocks the route:
1. **In-Flight Spawning:** While the agent is traveling, click **"💥 Spawn Obstacle on Route"** or select the **Hazard Tool** to place an obstacle on the canvas.
2. **Intersection Check:** The client detects if the remaining route intersects the new obstacle.
3. **Instant API Call (`POST /api/replan`):**
   - Dispatches the agent's exact current grid position $(r_{\text{curr}}, c_{\text{curr}})$.
   - If the waypoint has not been reached yet, re-routes $(r_{\text{curr}}, c_{\text{curr}}) \to \text{Waypoint} \to \text{Goal}$.
   - If the waypoint was already visited, re-routes $(r_{\text{curr}}, c_{\text{curr}}) \to \text{Goal}$.
   - Guards prevent placing hazards directly on top of the moving agent or the destination.
4. **Seamless Transit:** If an alternate route exists, the path updates seamlessly and the agent resumes travel. If all paths are obstructed, an alert banner displays **"⚠️ Route Obstructed"** and the agent halts safely.

---

## 📊 Benchmark Comparison Dashboard

Clicking **"📊 Compare All Algorithms"** executes A*, Dijkstra, Greedy Best-First, and BFS concurrently on the exact current grid state and parameters via `POST /api/compare`:
- **Winner Badges:** Automatically identifies the algorithms with lowest cost, fewest expanded nodes, shortest step count, and fastest runtime.
- **Comparison Table:** Full breakdown of Total Cost, Steps, Nodes Expanded, Execution Time (ms), and formal Optimality Guarantee.
- **Interactive Route Inspection:** Click **"View Route"** beside any algorithm to render its specific path on the canvas.
- **Custom Canvas Bar Charts:** Crisp, high-DPI bar charts visually comparing all 4 algorithms across Cost, Nodes Expanded, Steps, and Execution Time.
- **Educational Trade-off Analysis:** Automated explanation highlighting why Greedy takes sub-optimal detours and why BFS ignores high-cost traffic.

---

## 🎮 Grid Presets & Interactive Painting Tools

### Included Presets
1. **Urban Rush-Hour:** City blocks, arterial highways, traffic signals, and severe bottlenecks.
2. **Medical Warehouse:** Automated storage racks, cross-aisles, charging stations, and busy picking corridors.
3. **Maze Labyrinth:** Complex winding corridors with cul-de-sacs designed to expose heuristic local minima.
4. **Random Weighted Grid:** Procedural 25×25 grid generated via reproducible pseudo-random integer seed.

### Drawing Palette
- **Endpoints:** Set Start, Waypoint, or Goal locations (guards prevent placing on obstacles).
- **Terrain Brushes:** Roadblock / Wall (-1), Clear (1), Moderate (3), Heavy (7 / 5), Traffic Signal (1).
- **Eraser:** Resets any cell back to clear (1).
- **Dynamic Hazard Tool:** Click anywhere on the canvas to drop an obstacle during animation.
- **Playback Controls:** Run, Pause, Step Forward, Reset Agent, Speed Slider (1x to 10x), and Instant Mode.

---

## 📡 REST API Reference

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/health` | Health status, server uptime, supported algorithms |
| `GET` | `/api/presets` | List of scenario presets |
| `GET` | `/api/presets/{id}` | Detailed preset grid layout and target coordinates |
| `POST` | `/api/solve` | Execute pathfinding search for specified endpoints and algorithm |
| `POST` | `/api/replan` | In-flight dynamic obstacle replanning from agent position |
| `POST` | `/api/compare` | Concurrently benchmark all 4 algorithms on identical grid |

---

## 🧪 Testing & Verification

Run the comprehensive pytest suite:
```bash
python -m pytest tests -v
```

### Test Coverage Highlights
- ✅ **`test_heuristic_admissibility`**: Validates Manhattan and Octile heuristics admissibility and consistency.
- ✅ **`test_diagonal_corner_cutting_prevention`**: Ensures agents cannot pass diagonally between orthogonal walls.
- ✅ **`test_four_algorithms_on_simple_grid`**: Confirms A*, Dijkstra, Greedy, and BFS discover valid routes.
- ✅ **`test_weighted_terrain_behavior`**: Proves A* and Dijkstra find lower-cost detours while BFS minimizes steps through expensive traffic.
- ✅ **`test_waypoint_chaining`**: Verifies multi-segment routing ($S \to W \to G$) without duplicate waypoint nodes.
- ✅ **`test_unreachable_target`**: Verifies clean failure handling when endpoints are completely enclosed.
- ✅ **`test_replan_endpoint_with_dynamic_obstacle`**: Verifies route rerouting around dynamic obstacles.
- ✅ **`test_replan_rejects_obstacle_on_agent`**: Validates 400 Bad Request if obstacle is dropped on moving agent.
- ✅ **`test_solve_with_traffic_signals_delay_estimate`**: Verifies signal encounter count and estimated delay savings.
- ✅ **`test_compare_endpoint`**: Verifies all 4 algorithms run concurrently on identical setups.

---

## ⚠️ Academic Assumptions & Limitations

1. **Simulation Scope:** This application is an educational pathfinding simulation designed for an AI Mini-Capstone project, not a physical emergency dispatch, autonomous vehicle controller, or industrial robot fleet manager.
2. **Signal Delay Model:** Traffic signals and green-corridor savings (15 seconds per signal) are simulated heuristic assumptions to illustrate intelligent infrastructure integration, not physical empirical measurements.
3. **Grid Discretization:** Space is discretized into 25×25 discrete uniform grid cells; continuous kinematic dynamics (turning radiuses, acceleration profiles) are simplified to discrete lattice transitions.
