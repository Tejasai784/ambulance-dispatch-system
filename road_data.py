"""
Real-World OpenStreetMap (OSM) Road Network Data Manager for Option B.
- Parses raw OpenStreetMap JSON (/api/0.6/map) into a strongly-connected directed road graph.
- Contracts degree-2 shape nodes into intersection vertices while preserving full road polyline geometry.
- Extracts real hospitals (amenity=hospital / clinic) and creates realistic ambulance dispatch hubs.
- Supports cached local city graphs (instant load) plus live Nominatim + OSM area fetching.
"""

import json
import math
import os
import re
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Set, Tuple


DATA_DIR = os.path.join(os.path.dirname(__file__), "data", "cities")
os.makedirs(DATA_DIR, exist_ok=True)

DRIVABLE_HIGHWAYS = {
    "motorway",
    "motorway_link",
    "trunk",
    "trunk_link",
    "primary",
    "primary_link",
    "secondary",
    "secondary_link",
    "tertiary",
    "tertiary_link",
    "residential",
    "unclassified",
    "living_street",
    "road",
}

DEFAULT_SPEEDS_KMH = {
    "motorway": 80.0,
    "motorway_link": 55.0,
    "trunk": 65.0,
    "trunk_link": 45.0,
    "primary": 50.0,
    "primary_link": 38.0,
    "secondary": 42.0,
    "secondary_link": 32.0,
    "tertiary": 35.0,
    "tertiary_link": 28.0,
    "residential": 25.0,
    "unclassified": 25.0,
    "living_street": 18.0,
    "road": 30.0,
}

# Realistic baseline rush-hour congestion multipliers by road hierarchy
RUSH_HOUR_CONGESTION = {
    "motorway": 2.1,
    "motorway_link": 2.0,
    "trunk": 2.4,
    "trunk_link": 2.2,
    "primary": 2.6,
    "primary_link": 2.2,
    "secondary": 2.1,
    "secondary_link": 1.8,
    "tertiary": 1.6,
    "tertiary_link": 1.4,
    "residential": 1.15,
    "unclassified": 1.2,
    "living_street": 1.1,
    "road": 1.5,
}

# Cache loaded city graphs in memory for millisecond search latency
_CITY_CACHE: Dict[str, Dict[str, Any]] = {}


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Computes great-circle geodesic distance in meters between two WGS84 points."""
    r_earth = 6371000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return r_earth * c


def _parse_maxspeed(raw_speed: Optional[str], highway: str) -> float:
    if not raw_speed:
        return DEFAULT_SPEEDS_KMH.get(highway, 30.0)
    match = re.search(r"(\d+)", str(raw_speed))
    if not match:
        return DEFAULT_SPEEDS_KMH.get(highway, 30.0)
    val = float(match.group(1))
    if "mph" in str(raw_speed).lower():
        val *= 1.60934
    return max(10.0, min(110.0, val))


def _tarjan_largest_scc(nodes: Set[str], edges: List[Dict[str, Any]]) -> Set[str]:
    """Iterative Tarjan's Strongly Connected Components to avoid recursion limits on large city maps."""
    adj: Dict[str, List[str]] = {n: [] for n in nodes}
    for e in edges:
        if e["u"] in adj and e["v"] in adj:
            adj[e["u"]].append(e["v"])

    index_counter = 0
    indices: Dict[str, int] = {}
    lowlink: Dict[str, int] = {}
    on_stack: Set[str] = set()
    stack: List[str] = []
    sccs: List[Set[str]] = []

    for root in nodes:
        if root in indices:
            continue
        call_stack: List[Tuple[str, int]] = [(root, 0)]
        indices[root] = lowlink[root] = index_counter
        index_counter += 1
        stack.append(root)
        on_stack.add(root)

        while call_stack:
            v, nbr_idx = call_stack[-1]
            nbrs = adj[v]
            if nbr_idx < len(nbrs):
                call_stack[-1] = (v, nbr_idx + 1)
                w = nbrs[nbr_idx]
                if w not in indices:
                    indices[w] = lowlink[w] = index_counter
                    index_counter += 1
                    stack.append(w)
                    on_stack.add(w)
                    call_stack.append((w, 0))
                elif w in on_stack:
                    lowlink[v] = min(lowlink[v], indices[w])
            else:
                call_stack.pop()
                if call_stack:
                    parent = call_stack[-1][0]
                    lowlink[parent] = min(lowlink[parent], lowlink[v])
                if lowlink[v] == indices[v]:
                    comp: Set[str] = set()
                    while True:
                        w = stack.pop()
                        on_stack.remove(w)
                        comp.add(w)
                        if w == v:
                            break
                    sccs.append(comp)

    if not sccs:
        return set()
    return max(sccs, key=len)


def _deterministic_edge_jitter(edge_key: str) -> float:
    """Produces a repeatable congestion variation factor in [0.85, 1.45] from street ID/name."""
    h = 2166136261
    for ch in edge_key:
        h ^= ord(ch)
        h = (h * 16777619) & 0xFFFFFFFF
    return 0.85 + ((h % 600) / 1000.0)


def build_road_graph_from_osm(
    osm_json: Dict[str, Any],
    city_id: str,
    city_name: str,
    country: str = "",
    extra_hospitals: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Converts raw OpenStreetMap JSON elements into a compact, strongly connected
    directed road network with real intersections, street geometries, traffic factors,
    hospitals, and dispatch hubs.
    """
    elements = osm_json.get("elements", [])
    raw_nodes: Dict[int, Tuple[float, float]] = {}
    way_refs: Dict[int, int] = {}
    drivable_ways: List[Dict[str, Any]] = []
    hospitals_raw: List[Dict[str, Any]] = []

    for el in elements:
        etype = el.get("type")
        if etype == "node":
            raw_nodes[el["id"]] = (float(el["lat"]), float(el["lon"]))
            tags = el.get("tags", {})
            amenity = tags.get("amenity", "")
            healthcare = tags.get("healthcare", "")
            if amenity in {"hospital", "clinic"} or healthcare in {"hospital"}:
                name = tags.get("name") or tags.get("operator") or "Medical Center"
                hospitals_raw.append({
                    "name": name,
                    "lat": float(el["lat"]),
                    "lon": float(el["lon"]),
                    "kind": "hospital" if amenity == "hospital" or healthcare == "hospital" else "clinic",
                })
        elif etype == "way":
            tags = el.get("tags", {})
            hw = tags.get("highway")
            if hw in DRIVABLE_HIGHWAYS and len(el.get("nodes", [])) >= 2:
                drivable_ways.append(el)
                for nid in el["nodes"]:
                    way_refs[nid] = way_refs.get(nid, 0) + 1
            amenity = tags.get("amenity", "")
            healthcare = tags.get("healthcare", "")
            if amenity in {"hospital", "clinic"} or healthcare in {"hospital"}:
                nd_ids = el.get("nodes", [])
                coords = [raw_nodes[n] for n in nd_ids if n in raw_nodes]
                if coords:
                    clat = sum(c[0] for c in coords) / len(coords)
                    clon = sum(c[1] for c in coords) / len(coords)
                    name = tags.get("name") or tags.get("operator") or "Medical Center"
                    hospitals_raw.append({
                        "name": name,
                        "lat": clat,
                        "lon": clon,
                        "kind": "hospital" if amenity == "hospital" or healthcare == "hospital" else "clinic",
                    })

    # Identify intersection/endpoint nodes to keep as graph vertices
    keep_nodes: Set[int] = set()
    for w in drivable_ways:
        nds = w["nodes"]
        keep_nodes.add(nds[0])
        keep_nodes.add(nds[-1])
        seen_in_way: Set[int] = set()
        for nid in nds:
            if way_refs.get(nid, 0) > 1 or nid in seen_in_way:
                keep_nodes.add(nid)
            seen_in_way.add(nid)

    # Contract degree-2 shape chains into clean street segments between intersections
    raw_edges: List[Dict[str, Any]] = []
    edge_seq = 0
    for w in drivable_ways:
        nds = w["nodes"]
        tags = w.get("tags", {})
        hw = tags.get("highway", "residential")
        street_name = tags.get("name") or tags.get("ref") or f"{hw.replace('_', ' ').title()} Street"
        oneway_tag = str(tags.get("oneway", "no")).lower()
        is_oneway = oneway_tag in {"yes", "1", "true"}
        is_reverse_oneway = oneway_tag == "-1"
        if hw in {"motorway", "motorway_link"} and "oneway" not in tags:
            is_oneway = True
        if tags.get("junction") == "roundabout":
            is_oneway = True

        free_speed = _parse_maxspeed(tags.get("maxspeed"), hw)
        base_congestion = RUSH_HOUR_CONGESTION.get(hw, 1.5)

        seg_nodes: List[int] = [nds[0]]
        for nid in nds[1:]:
            seg_nodes.append(nid)
            if nid in keep_nodes and len(seg_nodes) >= 2:
                u_id = str(seg_nodes[0])
                v_id = str(seg_nodes[-1])
                coords = [list(raw_nodes[x]) for x in seg_nodes if x in raw_nodes]
                if len(coords) >= 2 and u_id != v_id:
                    length_m = sum(
                        haversine_m(coords[i][0], coords[i][1], coords[i + 1][0], coords[i + 1][1])
                        for i in range(len(coords) - 1)
                    )
                    if length_m > 0.5:
                        rush_mult = round(
                            base_congestion * _deterministic_edge_jitter(f"{w['id']}_{u_id}_{v_id}"),
                            2,
                        )
                        if is_reverse_oneway:
                            edge_seq += 1
                            raw_edges.append({
                                "id": f"e_{edge_seq}",
                                "u": v_id,
                                "v": u_id,
                                "name": street_name,
                                "highway": hw,
                                "length_m": round(length_m, 1),
                                "free_speed_kmh": round(free_speed, 1),
                                "rush_factor": rush_mult,
                                "oneway": True,
                                "geometry": list(reversed(coords)),
                            })
                        elif is_oneway:
                            edge_seq += 1
                            raw_edges.append({
                                "id": f"e_{edge_seq}",
                                "u": u_id,
                                "v": v_id,
                                "name": street_name,
                                "highway": hw,
                                "length_m": round(length_m, 1),
                                "free_speed_kmh": round(free_speed, 1),
                                "rush_factor": rush_mult,
                                "oneway": True,
                                "geometry": coords,
                            })
                        else:
                            edge_seq += 1
                            raw_edges.append({
                                "id": f"e_{edge_seq}",
                                "u": u_id,
                                "v": v_id,
                                "name": street_name,
                                "highway": hw,
                                "length_m": round(length_m, 1),
                                "free_speed_kmh": round(free_speed, 1),
                                "rush_factor": rush_mult,
                                "oneway": False,
                                "geometry": coords,
                            })
                            edge_seq += 1
                            raw_edges.append({
                                "id": f"e_{edge_seq}",
                                "u": v_id,
                                "v": u_id,
                                "name": street_name,
                                "highway": hw,
                                "length_m": round(length_m, 1),
                                "free_speed_kmh": round(free_speed, 1),
                                "rush_factor": rush_mult,
                                "oneway": False,
                                "geometry": list(reversed(coords)),
                            })
                seg_nodes = [nid]

    active_node_ids: Set[str] = set()
    for e in raw_edges:
        active_node_ids.add(e["u"])
        active_node_ids.add(e["v"])

    scc_nodes = _tarjan_largest_scc(active_node_ids, raw_edges)
    edges = [e for e in raw_edges if e["u"] in scc_nodes and e["v"] in scc_nodes]

    nodes: Dict[str, Dict[str, float]] = {}
    for nid_str in scc_nodes:
        lat, lon = raw_nodes[int(nid_str)]
        nodes[nid_str] = {"lat": round(lat, 6), "lon": round(lon, 6)}

    if not nodes:
        raise ValueError(f"No strongly connected drivable road network found for {city_name}")

    lats = [n["lat"] for n in nodes.values()]
    lons = [n["lon"] for n in nodes.values()]
    min_lat, max_lat = min(lats), max(lats)
    min_lon, max_lon = min(lons), max(lons)
    center_lat = round((min_lat + max_lat) / 2.0, 6)
    center_lon = round((min_lon + max_lon) / 2.0, 6)

    def nearest_node(lat: float, lon: float) -> Tuple[str, float]:
        best_id = ""
        best_d = float("inf")
        for nid, coords in nodes.items():
            d = haversine_m(lat, lon, coords["lat"], coords["lon"])
            if d < best_d:
                best_d = d
                best_id = nid
        return best_id, best_d

    # Deduplicate hospitals and attach nearest graph intersection
    if extra_hospitals:
        hospitals_raw.extend(extra_hospitals)

    # Prefer full hospitals over clinics first, avoid duplicates within 120m
    hospitals_raw.sort(key=lambda h: (0 if h.get("kind") == "hospital" else 1, h["name"]))
    hospitals: List[Dict[str, Any]] = []
    for h in hospitals_raw:
        # Keep hospitals reasonably close to road network bounds
        nid, dist_m = nearest_node(h["lat"], h["lon"])
        if dist_m > 1200:
            continue
        too_close = any(
            haversine_m(h["lat"], h["lon"], ex["lat"], ex["lon"]) < 140
            or ex["node_id"] == nid
            for ex in hospitals
        )
        if not too_close:
            hospitals.append({
                "id": f"hosp_{len(hospitals) + 1}",
                "name": h["name"],
                "lat": round(nodes[nid]["lat"], 6),
                "lon": round(nodes[nid]["lon"], 6),
                "node_id": nid,
                "kind": h.get("kind", "hospital"),
            })
        if len(hospitals) >= 8:
            break

    # Ensure at least 3 hospitals exist in sparse map areas for auto-selection comparison
    fallback_anchors = [
        ("Central Trauma & Emergency Hospital", min_lat + 0.78 * (max_lat - min_lat), min_lon + 0.78 * (max_lon - min_lon)),
        ("City General Medical Center", min_lat + 0.22 * (max_lat - min_lat), min_lon + 0.76 * (max_lon - min_lon)),
        ("Metro Emergency Care Clinic", min_lat + 0.76 * (max_lat - min_lat), min_lon + 0.24 * (max_lon - min_lon)),
    ]
    for fname, flat, flon in fallback_anchors:
        if len(hospitals) >= 3:
            break
        nid, _ = nearest_node(flat, flon)
        if all(ex["node_id"] != nid for ex in hospitals):
            hospitals.append({
                "id": f"hosp_{len(hospitals) + 1}",
                "name": fname,
                "lat": round(nodes[nid]["lat"], 6),
                "lon": round(nodes[nid]["lon"], 6),
                "node_id": nid,
                "kind": "hospital",
            })

    # Place 3 strategic Ambulance Dispatch Stations across quadrants away from hospitals
    station_targets = [
        ("Central Dispatch Hub (EMS-1)", center_lat, center_lon),
        ("West Sector Ambulance Base (EMS-2)", min_lat + 0.25 * (max_lat - min_lat), min_lon + 0.22 * (max_lon - min_lon)),
        ("North Arterial Station (EMS-3)", min_lat + 0.80 * (max_lat - min_lat), min_lon + 0.30 * (max_lon - min_lon)),
    ]
    dispatch_stations: List[Dict[str, Any]] = []
    for sname, slat, slon in station_targets:
        nid, _ = nearest_node(slat, slon)
        dispatch_stations.append({
            "id": f"ems_{len(dispatch_stations) + 1}",
            "name": sname,
            "lat": round(nodes[nid]["lat"], 6),
            "lon": round(nodes[nid]["lon"], 6),
            "node_id": nid,
        })

    # Pick a sensible default accident demo pin near a busy primary/secondary intersection
    default_accident_node = dispatch_stations[0]["node_id"]
    best_acc_score = -1.0
    for e in edges:
        if e["highway"] in {"primary", "secondary"}:
            d_hub = haversine_m(
                nodes[e["u"]]["lat"],
                nodes[e["u"]]["lon"],
                dispatch_stations[0]["lat"],
                dispatch_stations[0]["lon"],
            )
            if 250 <= d_hub <= 700 and d_hub > best_acc_score:
                best_acc_score = d_hub
                default_accident_node = e["u"]

    return {
        "id": city_id,
        "name": city_name,
        "country": country,
        "source": "OpenStreetMap (Real Road Network)",
        "bounds": {
            "min_lat": round(min_lat, 6),
            "min_lon": round(min_lon, 6),
            "max_lat": round(max_lat, 6),
            "max_lon": round(max_lon, 6),
        },
        "center": {"lat": center_lat, "lon": center_lon},
        "nodes": nodes,
        "edges": edges,
        "hospitals": hospitals,
        "dispatch_stations": dispatch_stations,
        "default_accident": {
            "lat": nodes[default_accident_node]["lat"],
            "lon": nodes[default_accident_node]["lon"],
            "node_id": default_accident_node,
        },
        "max_speed_mps": round(max(e["free_speed_kmh"] for e in edges) / 3.6, 3),
    }


def fetch_osm_bbox(min_lon: float, min_lat: float, max_lon: float, max_lat: float) -> Dict[str, Any]:
    """Downloads real OpenStreetMap JSON data for a bounding box via OSM API v0.6."""
    url = f"https://api.openstreetmap.org/api/0.6/map?bbox={min_lon:.5f},{min_lat:.5f},{max_lon:.5f},{max_lat:.5f}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "DynamicEmergencyPathPlanner/2.0 (AI Mini-Capstone)",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        return json.loads(resp.read().decode("utf-8"))


def geocode_place(query: str) -> Dict[str, Any]:
    """Resolves a street, landmark, or city query via OpenStreetMap Nominatim."""
    nom_url = (
        "https://nominatim.openstreetmap.org/search?"
        + urllib.parse.urlencode({"q": query, "format": "json", "limit": 1})
    )
    req = urllib.request.Request(
        nom_url,
        headers={"User-Agent": "DynamicEmergencyPathPlanner/2.0 (AI Mini-Capstone)"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        places = json.loads(resp.read().decode("utf-8"))

    if not places:
        raise ValueError(f"Location '{query}' not found via OpenStreetMap Nominatim.")

    place = places[0]
    display_full = str(place.get("display_name", query))
    parts = [p.strip() for p in display_full.split(",") if p.strip()]
    return {
        "lat": float(place["lat"]),
        "lon": float(place["lon"]),
        "short_name": parts[0] if parts else query,
        "display_name": display_full,
        "country": parts[-1] if parts else "",
    }


def fetch_live_city_by_coords(
    lat: float,
    lon: float,
    label: str = "Live GPS Area",
    country: str = "",
) -> Dict[str, Any]:
    """Downloads and caches a ~1.3 km x 1.3 km real OSM street network centered at (lat, lon)."""
    dlat = 0.006
    dlon = 0.007
    osm_json = fetch_osm_bbox(lon - dlon, lat - dlat, lon + dlon, lat + dlat)

    slug = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_") or "gps_area"
    city_id = f"live_{slug}"
    graph = build_road_graph_from_osm(
        osm_json,
        city_id=city_id,
        city_name=f"{label} (Live OSM)",
        country=country,
    )
    save_city_graph(graph)
    return graph


def fetch_live_city_area(query: str) -> Dict[str, Any]:
    """
    Geocodes a city/neighborhood name via Nominatim, fetches a ~1.3km x 1.3km real OSM
    street network around its center, converts it into a connected road graph, and caches it.
    """
    geo = geocode_place(query)
    return fetch_live_city_by_coords(
        lat=geo["lat"],
        lon=geo["lon"],
        label=geo["short_name"],
        country=geo["country"],
    )


def describe_node_location(city_graph: Dict[str, Any], node_id: str) -> str:
    """Returns a readable street or intersection name for a road graph node."""
    names: List[str] = []
    seen: Set[str] = set()
    for edge in city_graph.get("edges", []):
        if edge["u"] == node_id or edge["v"] == node_id:
            nm = str(edge.get("name", "")).strip()
            if nm and nm not in seen:
                seen.add(nm)
                names.append(nm)
            if len(names) >= 2:
                break
    if not names:
        coord = city_graph["nodes"].get(node_id, {})
        return f"({coord.get('lat', 0):.4f}, {coord.get('lon', 0):.4f})"
    if len(names) == 1:
        return names[0]
    return f"{names[0]} & {names[1]}"


def list_street_anchors(city_graph: Dict[str, Any], limit: int = 80) -> List[Dict[str, Any]]:
    """Extracts named street anchors from the road graph for instant zero-network autocomplete."""
    anchors: List[Dict[str, Any]] = []
    seen_names: Set[str] = set()
    for edge in city_graph.get("edges", []):
        nm = str(edge.get("name", "")).strip()
        if not nm or nm in seen_names:
            continue
        if nm.endswith("Street") and nm.split()[0].lower() in {
            "residential", "tertiary", "secondary", "primary", "unclassified", "living"
        }:
            continue
        seen_names.add(nm)
        coord = city_graph["nodes"].get(edge["u"])
        if coord:
            anchors.append({
                "name": nm,
                "lat": coord["lat"],
                "lon": coord["lon"],
                "node_id": edge["u"],
            })
        if len(anchors) >= limit:
            break
    anchors.sort(key=lambda a: a["name"])
    return anchors


def save_city_graph(graph: Dict[str, Any]) -> str:
    """Persists a processed road graph JSON to disk and refreshes in-memory cache."""
    city_id = graph["id"]
    path = os.path.join(DATA_DIR, f"{city_id}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(graph, f, separators=(",", ":"))
    _CITY_CACHE[city_id] = graph
    return path


def get_city_graph(city_id: str) -> Dict[str, Any]:
    """Loads a cached city road graph by ID from memory or disk."""
    if city_id in _CITY_CACHE:
        return _CITY_CACHE[city_id]

    path = os.path.join(DATA_DIR, f"{city_id}.json")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            graph = json.load(f)
        _CITY_CACHE[city_id] = graph
        return graph

    raise FileNotFoundError(f"City graph '{city_id}' not found in {DATA_DIR}")


def list_cities() -> List[Dict[str, Any]]:
    """Lists all available cached real-world OSM city road graphs."""
    cities: List[Dict[str, Any]] = []
    if not os.path.exists(DATA_DIR):
        return cities

    for fname in sorted(os.listdir(DATA_DIR)):
        if fname.endswith(".json"):
            cid = fname[:-5]
            try:
                g = get_city_graph(cid)
                cities.append({
                    "id": g["id"],
                    "name": g["name"],
                    "country": g.get("country", ""),
                    "source": g.get("source", "OpenStreetMap"),
                    "center": g["center"],
                    "node_count": len(g["nodes"]),
                    "edge_count": len(g["edges"]),
                    "hospital_count": len(g["hospitals"]),
                })
            except Exception:
                continue
    return cities
