"""Platform configuration (config.yaml) read and update endpoints."""

from __future__ import annotations

import copy

from fastapi import APIRouter

from backend.core.config import (
    is_read_only_mode,
    read_platform_config,
    write_platform_config,
)
from backend.core.security import assert_write_allowed
from backend.schemas.config import PlatformConfigSchema

router = APIRouter(prefix="/api/config", tags=["configuration"])


def _to_schema(cfg: dict) -> PlatformConfigSchema:
    cluster = cfg["cluster"]
    ilp = cfg["ilp"]
    weights = ilp["weights"]
    fb = ilp.get("greedy_fallback", {})
    sim = cfg["simulation"]
    inter = cfg["interference"]
    return PlatformConfigSchema(
        default_node_cpu=float(cluster["default_node_cpu"]),
        default_node_mem_mib=float(cluster["default_node_mem_mib"]),
        headroom_ratio=float(cluster["headroom_ratio"]),
        w1_nodes=float(weights["w1_nodes"]),
        w2_interference=float(weights["w2_interference"]),
        w3_migration=float(weights["w3_migration"]),
        change_threshold=float(sim["change_threshold"]),
        hysteresis_steps=int(sim["hysteresis_steps"]),
        time_limit_seconds=int(ilp["time_limit_seconds"]),
        max_ilp_containers=int(fb.get("max_ilp_containers", 25)),
        greedy_fallback_enabled=bool(fb.get("enabled", True)),
        fallback_on_timeout=bool(fb.get("fallback_on_timeout", True)),
        interference_source=inter["source"],
        matrix_path=str(inter.get("matrix_path", "data/measured_interference.json")),
        sim_num_containers=int(sim.get("num_containers", 10)),
        sim_num_steps=int(sim.get("num_steps", 100)),
        sim_seed=int(sim.get("seed", 42)),
        read_only_mode=is_read_only_mode(),
        raw_config=cfg,
    )


@router.get("", response_model=PlatformConfigSchema)
def get_config() -> PlatformConfigSchema:
    return _to_schema(read_platform_config())


@router.put("", response_model=PlatformConfigSchema)
def update_config(payload: PlatformConfigSchema) -> PlatformConfigSchema:
    assert_write_allowed(is_read_only_mode())
    cfg = copy.deepcopy(read_platform_config())
    cfg["cluster"]["default_node_cpu"] = float(payload.default_node_cpu)
    cfg["cluster"]["default_node_mem_mib"] = float(payload.default_node_mem_mib)
    cfg["cluster"]["headroom_ratio"] = float(payload.headroom_ratio)
    cfg["ilp"]["weights"]["w1_nodes"] = float(payload.w1_nodes)
    cfg["ilp"]["weights"]["w2_interference"] = float(payload.w2_interference)
    cfg["ilp"]["weights"]["w3_migration"] = float(payload.w3_migration)
    cfg["ilp"]["time_limit_seconds"] = int(payload.time_limit_seconds)
    cfg["ilp"]["greedy_fallback"]["enabled"] = bool(payload.greedy_fallback_enabled)
    cfg["ilp"]["greedy_fallback"]["max_ilp_containers"] = int(payload.max_ilp_containers)
    cfg["ilp"]["greedy_fallback"]["fallback_on_timeout"] = bool(payload.fallback_on_timeout)
    cfg["simulation"]["change_threshold"] = float(payload.change_threshold)
    cfg["simulation"]["hysteresis_steps"] = int(payload.hysteresis_steps)
    cfg["simulation"]["num_containers"] = int(payload.sim_num_containers)
    cfg["simulation"]["num_steps"] = int(payload.sim_num_steps)
    cfg["simulation"]["seed"] = int(payload.sim_seed)
    cfg["interference"]["source"] = payload.interference_source
    cfg["interference"]["matrix_path"] = payload.matrix_path

    saved = write_platform_config(cfg)
    return _to_schema(saved)
