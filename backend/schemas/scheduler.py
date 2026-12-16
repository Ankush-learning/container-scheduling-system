"""Schemas for scheduling optimization, preview, and approved Kubernetes migration."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

MethodName = Literal[
    "first_fit",
    "best_fit",
    "ilp_no_interference",
    "ilp_no_migration",
    "ilp_full",
    "rocams_2024",
    "li_2024",
    "two_stage_2022",
    "yan_2022",
    "tetris_2024",
]
InterferenceSource = Literal["proxy", "matrix"]
OperatingMode = Literal["simulation", "kubernetes"]


class OptimizeRequest(BaseModel):
    mode: OperatingMode = "simulation"
    method: MethodName = "ilp_full"
    interference_source: InterferenceSource = "proxy"
    w1_nodes: float = Field(default=10.0, ge=0.0)
    w2_interference: float = Field(default=2.0, ge=0.0)
    w3_migration: float = Field(default=5.0, ge=0.0)
    headroom_ratio: float = Field(default=0.80, gt=0.0, le=1.0)
    time_limit_seconds: int = Field(default=10, ge=1, le=300)
    max_ilp_containers: Optional[int] = Field(default=25, ge=1)
    # Simulation-mode workload parameters (ignored in kubernetes mode)
    num_containers: int = Field(default=10, ge=1, le=200)
    num_nodes: Optional[int] = Field(default=None, ge=1, le=100)
    node_cpu: Optional[float] = Field(default=None, gt=0.0)
    node_mem_mib: Optional[float] = Field(default=None, gt=0.0)
    seed: int = Field(default=42, ge=0)
    namespace: str = "placement-workloads"


class MigrationDiff(BaseModel):
    container: str
    from_node: Optional[str] = None
    to_node: str
    cpu: float
    mem_mib: float
    migration_cost: float


class NodeUtilizationSummary(BaseModel):
    node: str
    cpu_capacity: float
    mem_capacity_mib: float
    cpu_used: float
    mem_used_mib: float
    cpu_pct: float
    mem_pct: float
    containers: List[str]


class ObjectiveBreakdown(BaseModel):
    w1_nodes_term: float
    w2_interference_term: float
    w3_migration_term: float
    total_objective: float


class OptimizeResponse(BaseModel):
    run_id: str
    mode: OperatingMode
    method: MethodName
    interference_source: InterferenceSource
    status: str
    solve_time_sec: float
    locks_relaxed: bool = False
    nodes_used: int
    total_nodes: int
    total_interference: float
    migration_count: int
    migration_cost: float
    objective_breakdown: ObjectiveBreakdown
    current_placement: Dict[str, str]
    proposed_placement: Dict[str, str]
    migrations: List[MigrationDiff]
    containers: Dict[str, Dict[str, Any]]
    before_utilization: List[NodeUtilizationSummary]
    after_utilization: List[NodeUtilizationSummary]
    created_at: str
    migration_note: str = (
        "Kubernetes migrations patch Deployment spec.template.spec.nodeSelector "
        "(pod recreation), not live checkpoint/restore."
    )


class ApplyPlacementRequest(BaseModel):
    proposed_placement: Dict[str, str]
    approved: bool = Field(
        default=False,
        description="Must be explicitly true to execute Kubernetes Deployment nodeSelector patches.",
    )
    namespace: str = "placement-workloads"
    wait_for_rollout: bool = True
    rollout_timeout_sec: float = Field(default=90.0, ge=5.0, le=300.0)


class PodMigrationStatus(BaseModel):
    workload: str
    target_node: str
    status: Literal["migrated", "unchanged", "failed"]
    detail: Optional[str] = None


class ApplyPlacementResponse(BaseModel):
    applied: bool
    namespace: str
    migrated_workloads: List[str]
    rollout_ready: bool
    results: List[PodMigrationStatus]
    current_placement: Dict[str, str]
    timestamp: str
    note: str = (
        "Applied via Deployment nodeSelector patch (pod recreation, not live checkpoint/restore)."
    )


class SchedulerHistoryItem(BaseModel):
    run_id: str
    mode: OperatingMode
    method: str
    status: str
    nodes_used: int
    total_interference: float
    migration_count: int
    migration_cost: float
    solve_time_sec: float
    created_at: str
    applied: bool = False
