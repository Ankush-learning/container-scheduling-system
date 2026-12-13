"""Baseline and full placement algorithms sharing a common interface.

Included methods:
- first_fit: places each container on the first node with enough remaining headroom.
- best_fit: places each container on the feasible node with tightest remaining headroom.
- ilp_no_interference: ILP ablation with w2 = 0 (ignores pairwise interference).
- ilp_no_migration: ILP ablation with w3 = 0 and no hysteresis (ignores migration cost).
- ilp_full: full dynamic, interference-aware, migration-aware ILP.
"""

from __future__ import annotations

import time
from typing import Any, Dict, Iterable, Mapping, Optional

from src.model import PairKey, PlacementResult, solve_placement

ALL_METHODS = (
    "first_fit",
    "best_fit",
    "ilp_no_interference",
    "ilp_no_migration",
    "ilp_full",
)


def first_fit_place(
    containers: Mapping[str, Mapping[str, Any]],
    nodes: Mapping[str, Mapping[str, float]],
    headroom_ratio: float = 0.80,
) -> PlacementResult:
    """Place each container on the first node that satisfies CPU & memory headroom."""
    t0 = time.perf_counter()
    load = {m: {"cpu": 0.0, "mem": 0.0} for m in nodes}
    limits = {
        m: {
            "cpu": headroom_ratio * float(cap["cpu"]),
            "mem": headroom_ratio * float(cap["mem"]),
        }
        for m, cap in nodes.items()
    }
    placement: Dict[str, str] = {}

    for c, need in containers.items():
        c_cpu = float(need["cpu"])
        c_mem = float(need["mem"])
        placed = False
        for m in nodes:
            if (
                load[m]["cpu"] + c_cpu <= limits[m]["cpu"] + 1e-9
                and load[m]["mem"] + c_mem <= limits[m]["mem"] + 1e-9
            ):
                load[m]["cpu"] += c_cpu
                load[m]["mem"] += c_mem
                placement[c] = m
                placed = True
                break
        if not placed:
            return PlacementResult(
                placement=None,
                status="Infeasible",
                objective=None,
                solve_time_sec=time.perf_counter() - t0,
            )

    return PlacementResult(
        placement=placement,
        status="Heuristic",
        objective=None,
        solve_time_sec=time.perf_counter() - t0,
    )


def best_fit_place(
    containers: Mapping[str, Mapping[str, Any]],
    nodes: Mapping[str, Mapping[str, float]],
    headroom_ratio: float = 0.80,
) -> PlacementResult:
    """Place each container on the feasible node with least remaining headroom.

    Remaining headroom is scored by normalized residual capacity:
        (rem_cpu / limit_cpu) + (rem_mem / limit_mem)
    so CPU and memory contribute equally regardless of units (cores vs MiB).
    """
    t0 = time.perf_counter()
    load = {m: {"cpu": 0.0, "mem": 0.0} for m in nodes}
    limits = {
        m: {
            "cpu": headroom_ratio * float(cap["cpu"]),
            "mem": headroom_ratio * float(cap["mem"]),
        }
        for m, cap in nodes.items()
    }
    placement: Dict[str, str] = {}

    for c, need in containers.items():
        c_cpu = float(need["cpu"])
        c_mem = float(need["mem"])
        best_node: Optional[str] = None
        best_score: Optional[float] = None

        for m in nodes:
            rem_cpu = limits[m]["cpu"] - (load[m]["cpu"] + c_cpu)
            rem_mem = limits[m]["mem"] - (load[m]["mem"] + c_mem)
            if rem_cpu >= -1e-9 and rem_mem >= -1e-9:
                score = (max(0.0, rem_cpu) / limits[m]["cpu"]) + (
                    max(0.0, rem_mem) / limits[m]["mem"]
                )
                if best_score is None or score < best_score:
                    best_score = score
                    best_node = m

        if best_node is None:
            return PlacementResult(
                placement=None,
                status="Infeasible",
                objective=None,
                solve_time_sec=time.perf_counter() - t0,
            )

        load[best_node]["cpu"] += c_cpu
        load[best_node]["mem"] += c_mem
        placement[c] = best_node

    return PlacementResult(
        placement=placement,
        status="Heuristic",
        objective=None,
        solve_time_sec=time.perf_counter() - t0,
    )


class Placer:
    """Uniform wrapper around any placement strategy for the simulator and controller."""

    name: str = "base"
    uses_hysteresis: bool = False

    def place(
        self,
        containers: Mapping[str, Mapping[str, Any]],
        nodes: Mapping[str, Mapping[str, float]],
        interference: Optional[Mapping[PairKey, float]] = None,
        current: Optional[Mapping[str, str]] = None,
        locked_containers: Optional[Iterable[str]] = None,
    ) -> PlacementResult:
        raise NotImplementedError


class FirstFitPlacer(Placer):
    name = "first_fit"
    uses_hysteresis = False

    def __init__(self, headroom_ratio: float = 0.80):
        self.headroom_ratio = headroom_ratio

    def place(
        self,
        containers: Mapping[str, Mapping[str, Any]],
        nodes: Mapping[str, Mapping[str, float]],
        interference: Optional[Mapping[PairKey, float]] = None,
        current: Optional[Mapping[str, str]] = None,
        locked_containers: Optional[Iterable[str]] = None,
    ) -> PlacementResult:
        return first_fit_place(containers, nodes, headroom_ratio=self.headroom_ratio)


class BestFitPlacer(Placer):
    name = "best_fit"
    uses_hysteresis = False

    def __init__(self, headroom_ratio: float = 0.80):
        self.headroom_ratio = headroom_ratio

    def place(
        self,
        containers: Mapping[str, Mapping[str, Any]],
        nodes: Mapping[str, Mapping[str, float]],
        interference: Optional[Mapping[PairKey, float]] = None,
        current: Optional[Mapping[str, str]] = None,
        locked_containers: Optional[Iterable[str]] = None,
    ) -> PlacementResult:
        return best_fit_place(containers, nodes, headroom_ratio=self.headroom_ratio)


class ILPPlacer(Placer):
    """Configurable ILP placer supporting full mode and ablation baselines."""

    def __init__(
        self,
        name: str,
        headroom_ratio: float = 0.80,
        w1_nodes: float = 10.0,
        w2_interference: float = 2.0,
        w3_migration: float = 5.0,
        mem_unit_mib: float = 1024.0,
        time_limit_seconds: int = 10,
        uses_hysteresis: bool = True,
    ):
        self.name = name
        self.headroom_ratio = headroom_ratio
        self.w1_nodes = w1_nodes
        self.w2_interference = w2_interference
        self.w3_migration = w3_migration
        self.mem_unit_mib = mem_unit_mib
        self.time_limit_seconds = time_limit_seconds
        self.uses_hysteresis = uses_hysteresis

    def place(
        self,
        containers: Mapping[str, Mapping[str, Any]],
        nodes: Mapping[str, Mapping[str, float]],
        interference: Optional[Mapping[PairKey, float]] = None,
        current: Optional[Mapping[str, str]] = None,
        locked_containers: Optional[Iterable[str]] = None,
    ) -> PlacementResult:
        effective_locks = locked_containers if self.uses_hysteresis else None
        effective_current = current if self.w3_migration > 0.0 else None
        effective_interference = interference if self.w2_interference > 0.0 else {}

        return solve_placement(
            containers=containers,
            nodes=nodes,
            interference=effective_interference,
            current=effective_current,
            locked_containers=effective_locks,
            headroom_ratio=self.headroom_ratio,
            w1_nodes=self.w1_nodes,
            w2_interference=self.w2_interference,
            w3_migration=self.w3_migration,
            mem_unit_mib=self.mem_unit_mib,
            time_limit_seconds=self.time_limit_seconds,
        )


def make_placer(method_name: str, config: Mapping[str, Any]) -> Placer:
    """Instantiate a named placement algorithm from `config.yaml`."""
    headroom = float(config["cluster"]["headroom_ratio"])
    ilp_cfg = config["ilp"]
    weights = ilp_cfg["weights"]
    w1 = float(weights["w1_nodes"])
    w2 = float(weights["w2_interference"])
    w3 = float(weights["w3_migration"])
    mem_unit = float(ilp_cfg.get("migration_mem_unit_mib", 1024.0))
    time_limit = int(ilp_cfg.get("time_limit_seconds", 10))

    if method_name == "first_fit":
        return FirstFitPlacer(headroom_ratio=headroom)
    if method_name == "best_fit":
        return BestFitPlacer(headroom_ratio=headroom)
    if method_name == "ilp_no_interference":
        return ILPPlacer(
            name="ilp_no_interference",
            headroom_ratio=headroom,
            w1_nodes=w1,
            w2_interference=0.0,
            w3_migration=w3,
            mem_unit_mib=mem_unit,
            time_limit_seconds=time_limit,
            uses_hysteresis=True,
        )
    if method_name == "ilp_no_migration":
        return ILPPlacer(
            name="ilp_no_migration",
            headroom_ratio=headroom,
            w1_nodes=w1,
            w2_interference=w2,
            w3_migration=0.0,
            mem_unit_mib=mem_unit,
            time_limit_seconds=time_limit,
            uses_hysteresis=False,
        )
    if method_name == "ilp_full":
        return ILPPlacer(
            name="ilp_full",
            headroom_ratio=headroom,
            w1_nodes=w1,
            w2_interference=w2,
            w3_migration=w3,
            mem_unit_mib=mem_unit,
            time_limit_seconds=time_limit,
            uses_hysteresis=True,
        )

    raise ValueError(f"Unknown method {method_name!r}. Choose from {ALL_METHODS}.")
