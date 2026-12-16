"""Schemas for platform configuration (config.yaml)."""

from __future__ import annotations

from typing import Any, Dict, Literal

from pydantic import BaseModel, Field


class PlatformConfigSchema(BaseModel):
    default_node_cpu: float = Field(gt=0.0)
    default_node_mem_mib: float = Field(gt=0.0)
    headroom_ratio: float = Field(gt=0.0, le=1.0)
    w1_nodes: float = Field(ge=0.0)
    w2_interference: float = Field(ge=0.0)
    w3_migration: float = Field(ge=0.0)
    change_threshold: float = Field(ge=0.0, le=1.0)
    hysteresis_steps: int = Field(ge=0, le=100)
    time_limit_seconds: int = Field(ge=1, le=300)
    max_ilp_containers: int = Field(ge=1, le=500)
    greedy_fallback_enabled: bool = True
    fallback_on_timeout: bool = True
    interference_source: Literal["proxy", "matrix"] = "proxy"
    matrix_path: str = "data/measured_interference.json"
    sim_num_containers: int = Field(default=10, ge=1, le=500)
    sim_num_steps: int = Field(default=100, ge=1, le=2000)
    sim_seed: int = Field(default=42, ge=0)
    read_only_mode: bool = False
    raw_config: Dict[str, Any] = Field(default_factory=dict)
