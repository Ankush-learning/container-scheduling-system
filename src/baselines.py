"""Baseline and full placement algorithms sharing a common interface.

Included methods:
- first_fit: places each container on the first node with enough remaining headroom.
- best_fit: places each container on the feasible node with tightest remaining headroom.
- ilp_no_interference: ILP ablation with w2 = 0 (ignores pairwise interference).
- ilp_no_migration: ILP ablation with w3 = 0 and no hysteresis (ignores migration cost).
- ilp_full: full dynamic, interference-aware, migration-aware ILP.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, Iterable, Mapping, Optional, Set

from src.model import (
    PairKey,
    PlacementResult,
    container_migration_cost,
    solve_placement,
)

logger = logging.getLogger(__name__)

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


def _pair_penalty(interference: Mapping[PairKey, float], a: str, b: str) -> float:
    """Symmetric lookup of pairwise interference penalty between containers a and b."""
    if (a, b) in interference:
        return float(interference[(a, b)])
    if (b, a) in interference:
        return float(interference[(b, a)])
    return 0.0


def greedy_fallback_place(
    containers: Mapping[str, Mapping[str, Any]],
    nodes: Mapping[str, Mapping[str, float]],
    interference: Optional[Mapping[PairKey, float]] = None,
    current: Optional[Mapping[str, str]] = None,
    locked_containers: Optional[Iterable[str]] = None,
    headroom_ratio: float = 0.80,
    w1_nodes: float = 10.0,
    w2_interference: float = 2.0,
    w3_migration: float = 5.0,
    mem_unit_mib: float = 1024.0,
) -> PlacementResult:
    """Objective-aware greedy fallback for scales where exact ILP is too slow.

    Strategy:
    1. Pin hysteresis-locked containers onto their current nodes (relaxing locks
       if pinning them would violate node headroom).
    2. Sort remaining containers by descending normalized resource size (CPU + mem).
    3. For each container, pick the feasible node (within headroom) that minimizes
       the exact incremental ILP objective:
           w1 * (opens_new_node)
         + w2 * sum(interference(c, u) for u already on node)
         + w3 * (migration_cost(c) if moved from current node else 0)
    """
    t0 = time.perf_counter()
    inter = interference or {}
    locks: Set[str] = set(locked_containers) if locked_containers else set()

    if not containers:
        return PlacementResult(placement={}, status="GreedyFallback", objective=0.0, solve_time_sec=0.0)

    limits = {
        m: {
            "cpu": headroom_ratio * float(cap["cpu"]),
            "mem": headroom_ratio * float(cap["mem"]),
        }
        for m, cap in nodes.items()
    }
    ref_cpu = min(float(cap["cpu"]) for cap in nodes.values())
    ref_mem = min(float(cap["mem"]) for cap in nodes.values())

    def _try_greedy(use_locks: Set[str]) -> Optional[Dict[str, str]]:
        load = {m: {"cpu": 0.0, "mem": 0.0} for m in nodes}
        node_members: Dict[str, list[str]] = {m: [] for m in nodes}
        placement: Dict[str, str] = {}

        # 1. Place locked containers on their current nodes
        for c in containers:
            if c in use_locks and current and current.get(c) in nodes:
                m = current[c]
                c_cpu = float(containers[c]["cpu"])
                c_mem = float(containers[c]["mem"])
                if (
                    load[m]["cpu"] + c_cpu <= limits[m]["cpu"] + 1e-9
                    and load[m]["mem"] + c_mem <= limits[m]["mem"] + 1e-9
                ):
                    load[m]["cpu"] += c_cpu
                    load[m]["mem"] += c_mem
                    node_members[m].append(c)
                    placement[c] = m
                else:
                    return None

        # 2. Sort remaining containers by descending size (breaks ties deterministically by ID)
        remaining = [c for c in containers if c not in placement]
        remaining.sort(
            key=lambda c: (
                -(float(containers[c]["cpu"]) / ref_cpu + float(containers[c]["mem"]) / ref_mem),
                c,
            )
        )

        # 3. Assign each container to the feasible node minimizing incremental objective
        for c in remaining:
            c_cpu = float(containers[c]["cpu"])
            c_mem = float(containers[c]["mem"])
            mig_cost = container_migration_cost(containers[c], mem_unit_mib=mem_unit_mib)
            old_node = current.get(c) if current else None

            best_node: Optional[str] = None
            best_delta: Optional[float] = None

            for m in nodes:
                if (
                    load[m]["cpu"] + c_cpu > limits[m]["cpu"] + 1e-9
                    or load[m]["mem"] + c_mem > limits[m]["mem"] + 1e-9
                ):
                    continue

                opens_node = 1.0 if not node_members[m] else 0.0
                added_interf = (
                    sum(_pair_penalty(inter, c, u) for u in node_members[m])
                    if w2_interference > 0.0
                    else 0.0
                )
                moved = (
                    mig_cost
                    if (w3_migration > 0.0 and old_node is not None and old_node != m)
                    else 0.0
                )
                delta = (
                    float(w1_nodes) * opens_node
                    + float(w2_interference) * added_interf
                    + float(w3_migration) * moved
                )

                if best_delta is None or delta < best_delta - 1e-12:
                    best_delta = delta
                    best_node = m

            if best_node is None:
                return None

            load[best_node]["cpu"] += c_cpu
            load[best_node]["mem"] += c_mem
            node_members[best_node].append(c)
            placement[c] = best_node

        return placement

    locks_relaxed = False
    placement = _try_greedy(locks)
    if placement is None and locks:
        locks_relaxed = True
        placement = _try_greedy(set())

    solve_time = time.perf_counter() - t0
    if placement is None:
        return PlacementResult(
            placement=None,
            status="Infeasible",
            objective=None,
            solve_time_sec=solve_time,
            locks_relaxed=locks_relaxed,
        )

    # Compute exact ILP objective value of the greedy solution for fair comparison
    nodes_used = len(set(placement.values()))
    total_interf = 0.0
    if w2_interference > 0.0:
        for (a, b), pen in inter.items():
            if pen > 0.0 and a in placement and b in placement and placement[a] == placement[b]:
                total_interf += float(pen)
    total_mig = 0.0
    if w3_migration > 0.0 and current:
        for c, m in placement.items():
            if current.get(c) is not None and current[c] != m:
                total_mig += container_migration_cost(containers[c], mem_unit_mib=mem_unit_mib)

    obj = float(w1_nodes) * nodes_used + float(w2_interference) * total_interf + float(w3_migration) * total_mig
    return PlacementResult(
        placement=placement,
        status="GreedyFallback",
        objective=obj,
        solve_time_sec=solve_time,
        locks_relaxed=locks_relaxed,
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
    """Configurable ILP placer supporting full mode, ablations, and greedy fallback."""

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
        fallback_enabled: bool = True,
        max_ilp_containers: Optional[int] = 25,
        fallback_on_timeout: bool = True,
    ):
        self.name = name
        self.headroom_ratio = headroom_ratio
        self.w1_nodes = w1_nodes
        self.w2_interference = w2_interference
        self.w3_migration = w3_migration
        self.mem_unit_mib = mem_unit_mib
        self.time_limit_seconds = time_limit_seconds
        self.uses_hysteresis = uses_hysteresis
        self.fallback_enabled = fallback_enabled
        self.max_ilp_containers = max_ilp_containers
        self.fallback_on_timeout = fallback_on_timeout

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

        # Scale-based greedy fallback when exact ILP exceeds practical container count
        if (
            self.fallback_enabled
            and self.max_ilp_containers is not None
            and len(containers) > self.max_ilp_containers
        ):
            logger.info(
                "Using greedy fallback for %s (containers=%d > max_ilp_containers=%d)",
                self.name,
                len(containers),
                self.max_ilp_containers,
            )
            return greedy_fallback_place(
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
            )

        res = solve_placement(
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

        # Timeout/failure fallback if ILP produced no feasible placement
        if res.placement is None and self.fallback_enabled and self.fallback_on_timeout:
            logger.warning(
                "ILP returned no feasible placement for %s (status=%s); running greedy fallback.",
                self.name,
                res.status,
            )
            fb = greedy_fallback_place(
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
            )
            fb.solve_time_sec += res.solve_time_sec
            return fb

        return res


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

    fb_cfg = ilp_cfg.get("greedy_fallback", {})
    fb_enabled = bool(fb_cfg.get("enabled", True))
    max_ilp_containers = fb_cfg.get("max_ilp_containers", 25)
    max_ilp_containers = int(max_ilp_containers) if max_ilp_containers is not None else None
    fb_on_timeout = bool(fb_cfg.get("fallback_on_timeout", True))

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
            fallback_enabled=fb_enabled,
            max_ilp_containers=max_ilp_containers,
            fallback_on_timeout=fb_on_timeout,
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
            fallback_enabled=fb_enabled,
            max_ilp_containers=max_ilp_containers,
            fallback_on_timeout=fb_on_timeout,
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
            fallback_enabled=fb_enabled,
            max_ilp_containers=max_ilp_containers,
            fallback_on_timeout=fb_on_timeout,
        )

    raise ValueError(f"Unknown method {method_name!r}. Choose from {ALL_METHODS}.")
