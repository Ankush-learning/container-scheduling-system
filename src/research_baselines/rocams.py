"""ROCAMS (Rabieyan et al., 2024) — Resource & Energy-Aware Container Placement/Migration MILP.

Independently derived from:
    R. Rabieyan, R. Yahyapour, P. Jahnke / M. Schmidt,
    "Optimization of containerized application deployment in virtualized environments:
    a novel mathematical framework for resource-efficient and energy-aware server infrastructure,"
    The Journal of Supercomputing, Springer, 2024.

Native objective:
    Minimize (1) modelled server power consumption (idle + CPU-linear dynamic power),
             (2) linearized resource utilization disparity across active hosts, and
             (3) container replacement / migration cost.
No pairwise interference term is included in ROCAMS.
"""

from __future__ import annotations

import time
from typing import Any, Dict, Mapping, Optional

import pulp

from src.model import binary_vars, container_migration_cost
from src.research_baselines.base import ScheduleDecision, Scheduler, compute_migrated_ids


def compute_modelled_power_watts(
    placement: Mapping[str, str],
    containers: Mapping[str, Mapping[str, Any]],
    nodes: Mapping[str, Mapping[str, float]],
    p_idle_watts: float = 120.0,
    p_max_watts: float = 250.0,
) -> float:
    """Compute modelled cluster power (Watts) using linear CPU utilization power model."""
    cpu_load = {m: 0.0 for m in nodes}
    active = set(placement.values())
    for cid, m in placement.items():
        if m in cpu_load and cid in containers:
            cpu_load[m] += float(containers[cid]["cpu"])

    total_watts = 0.0
    for m, cap in nodes.items():
        if m in active:
            u = min(1.0, cpu_load[m] / max(float(cap["cpu"]), 1e-9))
            total_watts += p_idle_watts + (p_max_watts - p_idle_watts) * u
    return float(total_watts)


class ROCAMSScheduler(Scheduler):
    """ROCAMS energy-, balance-, and replacement-aware MILP scheduler."""

    name = "rocams_2024"

    def __init__(
        self,
        headroom_ratio: float = 0.80,
        p_idle_watts: float = 120.0,
        p_max_watts: float = 250.0,
        alpha_energy: float = 0.05,
        alpha_balance: float = 15.0,
        alpha_replacement: float = 5.0,
        mem_unit_mib: float = 1024.0,
        time_limit_seconds: int = 2,
        max_milp_containers: int = 25,
    ) -> None:
        self.headroom_ratio = float(headroom_ratio)
        self.p_idle_watts = float(p_idle_watts)
        self.p_max_watts = float(p_max_watts)
        self.alpha_energy = float(alpha_energy)
        self.alpha_balance = float(alpha_balance)
        self.alpha_replacement = float(alpha_replacement)
        self.mem_unit_mib = float(mem_unit_mib)
        self.time_limit_seconds = int(time_limit_seconds)
        self.max_milp_containers = int(max_milp_containers)

    def _greedy_rocams(
        self,
        containers: Mapping[str, Mapping[str, Any]],
        nodes: Mapping[str, Mapping[str, float]],
        previous_placement: Optional[Mapping[str, str]],
    ) -> Optional[Dict[str, str]]:
        """Energy- and replacement-aware greedy fallback for large scales or CBC timeouts."""
        limits = {
            m: {
                "cpu": self.headroom_ratio * float(cap["cpu"]),
                "mem": self.headroom_ratio * float(cap["mem"]),
            }
            for m, cap in nodes.items()
        }
        load = {m: {"cpu": 0.0, "mem": 0.0} for m in nodes}
        members = {m: 0 for m in nodes}
        placement: Dict[str, str] = {}
        unplaced = []

        if previous_placement:
            for cid in containers:
                old_m = previous_placement.get(cid)
                if old_m in nodes:
                    load[old_m]["cpu"] += float(containers[cid]["cpu"])
                    load[old_m]["mem"] += float(containers[cid]["mem"])
                    members[old_m] += 1
                    placement[cid] = old_m
                else:
                    unplaced.append(cid)
            for m in nodes:
                while (
                    load[m]["cpu"] > limits[m]["cpu"] + 1e-9
                    or load[m]["mem"] > limits[m]["mem"] + 1e-9
                ):
                    cands = [c for c, node_m in placement.items() if node_m == m]
                    if not cands:
                        return None
                    evict = min(cands, key=lambda c: (float(containers[c]["mem"]), c))
                    load[m]["cpu"] -= float(containers[evict]["cpu"])
                    load[m]["mem"] -= float(containers[evict]["mem"])
                    members[m] -= 1
                    del placement[evict]
                    unplaced.append(evict)
        else:
            unplaced = sorted(
                containers.keys(),
                key=lambda c: -(float(containers[c]["cpu"]) + float(containers[c]["mem"]) / 1024.0),
            )

        for cid in unplaced:
            c_cpu = float(containers[cid]["cpu"])
            c_mem = float(containers[cid]["mem"])
            mig_cost = container_migration_cost(containers[cid], self.mem_unit_mib)
            old_m = previous_placement.get(cid) if previous_placement else None

            best_m: Optional[str] = None
            best_delta: Optional[float] = None
            for m in nodes:
                if (
                    load[m]["cpu"] + c_cpu > limits[m]["cpu"] + 1e-9
                    or load[m]["mem"] + c_mem > limits[m]["mem"] + 1e-9
                ):
                    continue
                opens = 1.0 if members[m] == 0 else 0.0
                delta_watts = opens * self.p_idle_watts + (
                    (self.p_max_watts - self.p_idle_watts) * (c_cpu / max(float(nodes[m]["cpu"]), 1e-9))
                )
                rep = mig_cost if (old_m is not None and old_m != m) else 0.0
                u_after = (load[m]["cpu"] + c_cpu) / max(float(nodes[m]["cpu"]), 1e-9)
                delta = (
                    self.alpha_energy * delta_watts
                    + self.alpha_balance * u_after
                    + self.alpha_replacement * rep
                )
                if best_delta is None or delta < best_delta:
                    best_delta = delta
                    best_m = m
            if best_m is None:
                return None
            load[best_m]["cpu"] += c_cpu
            load[best_m]["mem"] += c_mem
            members[best_m] += 1
            placement[cid] = best_m

        return placement

    def schedule(
        self,
        containers: Mapping[str, Mapping[str, Any]],
        nodes: Mapping[str, Mapping[str, float]],
        previous_placement: Optional[Mapping[str, str]],
        workload_state: Mapping[str, Any],
    ) -> ScheduleDecision:
        t0 = time.perf_counter()
        if not containers:
            return ScheduleDecision(placement={}, runtime_sec=0.0, status="Optimal", migrations=[])

        if len(containers) > self.max_milp_containers:
            pl = self._greedy_rocams(containers, nodes, previous_placement)
            rt = time.perf_counter() - t0
            if pl is None:
                return ScheduleDecision(placement=None, runtime_sec=rt, status="Infeasible", migrations=[])
            watts = compute_modelled_power_watts(pl, containers, nodes, self.p_idle_watts, self.p_max_watts)
            return ScheduleDecision(
                placement=pl,
                runtime_sec=rt,
                status="GreedyFallback",
                migrations=compute_migrated_ids(previous_placement, pl),
                native_objective=self.alpha_energy * watts,
                diagnostics={"modelled_power_watts": watts},
            )

        cids = list(containers.keys())
        nids = list(nodes.keys())
        prob = pulp.LpProblem("rocams_milp", pulp.LpMinimize)

        x = binary_vars("x", cids, nids)
        y = binary_vars("y", nids)
        r = (
            binary_vars("r", [c for c in cids if previous_placement and c in previous_placement])
            if previous_placement
            else {}
        )
        u = {m: pulp.LpVariable(f"u_{m}", lowBound=0.0, upBound=1.0) for m in nids}
        d_max = pulp.LpVariable("d_max", lowBound=0.0, upBound=1.0)

        total_cpu_req = sum(float(containers[c]["cpu"]) for c in cids)
        total_cpu_cap = sum(float(nodes[m]["cpu"]) for m in nids)
        mean_u = total_cpu_req / max(total_cpu_cap, 1e-9)

        power_expr = pulp.lpSum(
            self.p_idle_watts * y[m] + (self.p_max_watts - self.p_idle_watts) * u[m]
            for m in nids
        )
        rep_expr = (
            pulp.lpSum(
                container_migration_cost(containers[c], self.mem_unit_mib) * r[c] for c in r
            )
            if r
            else 0.0
        )

        prob += (
            self.alpha_energy * power_expr
            + self.alpha_balance * d_max
            + self.alpha_replacement * rep_expr
        )

        for c in cids:
            prob += pulp.lpSum(x[c][m] for m in nids) == 1, f"assign_{c}"

        for m in nids:
            cap_cpu = self.headroom_ratio * float(nodes[m]["cpu"])
            cap_mem = self.headroom_ratio * float(nodes[m]["mem"])
            prob += (
                pulp.lpSum(float(containers[c]["cpu"]) * x[c][m] for c in cids) <= cap_cpu * y[m]
            ), f"cpu_{m}"
            prob += (
                pulp.lpSum(float(containers[c]["mem"]) * x[c][m] for c in cids) <= cap_mem * y[m]
            ), f"mem_{m}"
            prob += (
                u[m] == pulp.lpSum(float(containers[c]["cpu"]) * x[c][m] for c in cids) / max(float(nodes[m]["cpu"]), 1e-9)
            ), f"util_{m}"
            # Linearized imbalance across active hosts
            prob += u[m] - mean_u <= d_max + (1.0 - y[m]), f"bal_hi_{m}"
            prob += mean_u - u[m] <= d_max + (1.0 - y[m]), f"bal_lo_{m}"

        for c in r:
            prev_m = previous_placement[c]  # type: ignore[index]
            if prev_m in nids:
                prob += r[c] >= 1 - x[c][prev_m], f"rep_{c}"

        solver = pulp.PULP_CBC_CMD(msg=False, timeLimit=self.time_limit_seconds)
        prob.solve(solver)
        rt = time.perf_counter() - t0
        raw_status = pulp.LpStatus.get(prob.status, str(prob.status))

        placement: Optional[Dict[str, str]] = {}
        for c in cids:
            chosen = [m for m in nids if (pulp.value(x[c][m]) or 0.0) > 0.5]
            if len(chosen) != 1:
                placement = None
                break
            placement[c] = chosen[0]

        if placement is None:
            placement = self._greedy_rocams(containers, nodes, previous_placement)
            rt = time.perf_counter() - t0
            if placement is None:
                return ScheduleDecision(
                    placement=None, runtime_sec=rt, status=raw_status, migrations=[]
                )
            watts = compute_modelled_power_watts(
                placement, containers, nodes, self.p_idle_watts, self.p_max_watts
            )
            return ScheduleDecision(
                placement=placement,
                runtime_sec=rt,
                status="GreedyFallback",
                migrations=compute_migrated_ids(previous_placement, placement),
                native_objective=self.alpha_energy * watts,
                diagnostics={"modelled_power_watts": watts},
            )

        watts = compute_modelled_power_watts(
            placement, containers, nodes, self.p_idle_watts, self.p_max_watts
        )
        return ScheduleDecision(
            placement=placement,
            runtime_sec=rt,
            status=raw_status,
            migrations=compute_migrated_ids(previous_placement, placement),
            native_objective=float(pulp.value(prob.objective)),
            diagnostics={"modelled_power_watts": watts},
        )
