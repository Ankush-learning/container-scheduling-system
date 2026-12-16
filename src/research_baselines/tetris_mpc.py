"""Tetris (Xu et al., IEEE TSC 2024) — Proactive Predictive MPC Container Scheduler.

Reproduction with documented adaptations (Class B) of:
    F. Xu, X. Shen, S. Lin, L. Chen, Z. Zhou, F. Xiao, F. Liu,
    "Tetris: Proactive Container Scheduling for Long-Term Load Balancing in Shared Clusters,"
    IEEE Transactions on Services Computing, Vol. 17, No. 5, Sept.-Oct. 2024.

Core mechanisms:
    1. Causal Holt Double Exponential Smoothing resource predictor (level + trend)
       using strictly historical observations [0..t] (no future ground-truth access).
    2. Receding-horizon Model Predictive Control (MPC) over planning window W:
       jointly minimizes multi-step load imbalance and migration cost, then applies
       ONLY the first step (tau = 0) before replanning at t + 1.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Mapping, Optional

import numpy as np
import pulp

from src.model import binary_vars, container_migration_cost
from src.research_baselines.base import (
    ScheduleDecision,
    Scheduler,
    compute_migrated_ids,
)


class HoltResourcePredictor:
    """Online causal Holt linear trend predictor for container CPU and memory."""

    def __init__(self, alpha_level: float = 0.45, beta_trend: float = 0.25) -> None:
        self.alpha = float(alpha_level)
        self.beta = float(beta_trend)
        self._state: Dict[str, Dict[str, float]] = {}

    def reset(self) -> None:
        self._state = {}

    def update_and_forecast(
        self,
        containers: Mapping[str, Mapping[str, Any]],
        horizon: int,
    ) -> List[Dict[str, Dict[str, float]]]:
        """Update predictor with current observation (tau=0) and forecast tau=1..horizon-1."""
        forecasts: List[Dict[str, Dict[str, float]]] = []
        # tau = 0 uses actual current observation
        forecasts.append(
            {
                c: {"cpu": float(spec["cpu"]), "mem": float(spec["mem"])}
                for c, spec in containers.items()
            }
        )

        # Update Holt level & trend for each container
        for c, spec in containers.items():
            u_cpu = float(spec["cpu"])
            u_mem = float(spec["mem"])
            if c not in self._state:
                self._state[c] = {
                    "l_cpu": u_cpu,
                    "b_cpu": 0.0,
                    "l_mem": u_mem,
                    "b_mem": 0.0,
                }
            else:
                st = self._state[c]
                prev_l_cpu = st["l_cpu"]
                prev_l_mem = st["l_mem"]
                l_cpu = self.alpha * u_cpu + (1.0 - self.alpha) * (prev_l_cpu + st["b_cpu"])
                b_cpu = self.beta * (l_cpu - prev_l_cpu) + (1.0 - self.beta) * st["b_cpu"]
                l_mem = self.alpha * u_mem + (1.0 - self.alpha) * (prev_l_mem + st["b_mem"])
                b_mem = self.beta * (l_mem - prev_l_mem) + (1.0 - self.beta) * st["b_mem"]
                st["l_cpu"] = l_cpu
                st["b_cpu"] = b_cpu
                st["l_mem"] = l_mem
                st["b_mem"] = b_mem

        for tau in range(1, horizon):
            step_pred: Dict[str, Dict[str, float]] = {}
            for c in containers:
                st = self._state[c]
                # Damped linear trend prevents unbounded extrapolation on bursts
                damp = sum(0.8**k for k in range(1, tau + 1))
                p_cpu = max(0.05, st["l_cpu"] + damp * st["b_cpu"])
                p_mem = max(32.0, st["l_mem"] + damp * st["b_mem"])
                step_pred[c] = {"cpu": round(p_cpu, 4), "mem": round(p_mem, 2)}
            forecasts.append(step_pred)

        return forecasts


class TetrisMPCScheduler(Scheduler):
    """Predictive MPC container scheduler (Xu et al., TSC 2024)."""

    name = "tetris_2024"

    def __init__(
        self,
        horizon: int = 3,
        headroom_ratio: float = 0.80,
        alpha_balance: float = 15.0,
        beta_migration: float = 5.0,
        mem_unit_mib: float = 1024.0,
        time_limit_seconds: int = 2,
        max_milp_containers: int = 15,
    ) -> None:
        self.horizon = max(1, int(horizon))
        self.headroom_ratio = float(headroom_ratio)
        self.alpha_balance = float(alpha_balance)
        self.beta_migration = float(beta_migration)
        self.mem_unit_mib = float(mem_unit_mib)
        self.time_limit_seconds = int(time_limit_seconds)
        self.max_milp_containers = int(max_milp_containers)
        self.predictor = HoltResourcePredictor()
        self._last_step1_forecast: Optional[Dict[str, Dict[str, float]]] = None

    def reset(self, seed: int = 42) -> None:
        super().reset(seed)
        self.predictor.reset()
        self._last_step1_forecast = None

    def _solve_mpc_milp(
        self,
        forecasts: List[Dict[str, Dict[str, float]]],
        nodes: Mapping[str, Mapping[str, float]],
        previous_placement: Optional[Mapping[str, str]],
    ) -> tuple[Optional[Dict[str, str]], Optional[float], str]:
        cids = list(forecasts[0].keys())
        nids = list(nodes.keys())
        W = len(forecasts)

        prob = pulp.LpProblem("tetris_mpc", pulp.LpMinimize)
        x = binary_vars("x", range(W), cids, nids)
        z = binary_vars("z", range(W), cids)
        d_max = [pulp.LpVariable(f"dmax_{tau}", lowBound=0.0, upBound=1.0) for tau in range(W)]

        obj_terms = []
        for tau in range(W):
            f = forecasts[tau]
            total_cpu_req = sum(f[c]["cpu"] for c in cids)
            total_cpu_cap = sum(float(nodes[m]["cpu"]) for m in nids)
            mean_u = total_cpu_req / max(total_cpu_cap, 1e-9)

            for c in cids:
                prob += pulp.lpSum(x[tau][c][m] for m in nids) == 1, f"assign_{tau}_{c}"

            for m in nids:
                cap_cpu = self.headroom_ratio * float(nodes[m]["cpu"])
                cap_mem = self.headroom_ratio * float(nodes[m]["mem"])
                u_expr = pulp.lpSum(f[c]["cpu"] * x[tau][c][m] for c in cids) / max(
                    float(nodes[m]["cpu"]), 1e-9
                )
                prob += pulp.lpSum(f[c]["cpu"] * x[tau][c][m] for c in cids) <= cap_cpu, f"cpu_{tau}_{m}"
                prob += pulp.lpSum(f[c]["mem"] * x[tau][c][m] for c in cids) <= cap_mem, f"mem_{tau}_{m}"
                prob += u_expr - mean_u <= d_max[tau], f"bal_hi_{tau}_{m}"
                prob += mean_u - u_expr <= d_max[tau], f"bal_lo_{tau}_{m}"

            for c in cids:
                if tau == 0:
                    if previous_placement and c in previous_placement and previous_placement[c] in nids:
                        prob += z[0][c] >= 1 - x[0][c][previous_placement[c]], f"mig_0_{c}"
                    else:
                        prob += z[0][c] == 0, f"mig_0_{c}"
                else:
                    for m in nids:
                        prob += z[tau][c] >= x[tau - 1][c][m] - x[tau][c][m], f"mig_{tau}_{c}_{m}"

            mig_cost_tau = pulp.lpSum(
                (f[c]["mem"] / self.mem_unit_mib) * z[tau][c] for c in cids
            )
            obj_terms.append(self.alpha_balance * d_max[tau] + self.beta_migration * mig_cost_tau)

        prob += pulp.lpSum(obj_terms)
        solver = pulp.PULP_CBC_CMD(msg=False, timeLimit=self.time_limit_seconds)
        prob.solve(solver)
        raw_status = pulp.LpStatus.get(prob.status, str(prob.status))

        # Extract ONLY tau = 0 decision (receding-horizon control)
        pl: Dict[str, str] = {}
        for c in cids:
            chosen = [m for m in nids if (pulp.value(x[0][c][m]) or 0.0) > 0.5]
            if len(chosen) != 1:
                return None, None, raw_status
            pl[c] = chosen[0]

        return pl, float(pulp.value(prob.objective)), raw_status

    def _solve_mpc_heuristic(
        self,
        forecasts: List[Dict[str, Dict[str, float]]],
        nodes: Mapping[str, Mapping[str, float]],
        previous_placement: Optional[Mapping[str, str]],
    ) -> Optional[Dict[str, str]]:
        """Fast receding-horizon heuristic when scale exceeds MILP size or CBC times out."""
        cur = forecasts[0]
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
            for c in cur:
                old_m = previous_placement.get(c)
                if old_m in nodes:
                    load[old_m]["cpu"] += cur[c]["cpu"]
                    load[old_m]["mem"] += cur[c]["mem"]
                    placement[c] = old_m
                else:
                    unplaced.append(c)
            for m in nodes:
                while (
                    load[m]["cpu"] > limits[m]["cpu"] + 1e-9
                    or load[m]["mem"] > limits[m]["mem"] + 1e-9
                ):
                    cands = [c for c, nm in placement.items() if nm == m]
                    if not cands:
                        return None
                    evict = min(cands, key=lambda c: (cur[c]["mem"], c))
                    load[m]["cpu"] -= cur[evict]["cpu"]
                    load[m]["mem"] -= cur[evict]["mem"]
                    del placement[evict]
                    unplaced.append(evict)
        else:
            unplaced = sorted(cur.keys(), key=lambda c: -(cur[c]["cpu"] + cur[c]["mem"] / 1024.0))

        # Place unplaced containers minimizing horizon-averaged utilization imbalance + migration
        for c in unplaced:
            best_m: Optional[str] = None
            best_score: Optional[float] = None
            for m in nodes:
                if (
                    load[m]["cpu"] + cur[c]["cpu"] > limits[m]["cpu"] + 1e-9
                    or load[m]["mem"] + cur[c]["mem"] > limits[m]["mem"] + 1e-9
                ):
                    continue
                # Look ahead over horizon forecasts for node m
                future_u = np.mean(
                    [
                        (load[m]["cpu"] + forecasts[tau][c]["cpu"]) / max(float(nodes[m]["cpu"]), 1e-9)
                        for tau in range(len(forecasts))
                    ]
                )
                mig_pen = (
                    (cur[c]["mem"] / self.mem_unit_mib)
                    if (previous_placement and previous_placement.get(c) not in (None, m))
                    else 0.0
                )
                score = self.alpha_balance * float(future_u) + self.beta_migration * mig_pen
                if best_score is None or score < best_score:
                    best_score = score
                    best_m = m
            if best_m is None:
                return None
            load[best_m]["cpu"] += cur[c]["cpu"]
            load[best_m]["mem"] += cur[c]["mem"]
            placement[c] = best_m

        return placement

    def schedule(
        self,
        containers: Mapping[str, Mapping[str, Any]],
        nodes: Mapping[str, Mapping[str, float]],
        previous_placement: Optional[Mapping[str, str]],
        workload_state: Mapping[str, Any],
    ) -> ScheduleDecision:
        t0 = time.perf_counter()

        # Measure 1-step-ahead prediction error against actual demand before updating
        cpu_errs: List[float] = []
        if self._last_step1_forecast is not None:
            for c, spec in containers.items():
                if c in self._last_step1_forecast:
                    cpu_errs.append(self._last_step1_forecast[c]["cpu"] - float(spec["cpu"]))
        pred_mae = float(np.mean(np.abs(cpu_errs))) if cpu_errs else 0.0
        pred_rmse = float(np.sqrt(np.mean(np.square(cpu_errs)))) if cpu_errs else 0.0

        forecasts = self.predictor.update_and_forecast(containers, horizon=self.horizon)
        self._last_step1_forecast = forecasts[1] if len(forecasts) > 1 else forecasts[0]

        pl: Optional[Dict[str, str]] = None
        obj_val: Optional[float] = None
        status = "MPCHeuristic"

        if len(containers) <= self.max_milp_containers:
            pl, obj_val, status = self._solve_mpc_milp(forecasts, nodes, previous_placement)

        if pl is None:
            pl = self._solve_mpc_heuristic(forecasts, nodes, previous_placement)
            status = "MPCHeuristic" if pl is not None else "Infeasible"

        rt = time.perf_counter() - t0
        if pl is None:
            return ScheduleDecision(
                placement=None,
                runtime_sec=rt,
                status=status,
                migrations=[],
                diagnostics={"pred_mae": round(pred_mae, 6), "pred_rmse": round(pred_rmse, 6)},
            )

        return ScheduleDecision(
            placement=pl,
            runtime_sec=rt,
            status=status,
            migrations=compute_migrated_ids(previous_placement, pl),
            native_objective=obj_val,
            diagnostics={
                "horizon": self.horizon,
                "pred_mae": round(pred_mae, 6),
                "pred_rmse": round(pred_rmse, 6),
            },
        )
