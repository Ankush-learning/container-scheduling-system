"""Common Scheduler interface, diagnostics schema, and OurILPScheduler wrapper."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Set

import numpy as np

from src.baselines import make_placer
from src.simulator import demand_exceeds_threshold


@dataclass
class ScheduleDecision:
    """Uniform output returned by every scheduler for a single time step."""

    placement: Optional[Dict[str, str]]
    runtime_sec: float
    status: str
    migrations: List[str]
    native_objective: Optional[float] = None
    diagnostics: Dict[str, Any] = field(default_factory=dict)


class Scheduler:
    """Base interface shared by our proposed ILP and all 5 research baselines."""

    name: str = "base"

    def reset(self, seed: int = 42) -> None:
        """Reset any per-run internal state (history, hysteresis, predictors)."""
        self._seed = int(seed)

    def schedule(
        self,
        containers: Mapping[str, Mapping[str, Any]],
        nodes: Mapping[str, Mapping[str, float]],
        previous_placement: Optional[Mapping[str, str]],
        workload_state: Mapping[str, Any],
    ) -> ScheduleDecision:
        raise NotImplementedError


def compute_migrated_ids(
    previous_placement: Optional[Mapping[str, str]],
    new_placement: Optional[Mapping[str, str]],
) -> List[str]:
    """Return sorted list of container IDs whose assigned node changed."""
    if not previous_placement or not new_placement:
        return []
    return sorted(
        cid
        for cid, node in new_placement.items()
        if cid in previous_placement and previous_placement[cid] != node
    )


def compute_node_loads(
    placement: Mapping[str, str],
    containers: Mapping[str, Mapping[str, Any]],
    nodes: Mapping[str, Mapping[str, float]],
) -> tuple[Dict[str, float], Dict[str, float]]:
    """Return `(cpu_load_by_node, mem_load_by_node)`."""
    cpu_load = {m: 0.0 for m in nodes}
    mem_load = {m: 0.0 for m in nodes}
    for cid, m in placement.items():
        if m in cpu_load and cid in containers:
            cpu_load[m] += float(containers[cid]["cpu"])
            mem_load[m] += float(containers[cid]["mem"])
    return cpu_load, mem_load


def compute_load_imbalance(
    placement: Mapping[str, str],
    containers: Mapping[str, Mapping[str, Any]],
    nodes: Mapping[str, Mapping[str, float]],
) -> tuple[float, float]:
    """Return `(cpu_util_std, mem_util_std)` across all cluster nodes."""
    cpu_load, mem_load = compute_node_loads(placement, containers, nodes)
    cpu_utils = [cpu_load[m] / max(float(nodes[m]["cpu"]), 1e-9) for m in nodes]
    mem_utils = [mem_load[m] / max(float(nodes[m]["mem"]), 1e-9) for m in nodes]
    return float(np.std(cpu_utils)), float(np.std(mem_utils))


class OurILPScheduler(Scheduler):
    """Adapter wrapping the existing `ilp_full` placer with threshold & hysteresis."""

    name = "our_ilp_full"

    def __init__(self, config: Mapping[str, Any]):
        self.cfg = copy.deepcopy(dict(config))
        self.placer = make_placer("ilp_full", self.cfg)
        sim_cfg = self.cfg["simulation"]
        self.change_threshold = float(sim_cfg["change_threshold"])
        self.hysteresis_steps = int(sim_cfg["hysteresis_steps"])
        self._last_opt_demands: Optional[Dict[str, Dict[str, Any]]] = None
        self._last_migrated_step: Dict[str, int] = {}

    def reset(self, seed: int = 42) -> None:
        super().reset(seed)
        self._last_opt_demands = None
        self._last_migrated_step = {}

    def schedule(
        self,
        containers: Mapping[str, Mapping[str, Any]],
        nodes: Mapping[str, Mapping[str, float]],
        previous_placement: Optional[Mapping[str, str]],
        workload_state: Mapping[str, Any],
    ) -> ScheduleDecision:
        step = int(workload_state.get("step", 0))
        pairwise = workload_state.get("pairwise_interference", {})

        if step == 0 or previous_placement is None or self._last_opt_demands is None:
            triggered = True
        else:
            triggered = demand_exceeds_threshold(
                containers, self._last_opt_demands, self.change_threshold
            )

        if not triggered:
            return ScheduleDecision(
                placement=dict(previous_placement),
                runtime_sec=0.0,
                status="Skipped",
                migrations=[],
                native_objective=None,
                diagnostics={"reoptimized": False},
            )

        locked: Set[str] = set()
        if previous_placement is not None and self.hysteresis_steps > 0:
            locked = {
                cid
                for cid, prev_step in self._last_migrated_step.items()
                if (step - prev_step) < self.hysteresis_steps
            }

        res = self.placer.place(
            containers=containers,
            nodes=nodes,
            interference=pairwise,
            current=previous_placement,
            locked_containers=locked,
        )

        if res.placement is None:
            return ScheduleDecision(
                placement=dict(previous_placement) if previous_placement else None,
                runtime_sec=res.solve_time_sec,
                status=res.status,
                migrations=[],
                native_objective=res.objective,
                diagnostics={"reoptimized": True, "infeasible": True},
            )

        migs = compute_migrated_ids(previous_placement, res.placement)
        for cid in migs:
            self._last_migrated_step[cid] = step
        self._last_opt_demands = copy.deepcopy(dict(containers))

        return ScheduleDecision(
            placement=res.placement,
            runtime_sec=res.solve_time_sec,
            status=res.status,
            migrations=migs,
            native_objective=res.objective,
            diagnostics={"reoptimized": True, "locks_relaxed": res.locks_relaxed},
        )
