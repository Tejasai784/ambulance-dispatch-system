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


class SolveRequest(BaseModel):
    grid: List[List[float]] = Field(..., description="25x25 matrix of traversal costs (-1 = impassable, >=1 = cost)")
    start: Point
    goal: Point
    waypoint: Optional[Point] = None
    algorithm: str = Field("astar", description="astar | dijkstra | greedy | bfs")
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
        valid = {"astar", "dijkstra", "greedy", "bfs"}
        val_lower = v.lower()
        if val_lower not in valid:
            raise ValueError(f"Algorithm must be one of {valid}, received '{v}'")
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
