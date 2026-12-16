"""Li et al. (2024) — ML-Based Interference-Aware Container Orchestration.

Paper-inspired adaptation (Class C) of:
    X. Li, L. Wen, M. Xu, K. Ye,
    "An Interference-Aware Approach for Co-located Container Orchestration with Novel Metric,"
    arXiv:2402.08917, 2024.

Adaptation notes:
- Original paper trains ML regressors (Random Forest, XGBoost, MLP, SVR) on kernel `runqlat`
  scheduling latency traces and online-service QPS.
- Here, a `scikit-learn` RandomForestRegressor is trained strictly on held-out training seeds
  (default seeds 100..102, disjoint from evaluation seeds 0..19) using host & container
  resource features to predict co-location interference.
- Records prediction MAE, RMSE, and ML inference overhead on every scheduling step.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from sklearn.ensemble import RandomForestRegressor

from src.config import build_nodes
from src.interference import InterferenceEstimator
from src.research_baselines.base import (
    ScheduleDecision,
    Scheduler,
    compute_migrated_ids,
)
from src.workload import generate_workload

PROFILES = ("cpu-heavy", "mem-heavy", "mixed", "light")


def _extract_features(
    cid: str,
    c_spec: Mapping[str, Any],
    node_cap: Mapping[str, float],
    host_members: Sequence[str],
    all_containers: Mapping[str, Mapping[str, Any]],
) -> List[float]:
    """Build feature vector for `(candidate_container, target_host_state)`."""
    n_cpu = max(float(node_cap["cpu"]), 1e-9)
    n_mem = max(float(node_cap["mem"]), 1e-9)

    c_cpu = float(c_spec["cpu"])
    c_mem = float(c_spec["mem"])
    c_prof = str(c_spec.get("profile", "mixed"))

    host_cpu = sum(float(all_containers[u]["cpu"]) for u in host_members if u != cid)
    host_mem = sum(float(all_containers[u]["mem"]) for u in host_members if u != cid)
    host_cnt = sum(1 for u in host_members if u != cid)

    prof_counts = [
        sum(1 for u in host_members if u != cid and str(all_containers[u].get("profile", "mixed")) == p)
        for p in PROFILES
    ]
    c_prof_onehot = [1.0 if c_prof == p else 0.0 for p in PROFILES]

    return [
        c_cpu,
        c_cpu / n_cpu,
        c_mem / n_mem,
        host_cpu / n_cpu,
        host_mem / n_mem,
        (host_cpu + c_cpu) / n_cpu,
        (host_mem + c_mem) / n_mem,
        float(host_cnt),
        *prof_counts,
        *c_prof_onehot,
    ]


class LiInterferenceScheduler(Scheduler):
    """Random-Forest interference-prediction scheduler inspired by Li et al. (2024)."""

    name = "li_2024"

    def __init__(
        self,
        config: Mapping[str, Any],
        headroom_ratio: float = 0.80,
        training_seeds: Sequence[int] = (100, 101, 102),
        balance_weight: float = 0.25,
        n_estimators: int = 40,
    ) -> None:
        self.cfg = config
        self.headroom_ratio = float(headroom_ratio)
        self.training_seeds = tuple(training_seeds)
        self.balance_weight = float(balance_weight)
        self.n_estimators = int(n_estimators)
        self._model: Optional[RandomForestRegressor] = None
        self._train_model()

    def _train_model(self) -> None:
        """Train RandomForestRegressor exclusively on disjoint training seeds."""
        estimator = InterferenceEstimator(self.cfg)
        rng = np.random.default_rng(2024)
        X: List[List[float]] = []
        y: List[float] = []

        nodes = build_nodes(self.cfg, num_containers=10)
        node_names = list(nodes.keys())

        for seed in self.training_seeds:
            trace = generate_workload(10, 15, self.cfg, seed=seed)
            for snap in trace[::3]:
                pairwise = estimator.estimate(snap, nodes)
                # Sample random co-location assignments on nodes
                cids = list(snap.keys())
                for _ in range(4):
                    assign = {c: node_names[int(rng.integers(0, len(node_names)))] for c in cids}
                    by_node: Dict[str, List[str]] = {m: [] for m in node_names}
                    for c, m in assign.items():
                        by_node[m].append(c)
                    for c in cids:
                        m = assign[c]
                        peers = by_node[m]
                        true_interf = sum(
                            pairwise.get((min(c, u), max(c, u)), pairwise.get((c, u), pairwise.get((u, c), 0.0)))
                            for u in peers
                            if u != c
                        )
                        X.append(_extract_features(c, snap[c], nodes[m], peers, snap))
                        y.append(float(true_interf))

        model = RandomForestRegressor(
            n_estimators=self.n_estimators, max_depth=10, random_state=42, n_jobs=1
        )
        model.fit(np.asarray(X, dtype=float), np.asarray(y, dtype=float))
        self._model = model

    def schedule(
        self,
        containers: Mapping[str, Mapping[str, Any]],
        nodes: Mapping[str, Mapping[str, float]],
        previous_placement: Optional[Mapping[str, str]],
        workload_state: Mapping[str, Any],
    ) -> ScheduleDecision:
        t0 = time.perf_counter()
        assert self._model is not None

        limits = {
            m: {
                "cpu": self.headroom_ratio * float(cap["cpu"]),
                "mem": self.headroom_ratio * float(cap["mem"]),
            }
            for m, cap in nodes.items()
        }

        load = {m: {"cpu": 0.0, "mem": 0.0} for m in nodes}
        members: Dict[str, List[str]] = {m: [] for m in nodes}
        placement: Dict[str, str] = {}
        unplaced: List[str] = []

        if previous_placement:
            for c in containers:
                old_m = previous_placement.get(c)
                if old_m in nodes:
                    load[old_m]["cpu"] += float(containers[c]["cpu"])
                    load[old_m]["mem"] += float(containers[c]["mem"])
                    members[old_m].append(c)
                    placement[c] = old_m
                else:
                    unplaced.append(c)
            # Evict from overloaded nodes
            for m in nodes:
                while (
                    load[m]["cpu"] > limits[m]["cpu"] + 1e-9
                    or load[m]["mem"] > limits[m]["mem"] + 1e-9
                ):
                    if not members[m]:
                        break
                    evict = min(members[m], key=lambda c: float(containers[c]["mem"]))
                    members[m].remove(evict)
                    load[m]["cpu"] -= float(containers[evict]["cpu"])
                    load[m]["mem"] -= float(containers[evict]["mem"])
                    del placement[evict]
                    unplaced.append(evict)
        else:
            unplaced = sorted(
                containers.keys(),
                key=lambda c: -(float(containers[c]["cpu"]) + float(containers[c]["mem"]) / 1024.0),
            )

        inference_sec = 0.0
        pred_errors: List[float] = []
        pairwise_truth = workload_state.get("pairwise_interference", {})

        # Place unplaced containers using ML interference predictions
        for c in unplaced:
            c_cpu = float(containers[c]["cpu"])
            c_mem = float(containers[c]["mem"])
            feasible_nodes = [
                m
                for m in nodes
                if load[m]["cpu"] + c_cpu <= limits[m]["cpu"] + 1e-9
                and load[m]["mem"] + c_mem <= limits[m]["mem"] + 1e-9
            ]
            if not feasible_nodes:
                return ScheduleDecision(
                    placement=None,
                    runtime_sec=time.perf_counter() - t0,
                    status="Infeasible",
                    migrations=[],
                )

            feats = [
                _extract_features(c, containers[c], nodes[m], members[m], containers)
                for m in feasible_nodes
            ]
            ti0 = time.perf_counter()
            preds = self._model.predict(np.asarray(feats, dtype=float))
            inference_sec += time.perf_counter() - ti0

            best_m = feasible_nodes[0]
            best_score: Optional[float] = None
            for m, pred_i in zip(feasible_nodes, preds):
                u_after = (load[m]["cpu"] + c_cpu) / max(float(nodes[m]["cpu"]), 1e-9)
                score = float(pred_i) + self.balance_weight * u_after
                if best_score is None or score < best_score:
                    best_score = score
                    best_m = m

            load[best_m]["cpu"] += c_cpu
            load[best_m]["mem"] += c_mem
            members[best_m].append(c)
            placement[c] = best_m

        # Evaluate ML prediction accuracy across all containers on their assigned hosts
        all_cids = list(placement.keys())
        if all_cids:
            eval_feats = [
                _extract_features(c, containers[c], nodes[placement[c]], members[placement[c]], containers)
                for c in all_cids
            ]
            ti0 = time.perf_counter()
            eval_preds = self._model.predict(np.asarray(eval_feats, dtype=float))
            inference_sec += time.perf_counter() - ti0

            for c, pred_val in zip(all_cids, eval_preds):
                peers = members[placement[c]]
                true_i = sum(
                    float(pairwise_truth.get((c, u), pairwise_truth.get((u, c), 0.0)))
                    for u in peers
                    if u != c
                )
                pred_errors.append(float(pred_val) - true_i)

        mae = float(np.mean(np.abs(pred_errors))) if pred_errors else 0.0
        rmse = float(np.sqrt(np.mean(np.square(pred_errors)))) if pred_errors else 0.0
        rt = time.perf_counter() - t0

        return ScheduleDecision(
            placement=placement,
            runtime_sec=rt,
            status="MLPredicted",
            migrations=compute_migrated_ids(previous_placement, placement),
            native_objective=float(np.sum(np.abs(pred_errors))) if pred_errors else 0.0,
            diagnostics={
                "pred_mae": round(mae, 6),
                "pred_rmse": round(rmse, 6),
                "inference_time_sec": round(inference_sec, 6),
            },
        )
