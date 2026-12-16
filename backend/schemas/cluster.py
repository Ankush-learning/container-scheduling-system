"""Schemas for Kubernetes cluster discovery, live metrics, and health."""

from __future__ import annotations

from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class NodeInfo(BaseModel):
    name: str
    role: Literal["worker", "control-plane"] = "worker"
    ready: bool
    allocatable_cpu: float
    allocatable_mem_mib: float
    logical_cpu: float
    logical_mem_mib: float
    used_cpu: Optional[float] = None
    used_mem_mib: Optional[float] = None
    requested_cpu: float = 0.0
    requested_mem_mib: float = 0.0
    cpu_utilization_pct: Optional[float] = None
    mem_utilization_pct: Optional[float] = None
    pod_count: int = 0
    metrics_available: bool = False


class PodInfo(BaseModel):
    name: str
    workload: str
    namespace: str
    node_name: Optional[str] = None
    phase: str
    ready: bool
    profile: str = "mixed"
    requested_cpu: float
    requested_mem_mib: float
    live_cpu: Optional[float] = None
    live_mem_mib: Optional[float] = None
    metrics_source: Literal["metrics-server", "requests-fallback", "unavailable"] = "unavailable"
    ops_per_core: Optional[float] = None


class ClusterMetricsResponse(BaseModel):
    source: Literal["kubernetes"] = "kubernetes"
    timestamp: str
    namespace: str
    metrics_server_available: bool
    stale_or_fallback_count: int = 0
    measured_pod_count: int = 0
    total_pod_count: int = 0
    total_cpu_capacity: float
    total_mem_capacity_mib: float
    total_cpu_used: float
    total_mem_used_mib: float
    cpu_utilization_pct: float
    mem_utilization_pct: float
    nodes: List[NodeInfo]
    pods: List[PodInfo]


class ClusterHealthResponse(BaseModel):
    connected: bool
    read_only_mode: bool
    namespace: str
    metrics_server_available: bool
    worker_node_count: int = 0
    ready_node_count: int = 0
    running_pod_count: int = 0
    active_operation: Optional[str] = None
    error: Optional[str] = None
    checked_at: str
