"""Two-Stage Container Management (Zhang et al., FGCS 2022).

Reproduction with documented adaptations (Class B) of:
    W. Zhang, L. Chen, J. Luo, J. Liu,
    "A two-stage container management in the cloud for optimizing the load balancing
    and migration cost," Future Generation Computer Systems, Vol. 135, pp. 303-314, 2022.

Stages:
    Stage 1 (BACP): Balance-Aware Container Placement minimizing cluster utilization variance.
    Stage 2 (ATCM): Adaptive Threshold Container Migration triggered only when node utilization
                    exceeds adaptive thresholds or capacity limits, minimizing migration cost.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Mapping, Optional

import numpy as np

from src.model import container_migration_cost
from src.research_baselines.base import (
    ScheduleDecision,
    Scheduler,
    compute_migrated_ids,
)


def _node_util_vector(
    load: Mapping[str, Mapping[str, float]],
    nodes: Mapping[str, Mapping[str, float]],
) -> Dict[str, float]:
    return {
        m: 0.5
        * (
            load[m]["cpu"] / max(float(nodes[m]["cpu"]), 1e-9)
            + load[m]["mem"] / max(float(nodes[m]["mem"]), 1e-9)
        )
        for m in nodes
    }


def _util_variance(utils: Mapping[str, float]) -> float:
    vals = list(utils.values())
    return float(np.var(vals)) if vals else 0.0


class TwoStageScheduler(Scheduler):
    """Two-stage BACP + ATCM scheduler (Zhang et al., 2022)."""

    name = "two_stage_2022"

    def __init__(
        self,
        headroom_ratio: float = 0.80,
        base_upper_threshold: float = 0.70,
        sigma_k: float = 1.0,
        mem_unit_mib: float = 1024.0,
    ) -> None:
        self.headroom_ratio = float(headroom_ratio)
        self.base_upper_threshold = float(base_upper_threshold)
        self.sigma_k = float(sigma_k)
        self.mem_unit_mib = float(mem_unit_mib)

    def _stage1_bacp(
        self,
        to_place: List[str],
        containers: Mapping[str, Mapping[str, Any]],
        nodes: Mapping[str, Mapping[str, float]],
        limits: Mapping[str, Mapping[str, float]],
        load: Dict[str, Dict[str, float]],
        placement: Dict[str, str],
    ) -> bool:
        """Stage 1: Balance-Aware Container Placement minimizing cluster utilization variance."""
        ordered = sorted(
            to_place,
            key=lambda c: -(float(containers[c]["cpu"]) + float(containers[c]["mem"]) / 1024.0),
        )
        for c in ordered:
            c_cpu = float(containers[c]["cpu"])
            c_mem = float(containers[c]["mem"])
            best_m: Optional[str] = None
            best_var: Optional[float] = None

            for m in nodes:
                if (
                    load[m]["cpu"] + c_cpu > limits[m]["cpu"] + 1e-9
                    or load[m]["mem"] + c_mem > limits[m]["mem"] + 1e-9
                ):
                    continue
                load[m]["cpu"] += c_cpu
                load[m]["mem"] += c_mem
                var = _util_variance(_node_util_vector(load, nodes))
                load[m]["cpu"] -= c_cpu
                load[m]["mem"] -= c_mem

                if best_var is None or var < best_var - 1e-12:
                    best_var = var
                    best_m = m

            if best_m is None:
                return False
            load[best_m]["cpu"] += c_cpu
            load[best_m]["mem"] += c_mem
            placement[c] = best_m
        return True

    def _stage2_atcm(
        self,
        containers: Mapping[str, Mapping[str, Any]],
        nodes: Mapping[str, Mapping[str, float]],
        limits: Mapping[str, Mapping[str, float]],
        load: Dict[str, Dict[str, float]],
        placement: Dict[str, str],
    ) -> bool:
        """Stage 2: Adaptive Threshold Container Migration."""
        utils = _node_util_vector(load, nodes)
        mean_u = float(np.mean(list(utils.values())))
        std_u = float(np.std(list(utils.values())))
        upper_thresh = min(
            self.headroom_ratio,
            max(self.base_upper_threshold, mean_u + self.sigma_k * std_u),
        )

        # Identify overloaded nodes (above adaptive upper threshold or hard headroom)
        overloaded = [
            m
            for m in nodes
            if utils[m] > upper_thresh + 1e-9
            or load[m]["cpu"] > limits[m]["cpu"] + 1e-9
            or load[m]["mem"] > limits[m]["mem"] + 1e-9
        ]
        if not overloaded:
            return True

        evicted: List[str] = []
        for m in overloaded:
            while (
                _node_util_vector(load, nodes)[m] > upper_thresh + 1e-9
                or load[m]["cpu"] > limits[m]["cpu"] + 1e-9
                or load[m]["mem"] > limits[m]["mem"] + 1e-9
            ):
                members = [c for c, nm in placement.items() if nm == m]
                if not members:
                    break
                # Choose container with lowest migration cost first
                cand = min(
                    members,
                    key=lambda c: (container_migration_cost(containers[c], self.mem_unit_mib), c),
                )
                c_cpu = float(containers[cand]["cpu"])
                c_mem = float(containers[cand]["mem"])

                # Try direct migration to a balanced target node
                best_target: Optional[str] = None
                best_var: Optional[float] = None
                for target in nodes:
                    if target == m:
                        continue
                    if (
                        load[target]["cpu"] + c_cpu > limits[target]["cpu"] + 1e-9
                        or load[target]["mem"] + c_mem > limits[target]["mem"] + 1e-9
                    ):
                        continue
                    load[m]["cpu"] -= c_cpu
                    load[m]["mem"] -= c_mem
                    load[target]["cpu"] += c_cpu
                    load[target]["mem"] += c_mem
                    target_u = _node_util_vector(load, nodes)[target]
                    var = _util_variance(_node_util_vector(load, nodes))
                    load[target]["cpu"] -= c_cpu
                    load[target]["mem"] -= c_mem
                    load[m]["cpu"] += c_cpu
                    load[m]["mem"] += c_mem

                    if target_u <= upper_thresh + 1e-9 or (
                        load[m]["cpu"] > limits[m]["cpu"] + 1e-9
                        or load[m]["mem"] > limits[m]["mem"] + 1e-9
                    ):
                        if best_var is None or var < best_var:
                            best_var = var
                            best_target = target

                if best_target is not None:
                    load[m]["cpu"] -= c_cpu
                    load[m]["mem"] -= c_mem
                    load[best_target]["cpu"] += c_cpu
                    load[best_target]["mem"] += c_mem
                    placement[cand] = best_target
                else:
                    # Only force eviction if hard capacity is violated
                    if (
                        load[m]["cpu"] > limits[m]["cpu"] + 1e-9
                        or load[m]["mem"] > limits[m]["mem"] + 1e-9
                    ):
                        load[m]["cpu"] -= c_cpu
                        load[m]["mem"] -= c_mem
                        del placement[cand]
                        evicted.append(cand)
                    else:
                        break

        if evicted:
            return self._stage1_bacp(evicted, containers, nodes, limits, load, placement)
        return True

    def schedule(
        self,
        containers: Mapping[str, Mapping[str, Any]],
        nodes: Mapping[str, Mapping[str, float]],
        previous_placement: Optional[Mapping[str, str]],
        workload_state: Mapping[str, Any],
    ) -> ScheduleDecision:
        t0 = time.perf_counter()
        limits = {
            m: {
                "cpu": self.headroom_ratio * float(cap["cpu"]),
                "mem": self.headroom_ratio * float(cap["mem"]),
            }
            for m, cap in nodes.items()
        }
        load = {m: {"cpu": 0.0, "mem": 0.0} for m in nodes}
        placement: Dict[str, str] = {}
        unplaced: List[str] = []

        if previous_placement:
            for c in containers:
                old_m = previous_placement.get(c)
                if old_m in nodes:
                    load[old_m]["cpu"] += float(containers[c]["cpu"])
                    load[old_m]["mem"] += float(containers[c]["mem"])
                    placement[c] = old_m
                else:
                    unplaced.append(c)
        else:
            unplaced = list(containers.keys())

        t_s1_start = time.perf_counter()
        ok1 = True
        if unplaced:
            ok1 = self._stage1_bacp(unplaced, containers, nodes, limits, load, placement)
        stage1_sec = time.perf_counter() - t_s1_start

        t_s2_start = time.perf_counter()
        ok2 = self._stage2_atcm(containers, nodes, limits, load, placement) if ok1 else False
        stage2_sec = time.perf_counter() - t_s2_start

        rt = time.perf_counter() - t0
        if not (ok1 and ok2):
            return ScheduleDecision(
                placement=None,
                runtime_sec=rt,
                status="Infeasible",
                migrations=[],
                diagnostics={
                    "stage1_time_sec": round(stage1_sec, 6),
                    "stage2_time_sec": round(stage2_sec, 6),
                },
            )

        var = _util_variance(_node_util_vector(load, nodes))
        return ScheduleDecision(
            placement=placement,
            runtime_sec=rt,
            status="TwoStageComplete",
            migrations=compute_migrated_ids(previous_placement, placement),
            native_objective=var,
            diagnostics={
                "stage1_time_sec": round(stage1_sec, 6),
                "stage2_time_sec": round(stage2_sec, 6),
                "utilization_variance": round(var, 6),
            },
        )
