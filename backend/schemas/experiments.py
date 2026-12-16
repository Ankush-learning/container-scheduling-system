"""Schemas for background simulation and Kubernetes experiments."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from backend.schemas.scheduler import InterferenceSource, MethodName

ExperimentStatus = Literal["queued", "running", "completed", "failed", "cancelled"]
ExperimentKind = Literal["simulation", "kubernetes", "research_benchmark", "k8s_research_benchmark"]


class K8sResearchBenchmarkRequest(BaseModel):
    name: Optional[str] = None
    seeds: List[int] = Field(default=[42], min_length=1, max_length=10)
    num_containers: int = Field(default=6, ge=1, le=50)
    num_steps: int = Field(default=8, ge=2, le=200)
    settle_seconds: float = Field(default=8.0, ge=1.0, le=120.0)
    interference_source: InterferenceSource = "proxy"
    namespace: str = "placement-workloads"
    time_limit_seconds: int = Field(default=3, ge=1, le=60)
    cleanup_after: bool = True
    approved: bool = Field(
        default=False,
        description="Must be true to deploy/migrate workloads in the Kubernetes cluster.",
    )


class ResearchBenchmarkRequest(BaseModel):
    name: Optional[str] = None
    scales: List[int] = Field(default=[10], min_length=1, max_length=5)
    num_seeds: int = Field(default=3, ge=1, le=30)
    seed_start: int = Field(default=0, ge=0)
    num_steps: int = Field(default=20, ge=2, le=500)
    time_limit_seconds: int = Field(default=2, ge=1, le=60)


class SimulationExperimentRequest(BaseModel):
    name: Optional[str] = None
    scales: List[int] = Field(default=[10], min_length=1, max_length=10)
    num_seeds: int = Field(default=3, ge=1, le=100)
    seed_start: int = Field(default=0, ge=0)
    num_steps: int = Field(default=50, ge=1, le=1000)
    methods: List[MethodName] = Field(
        default=[
            "first_fit",
            "best_fit",
            "ilp_no_interference",
            "ilp_no_migration",
            "ilp_full",
        ],
        min_length=1,
    )
    w1_nodes: float = Field(default=10.0, ge=0.0)
    w2_interference: float = Field(default=2.0, ge=0.0)
    w3_migration: float = Field(default=5.0, ge=0.0)
    node_cpu: float = Field(default=4.0, gt=0.0)
    node_mem_mib: float = Field(default=4096.0, gt=0.0)
    headroom_ratio: float = Field(default=0.80, gt=0.0, le=1.0)
    hysteresis_steps: int = Field(default=5, ge=0, le=100)
    change_threshold: float = Field(default=0.15, ge=0.0, le=1.0)
    time_limit_seconds: int = Field(default=2, ge=1, le=120)
    max_ilp_containers: int = Field(default=25, ge=1, le=500)
    interference_source: InterferenceSource = "proxy"
    run_scalability_probe: bool = False


class KubernetesExperimentRequest(BaseModel):
    name: Optional[str] = None
    methods: List[MethodName] = Field(
        default=["first_fit", "best_fit", "ilp_full"],
        min_length=1,
    )
    seeds: List[int] = Field(default=[42], min_length=1, max_length=20)
    num_containers: int = Field(default=8, ge=1, le=50)
    num_steps: int = Field(default=12, ge=2, le=200)
    settle_seconds: float = Field(default=10.0, ge=1.0, le=120.0)
    interference_source: InterferenceSource = "proxy"
    namespace: str = "placement-workloads"
    cleanup_after: bool = True
    approved: bool = Field(
        default=False,
        description="Must be true to deploy/migrate workloads in the Kubernetes cluster.",
    )


class ExperimentMetadata(BaseModel):
    experiment_id: str
    kind: ExperimentKind
    name: str
    status: ExperimentStatus
    progress_pct: float = 0.0
    created_at: str
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    pid: Optional[int] = None
    exit_code: Optional[int] = None
    error: Optional[str] = None
    config: Dict[str, Any]
    result_dir: str
    has_results: bool = False


class ExperimentLogsResponse(BaseModel):
    experiment_id: str
    status: ExperimentStatus
    stdout: str
    stderr: str


class ExperimentResultsResponse(BaseModel):
    experiment_id: str
    kind: ExperimentKind
    status: ExperimentStatus
    metadata: Dict[str, Any]
    summary: List[Dict[str, Any]]
    runs: List[Dict[str, Any]]
    scalability: List[Dict[str, Any]]
    traces: Dict[str, List[Dict[str, Any]]]
