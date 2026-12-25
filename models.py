"""
Data models for the Dynamic Emergency Ambulance & Medical Warehouse Robot Path Planner.
Provides Pydantic request and response schemas with strict validation.
"""

from typing import List, Optional, Dict, Any, Tuple
from pydantic import BaseModel, Field, field_validator


class Point(BaseModel):
    r: int = Field(..., ge=0, le=24, description="Row index on 25x25 grid (0 to 24)")
    c: int = Field(..., ge=0, le=24, description="Column index on 25x25 grid (0 to 24)")

    def to_tuple(self) -> Tuple[int, int]:
        return (self.r, self.c)

    @classmethod
    def from_tuple(cls, t: Tuple[int, int]) -> "Point":
        return cls(r=t[0], c=t[1])


VALID_ALGORITHMS = {
    "astar",
    "bidirectional_astar",
    "weighted_astar",
    "dijkstra",
    "bidirectional_dijkstra",
    "greedy",
    "beam",
    "bfs",
    "dfs",
}


class SolveRequest(BaseModel):
    grid: List[List[float]] = Field(..., description="25x25 matrix of traversal costs (-1 = impassable, >=1 = cost)")
    start: Point
    goal: Point
    waypoint: Optional[Point] = None
    algorithm: str = Field("astar", description="Search algorithm identifier")
    movement: str = Field("4-dir", description="4-dir | 8-dir")
    mode: str = Field("ambulance", description="ambulance | warehouse")
    signals: Optional[List[Point]] = Field(default=None, description="Coordinates of traffic signals")

    @field_validator("grid")
    @classmethod
    def validate_grid_dimensions(cls, v: List[List[float]]) -> List[List[float]]:
        if len(v) != 25:
            raise ValueError(f"Grid must have exactly 25 rows, received {len(v)}")
        for r_idx, row in enumerate(v):
            if len(row) != 25:
                raise ValueError(f"Row {r_idx} must have exactly 25 columns, received {len(row)}")
            for c_idx, cell in enumerate(row):
                if cell < 0 and cell != -1:
                    raise ValueError(f"Cell ({r_idx}, {c_idx}) cost must be -1 (blocked) or >= 1. Received: {cell}")
        return v

    @field_validator("algorithm")
    @classmethod
    def validate_algorithm(cls, v: str) -> str:
        val_lower = v.lower()
        if val_lower not in VALID_ALGORITHMS:
            raise ValueError(f"Algorithm must be one of {sorted(VALID_ALGORITHMS)}, received '{v}'")
        return val_lower

    @field_validator("movement")
    @classmethod
    def validate_movement(cls, v: str) -> str:
        valid = {"4-dir", "8-dir"}
        val_lower = v.lower()
        if val_lower not in valid:
            raise ValueError(f"Movement must be one of {valid}, received '{v}'")
        return val_lower

    @field_validator("mode")
    @classmethod
    def validate_mode(cls, v: str) -> str:
        valid = {"ambulance", "warehouse"}
        val_lower = v.lower()
        if val_lower not in valid:
            raise ValueError(f"Mode must be one of {valid}, received '{v}'")
        return val_lower


class SegmentDetail(BaseModel):
    segment_name: str
    from_point: Point
    to_point: Point
    success: bool
    cost: float
    steps: int
    nodes_expanded: int
    execution_time_ms: float


class SolveResponse(BaseModel):
    success: bool
    message: str
    algorithm: str
    movement: str
    mode: str
    path: List[Point] = []
    explored_nodes: List[Point] = []
    total_cost: float = 0.0
    steps: int = 0
    nodes_expanded: int = 0
    execution_time_ms: float = 0.0
    optimality_guarantee: str = ""
    segments: Optional[List[SegmentDetail]] = None
    signals_encountered: int = 0
    estimated_signal_delay_saved_sec: float = 0.0


class ReplanRequest(BaseModel):
    grid: List[List[float]] = Field(..., description="25x25 matrix of traversal costs (-1 = impassable, >=1 = cost)")
    current_position: Point
    goal: Point
    waypoint: Optional[Point] = None
    waypoint_reached: bool = False
    algorithm: str = "astar"
    movement: str = "4-dir"
    mode: str = "ambulance"
    obstacle_added: Optional[Point] = None
    signals: Optional[List[Point]] = Field(default=None, description="Coordinates of traffic signals")

    @field_validator("grid")
    @classmethod
    def validate_grid_dimensions(cls, v: List[List[float]]) -> List[List[float]]:
        if len(v) != 25:
            raise ValueError(f"Grid must have exactly 25 rows, received {len(v)}")
        for r_idx, row in enumerate(v):
            if len(row) != 25:
                raise ValueError(f"Row {r_idx} must have exactly 25 columns, received {len(row)}")
        return v


class AlgorithmComparisonItem(BaseModel):
    algorithm: str
    algorithm_name: str
    success: bool
    total_cost: float = 0.0
    steps: int = 0
    nodes_expanded: int = 0
    execution_time_ms: float = 0.0
    optimality_guarantee: str
    path: List[Point] = []


class CompareRequest(BaseModel):
    grid: List[List[float]]
    start: Point
    goal: Point
    waypoint: Optional[Point] = None
    movement: str = "4-dir"
    mode: str = "ambulance"

    @field_validator("grid")
    @classmethod
    def validate_grid_dimensions(cls, v: List[List[float]]) -> List[List[float]]:
        if len(v) != 25:
            raise ValueError("Grid must be 25x25")
        for row in v:
            if len(row) != 25:
                raise ValueError("Grid must be 25x25")
        return v


class CompareResponse(BaseModel):
    success: bool
    message: str
    movement: str
    mode: str
    results: Dict[str, AlgorithmComparisonItem]
    best_cost_algorithm: Optional[str] = None
    fewest_expanded_algorithm: Optional[str] = None
    fastest_algorithm: Optional[str] = None
    shortest_steps_algorithm: Optional[str] = None
    comparison_summary: str = ""


# ==============================================================================
# Option B: Real-World Road Network (OpenStreetMap Graph) Schemas
# ==============================================================================


class RoadCoord(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    node_id: Optional[str] = None


class RoadDispatchRequest(BaseModel):
    city_id: str = Field("bengaluru_indiranagar", description="Loaded OSM city graph identifier")
    accident: RoadCoord = Field(..., description="Single-tap accident/emergency coordinate")
    origin: Optional[RoadCoord] = Field(None, description="Optional ambulance start coordinate; auto-selects station if omitted")
    hospital_id: Optional[str] = Field(None, description="Optional target hospital ID; auto-selects fastest ETA hospital if omitted")
    include_accident_waypoint: bool = Field(True, description="True: Station -> Accident -> Hospital; False: Direct")
    algorithm: str = Field("astar", description="Search algorithm identifier")
    traffic_scenario: str = Field("rush_hour", description="free_flow | moderate | rush_hour | storm")
    optimize_by: str = Field("time", description="time (ETA seconds) | distance (meters)")
    blocked_edges: List[str] = Field(default_factory=list)
    traffic_overrides: Dict[str, float] = Field(default_factory=dict)

    @field_validator("algorithm")
    @classmethod
    def validate_road_algorithm(cls, v: str) -> str:
        val_lower = v.lower()
        if val_lower not in VALID_ALGORITHMS:
            raise ValueError(f"Algorithm must be one of {sorted(VALID_ALGORITHMS)}, received '{v}'")
        return val_lower


class RoadReplanRequest(BaseModel):
    city_id: str = "bengaluru_indiranagar"
    current_coord: RoadCoord
    accident: Optional[RoadCoord] = None
    waypoint_reached: bool = True
    hospital_id: str
    algorithm: str = "astar"
    traffic_scenario: str = "rush_hour"
    optimize_by: str = "time"
    blocked_edges: List[str] = Field(default_factory=list)
    new_blocked_edge: Optional[str] = None
    traffic_overrides: Dict[str, float] = Field(default_factory=dict)

    @field_validator("algorithm")
    @classmethod
    def validate_replan_algorithm(cls, v: str) -> str:
        val_lower = v.lower()
        if val_lower not in VALID_ALGORITHMS:
            raise ValueError(f"Algorithm must be one of {sorted(VALID_ALGORITHMS)}, received '{v}'")
        return val_lower


class RoadCompareRequest(BaseModel):
    city_id: str = "bengaluru_indiranagar"
    accident: RoadCoord
    origin: Optional[RoadCoord] = None
    hospital_id: Optional[str] = None
    include_accident_waypoint: bool = True
    traffic_scenario: str = "rush_hour"
    optimize_by: str = "time"
    blocked_edges: List[str] = Field(default_factory=list)
    traffic_overrides: Dict[str, float] = Field(default_factory=dict)


class RoadLoadLocationRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=120, description="City, neighborhood, or hospital district name")


class RoadGeocodeRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=140, description="Street, landmark, or address for Current Location")
    city_id: Optional[str] = None


class RoadCoordsRequest(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    label: str = Field("My GPS Location", max_length=80)
    city_id: Optional[str] = None


# ==============================================================================
# Multi-Role 108 Ambulance Dispatch & Live Tracking Schemas
# ==============================================================================


class Emergency108Request(BaseModel):
    city_id: str = Field("bengaluru_indiranagar", description="Active OSM city road graph ID")
    caller_name: str = Field(..., min_length=1, max_length=100)
    caller_phone: str = Field(..., min_length=3, max_length=30)
    pickup_lat: float = Field(..., ge=-90.0, le=90.0)
    pickup_lon: float = Field(..., ge=-180.0, le=180.0)
    pickup_address: Optional[str] = Field(None, max_length=200)

    patient_name: str = Field("Unknown Patient", min_length=1, max_length=100)
    patient_age: Optional[int] = Field(None, ge=0, le=120)
    patient_gender: str = Field("Unspecified", max_length=20)
    emergency_type: str = Field("Road Trauma / Accident", max_length=80)
    severity: str = Field("CRITICAL", description="CRITICAL | HIGH | MODERATE")
    conscious: str = Field("Unknown", max_length=20)
    breathing: str = Field("Unknown", max_length=30)
    blood_group: str = Field("Unknown", max_length=12)
    symptoms_notes: str = Field("", max_length=500)

    preferred_hospital_id: Optional[str] = None
    notify_traffic_police: bool = True
    algorithm: str = "astar"
    traffic_scenario: str = "rush_hour"

    @field_validator("severity")
    @classmethod
    def validate_108_severity(cls, v: str) -> str:
        val = v.upper()
        if val not in {"CRITICAL", "HIGH", "MODERATE"}:
            raise ValueError("severity must be CRITICAL, HIGH, or MODERATE")
        return val

    @field_validator("algorithm")
    @classmethod
    def validate_108_algorithm(cls, v: str) -> str:
        val = v.lower()
        if val not in VALID_ALGORITHMS:
            raise ValueError(f"algorithm must be one of {sorted(VALID_ALGORITHMS)}")
        return val


class AmbulanceTelemetryRequest(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    speed_kmh: float = Field(35.0, ge=0.0, le=150.0)
    heading_deg: float = Field(0.0, ge=0.0, le=360.0)


class EmtVitalsRequest(BaseModel):
    bp: Optional[str] = Field(None, max_length=30)
    pulse_bpm: Optional[int] = Field(None, ge=0, le=260)
    spo2_pct: Optional[int] = Field(None, ge=0, le=100)
    conscious: Optional[str] = Field(None, max_length=20)
    breathing: Optional[str] = Field(None, max_length=30)
    emt_notes: Optional[str] = Field(None, max_length=500)


class IncidentStatusRequest(BaseModel):
    action: str = Field(..., description="en_route | arrived_scene | patient_picked_up | arrived_hospital | complete | cancel")
    notes: Optional[str] = Field(None, max_length=300)


class HospitalAckRequest(BaseModel):
    hospital_id: str
    ack_status: str = Field(..., description="BED_CONFIRMED | ICU_READY | DIVERT_REQUESTED")
    notes: str = Field("", max_length=300)

    @field_validator("ack_status")
    @classmethod
    def validate_hospital_ack(cls, v: str) -> str:
        val = v.upper()
        if val not in {"BED_CONFIRMED", "ICU_READY", "DIVERT_REQUESTED"}:
            raise ValueError("ack_status must be BED_CONFIRMED, ICU_READY, or DIVERT_REQUESTED")
        return val


class TrafficPoliceActionRequest(BaseModel):
    corridor_status: str = Field(..., description="ALERTED | CLEARING | CORRIDOR_CLEAR")
    officer_unit: str = Field("Traffic Control Room", max_length=80)
    notes: str = Field("", max_length=300)
    clear_route_congestion: bool = Field(False, description="Boost speed along ambulance route (Green Wave)")

    @field_validator("corridor_status")
    @classmethod
    def validate_police_status(cls, v: str) -> str:
        val = v.upper()
        if val not in {"ALERTED", "CLEARING", "CORRIDOR_CLEAR"}:
            raise ValueError("corridor_status must be ALERTED, CLEARING, or CORRIDOR_CLEAR")
        return val


class IncidentRoadblockRequest(BaseModel):
    edge_id: Optional[str] = None
    unblock: bool = False
    reported_by: str = Field("AMBULANCE", max_length=40)


