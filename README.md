# 108 Multi-Role Ambulance Dispatch & AI Dynamic Path Planner

> **Complete Real-Time Emergency Software System + AI Pathfinding Capstone**  
> Built on **Python FastAPI**, **WebSockets (`/ws/live`)**, **SQLite (`data/dispatch_system.db`)**, **OpenStreetMap + Leaflet**, and **HTML5 Canvas**. Combines a full **6-role 108 Ambulance Dispatch, Family Tracking, Pre-Arrival Hospital ER & Traffic Police Green-Corridor platform** with the **9 custom AI search algorithm Real City Map Lab** and **25×25 Weighted 2D Grid Simulator**.

---

## 🚨 Multi-Role 108 System Capabilities

The default **🚨 108 Live System** workspace implements an end-to-end 108 emergency dispatch workflow across 6 synchronized roles (supporting shareable multi-tab URLs with real-time WebSocket updates):

1. **🚨 Caller 108 Request (`?role=caller`)**: Captures emergency location via browser GPS, map click, or street/landmark geocoding along with patient triage info (name, age, gender, emergency type, severity, consciousness, breathing, blood group, symptoms). Atomically assigns the **nearest `FREE` ambulance** in the fleet by live road ETA so concurrent requests never double-book.
2. **👨‍👩‍👧 Family Live Tracker (`?role=family&incident=TRK-...`)**: Shareable tracking URL showing live ambulance GPS marker moving along street geometry, countdown ETA, driver contact info, hospital readiness, and Traffic Police green-corridor status.
3. **🏥 Hospital ER Pre-Arrival Console (`?role=hospital`)**: Receives the patient's clinical triage packet and live-streaming EMT vitals (`BP`, `Pulse`, `SpO₂`) *before arrival*, with instant **Confirm ER Bed**, **ICU Ready**, and **Divert to Next Fastest Hospital** controls.
4. **🚑 Ambulance Driver / EMT (`?role=driver`)**: Streams live GPS telemetry (`Auto-Drive` simulator or single-step GPS), advances mission milestones (`En Route` → `At Scene` → `Patient Picked Up` → `Arrived Hospital` → `Complete & Mark FREE`), reports roadblocks, and pushes updated patient vitals to the ER.
5. **🚓 Traffic Police Green-Corridor Console (`?role=police`)**: Receives corridor clearance alerts listing congested intersections along the ambulance's active route; clearing the green corridor applies a green-wave speed boost and recalculates live ETAs across all connected clients.
6. **🎛️ Fleet Control Center (`?role=fleet`)**: Manages all 5 city ambulances (`FREE` vs busy states), monitors all active/completed requests, launches side-by-side multi-role browser tabs, and resets demo fleet states cleanly.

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
Verify that all 34 unit, WebSocket, and API integration tests pass:
```bash
python -m pytest tests -v
```

### 3. Start the Web Server
Launch the application with Uvicorn:
```bash
python -m uvicorn app:app --host 127.0.0.1 --port 8000 --reload
```
Once started, open your web browser and navigate to:
👉 **[http://127.0.0.1:8000](http://127.0.0.1:8000)**  
*(Quick links: `/?role=family`, `/?role=hospital`, `/?role=police`, `/?role=driver`, `/?view=road` for AI Road Lab, `/?view=grid` for 25×25 Grid)*

---

## 📋 Architectural Overview

The project is structured into modular Python backend services and a vanilla JavaScript / Leaflet / HTML5 Canvas frontend served from a single FastAPI + WebSocket server:

```
.
├── app.py              # FastAPI REST endpoints + /ws/live WebSocket hub + static hosting
├── database.py         # SQLite persistence & IMMEDIATE atomic ambulance claim locking
├── dispatch_service.py # Multi-role 108 dispatch orchestration, vitals, hospital divert, police corridor
├── models.py           # Pydantic schemas for 108 dispatch, Real City Map, and 2D grid APIs
├── search_engine.py    # 9 custom AI algorithms on 25x25 weighted grids
├── road_data.py        # OpenStreetMap / Nominatim loader & strongly-connected road graph builder
├── road_engine.py      # 9 custom AI algorithms + smart hospital ranking on real OSM street graphs
├── presets.py          # 4 grid presets (Urban, Warehouse, Maze, Seeded Random)
├── data/cities/        # Cached real-world OSM city networks (Bengaluru, NYC, London)
├── requirements.txt    # Production dependencies
├── README.md           # Project documentation and mathematical formulations
├── static/
│   ├── index.html      # 3-Workspace UI (108 Multi-Role + Real City Map + 25x25 Grid)
│   ├── styles.css      # Dark-mode command-center CSS
│   ├── dispatch_108.js # 6-role 108 client engine, live /ws/live sync, GPS auto-drive
│   ├── road_map.js     # Leaflet AI Road Lab, 1-tap dispatch, dynamic road closures
│   ├── script.js       # 25x25 Canvas engine, multi-algorithm charts, workspace switcher
│   └── vendor/leaflet/ # Bundled Leaflet CSS & JS for reliable offline/local rendering
└── tests/
    ├── __init__.py
    ├── test_108_multirole.py       # Atomic dispatch, telemetry, vitals, ER divert, police, WebSockets
    ├── test_search.py              # Grid heuristics, corner-cutting, weights, waypoints
    ├── test_api.py                 # Grid FastAPI integration tests
    ├── test_e2e_verification.py    # End-to-end static/preset/solve verification
    └── test_road_and_algorithms.py # All 9 algorithms + bidirectional optimality + OSM road APIs
```

---

## 🗺️ Option B: Real-World City Road Map & Minimal-Input Smart Dispatch

The default workspace renders genuine OpenStreetMap road networks (with cached districts for **Bengaluru Indiranagar**, **New York Midtown East**, and **London Westminster**, plus a live **OpenStreetMap / Nominatim** area fetcher):

- **1-Tap Minimal-Input Flow:** Click anywhere on the street map to drop the Emergency Pin 📍.
  - **Origin (`🚑`):** Automatically snaps to the nearest EMS dispatch station (or uses browser GPS / custom override).
  - **Destination (`🏥`):** Evaluates traffic-aware ETAs to all nearby hospitals and automatically selects the fastest reachable hospital—showing ranked candidates so you can see how traffic affects hospital choice.
- **Traffic-Aware Routing & Dynamic Road Closures:** Streets display traffic congestion (`Smooth`, `Moderate`, `Heavy Jam`). Clicking any street (or pressing **"🚧 Drop Roadblock Ahead on Route"**) closes that road and calls `POST /api/road/replan` from the ambulance's live coordinate.

---

## 🧠 Search Engine & Mathematical Formulations (9 Algorithms)

Both the 25×25 grid engine (`search_engine.py`) and the real-road graph engine (`road_engine.py`) implement **9 AI search algorithms from scratch**:

1. **Traffic-Aware A\*** (`astar`): $f(n) = g(n) + h(n)$ with admissible/consistent heuristic (Manhattan/Octile on grid; Geodesic Haversine travel-time on street graph). Guaranteed optimal.
2. **Bidirectional A\*** (`bidirectional_astar`): Simultaneous forward and backward A\* waves using consistent symmetric potential $p_f(v) = \frac{h_f(v) - h_b(v)}{2}$. Guaranteed optimal with significantly fewer explored nodes.
3. **Weighted A\*** (`weighted_astar`, $w=1.5$): $f(n) = g(n) + 1.5 \cdot h(n)$. Bounded sub-optimal ($\le 1.5 \times C^*$) for faster directed search.
4. **Dijkstra / UCS** (`dijkstra`): $f(n) = g(n)$. Uninformed optimal baseline.
5. **Bidirectional Dijkstra** (`bidirectional_dijkstra`): Simultaneous forward/backward UCS stopping cleanly at $\text{top}_f + \text{top}_b \ge \mu$. Guaranteed optimal.
6. **Greedy Best-First Search** (`greedy`): $f(n) = h(n)$. Fast heuristic-only search; not optimal in congested zones.
7. **Beam Search** (`beam`): Memory-bounded heuristic search pruning each layer to top-$k$ candidates ($k=20$ on grid, $k=35$ on road graph). Not optimal / incomplete.
8. **Breadth-First Search** (`bfs`): FIFO queue minimizing hops/intersections; ignores terrain weights and road speeds.
9. **Depth-First Search** (`dfs`): LIFO stack exploring deeply first; uninformed non-optimal baseline.

All algorithms operate on weighted grids (`-1.0` wall, `1.0` clear, `3.0` moderate, `5.0` busy corridor, `7.0` heavy jam) or directed road graphs (meters / traffic-adjusted travel seconds).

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
