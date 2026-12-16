"""Yan et al. (2022) — Chance-Constrained Stochastic Bin Packing (UCaC).

Reproduction with documented adaptations (Class B) of:
    J. Yan, Y. Lu, L. Chen, et al.,
    "Solving the Batch Stochastic Bin Packing Problem in Cloud:
    A Chance-Constrained Optimization Approach,"
    KDD 2022 / arXiv:2207.11122.

Core formulation:
    UCaC_m(alpha) = mu_m + Phi^{-1}(alpha) * sqrt(sum_{c in m} sigma_c^2) <= C_m
    Objective: Minimize Cluster UCaC = sum_{m} UCaC_m(alpha) via UCaC Best Fit.
"""

from __future__ import annotations

import math
import time
from typing import Any, Dict, List, Mapping, Optional

import numpy as np
from scipy.stats import norm

from src.research_baselines.base import (
    ScheduleDecision,
    Scheduler,
    compute_migrated_ids,
)


def _node_ucac(
    members: List[str],
    stats: Mapping[str, Dict[str, float]],
    z_alpha: float,
) -> tuple[float, float]:
    """Return `(ucac_cpu, ucac_mem)` for a node hosting `members`."""
    mu_cpu = sum(stats[c]["mu_cpu"] for c in members)
    mu_mem = sum(stats[c]["mu_mem"] for c in members)
    var_cpu = sum(stats[c]["var_cpu"] for c in members)
    var_mem = sum(stats[c]["var_mem"] for c in members)
    return mu_cpu + z_alpha * math.sqrt(var_cpu), mu_mem + z_alpha * math.sqrt(var_mem)


class YanStochasticScheduler(Scheduler):
    """Chance-constrained UCaC Best Fit scheduler (Yan et al., 2022)."""

    name = "yan_2022"

    def __init__(
        self,
        confidence_alpha: float = 0.95,
        prior_cv: float = 0.10,
        window_size: int = 20,
    ) -> None:
        self.confidence_alpha = float(confidence_alpha)
        self.z_alpha = float(norm.ppf(self.confidence_alpha))
        self.prior_cv = float(prior_cv)
        self.window_size = int(window_size)

    def _estimate_container_stats(
        self,
        containers: Mapping[str, Mapping[str, Any]],
        history: List[Mapping[str, Mapping[str, Any]]],
    ) -> Dict[str, Dict[str, float]]:
        """Estimate (mu, variance) strictly from causal observation history [0..t]."""
        recent = history[-self.window_size :] if history else []
        stats: Dict[str, Dict[str, float]] = {}
        for c, spec in containers.items():
            cur_cpu = float(spec["cpu"])
            cur_mem = float(spec["mem"])
            cpus = [float(snap[c]["cpu"]) for snap in recent if c in snap]
            mems = [float(snap[c]["mem"]) for snap in recent if c in snap]
            if not cpus:
                cpus = [cur_cpu]
            if not mems:
                mems = [cur_mem]

            mu_cpu = float(np.mean(cpus))
            mu_mem = float(np.mean(mems))
            if len(cpus) >= 2:
                sd_cpu = max(float(np.std(cpus, ddof=1)), self.prior_cv * mu_cpu * 0.5)
                sd_mem = max(float(np.std(mems, ddof=1)), self.prior_cv * mu_mem * 0.5)
            else:
                sd_cpu = self.prior_cv * mu_cpu
                sd_mem = self.prior_cv * mu_mem

            stats[c] = {
                "mu_cpu": mu_cpu,
                "mu_mem": mu_mem,
                "var_cpu": sd_cpu * sd_cpu,
                "var_mem": sd_mem * sd_mem,
            }
        return stats

    def schedule(
        self,
        containers: Mapping[str, Mapping[str, Any]],
        nodes: Mapping[str, Mapping[str, float]],
        previous_placement: Optional[Mapping[str, str]],
        workload_state: Mapping[str, Any],
    ) -> ScheduleDecision:
        t0 = time.perf_counter()
        history = list(workload_state.get("history", []))
        stats = self._estimate_container_stats(containers, history)

        members: Dict[str, List[str]] = {m: [] for m in nodes}
        placement: Dict[str, str] = {}
        unplaced: List[str] = []

        if previous_placement:
            for c in containers:
                old_m = previous_placement.get(c)
                if old_m in nodes:
                    members[old_m].append(c)
                    placement[c] = old_m
                else:
                    unplaced.append(c)

            # Evict only from nodes violating the chance constraint UCaC(alpha) <= C_m
            for m in nodes:
                cap_cpu = float(nodes[m]["cpu"])
                cap_mem = float(nodes[m]["mem"])
                while members[m]:
                    u_cpu, u_mem = _node_ucac(members[m], stats, self.z_alpha)
                    if u_cpu <= cap_cpu + 1e-9 and u_mem <= cap_mem + 1e-9:
                        break
                    evict = min(members[m], key=lambda c: (float(containers[c]["mem"]), c))
                    members[m].remove(evict)
                    del placement[evict]
                    unplaced.append(evict)
        else:
            unplaced = list(containers.keys())

        # Sort unplaced by descending UCaC footprint
        unplaced.sort(
            key=lambda c: -(
                stats[c]["mu_cpu"]
                + self.z_alpha * math.sqrt(stats[c]["var_cpu"])
                + (stats[c]["mu_mem"] + self.z_alpha * math.sqrt(stats[c]["var_mem"])) / 1024.0
            )
        )

        # UCaC Best Fit: place on feasible node minimizing marginal Cluster UCaC increase
        for c in unplaced:
            best_m: Optional[str] = None
            best_score: Optional[float] = None

            for m in nodes:
                cap_cpu = float(nodes[m]["cpu"])
                cap_mem = float(nodes[m]["mem"])
                before_cpu, before_mem = _node_ucac(members[m], stats, self.z_alpha)
                cand_members = members[m] + [c]
                after_cpu, after_mem = _node_ucac(cand_members, stats, self.z_alpha)

                if after_cpu > cap_cpu + 1e-9 or after_mem > cap_mem + 1e-9:
                    continue

                # Marginal UCaC growth + tightest remaining capacity tie-breaker
                delta_ucac = ((after_cpu - before_cpu) / max(cap_cpu, 1e-9)) + (
                    (after_mem - before_mem) / max(cap_mem, 1e-9)
                )
                rem = ((cap_cpu - after_cpu) / max(cap_cpu, 1e-9)) + (
                    (cap_mem - after_mem) / max(cap_mem, 1e-9)
                )
                score = delta_ucac + 0.05 * rem
                if best_score is None or score < best_score:
                    best_score = score
                    best_m = m

            if best_m is None:
                return ScheduleDecision(
                    placement=None,
                    runtime_sec=time.perf_counter() - t0,
                    status="Infeasible",
                    migrations=[],
                    diagnostics={"chance_constraint_satisfied": False},
                )

            members[best_m].append(c)
            placement[c] = best_m

        # Compute Cluster UCaC and verify chance constraint satisfaction
        cluster_ucac_cpu = 0.0
        chance_ok = True
        for m in nodes:
            u_cpu, u_mem = _node_ucac(members[m], stats, self.z_alpha)
            cluster_ucac_cpu += u_cpu
            if u_cpu > float(nodes[m]["cpu"]) + 1e-9 or u_mem > float(nodes[m]["mem"]) + 1e-9:
                chance_ok = False

        return ScheduleDecision(
            placement=placement,
            runtime_sec=time.perf_counter() - t0,
            status="UCaCBesFit",
            migrations=compute_migrated_ids(previous_placement, placement),
            native_objective=round(cluster_ucac_cpu, 6),
            diagnostics={
                "cluster_ucac_cpu": round(cluster_ucac_cpu, 6),
                "confidence_alpha": self.confidence_alpha,
                "chance_constraint_satisfied": chance_ok,
            },
        )
