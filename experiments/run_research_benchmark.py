"""Controlled comparative benchmark of our ILP scheduler vs. 5 published papers.

Runs all 6 schedulers on identical paired workload traces across scales (10, 25, 50),
20 evaluation seeds (0..19), and 100 simulation steps; computes unified metrics,
common objective J = 10*N + 2*I + 5*M, and paired statistical tests (95% CI,
paired t-test, Wilcoxon signed-rank, Cohen's d).

Example:
    python -m experiments.run_research_benchmark --scales 10 25 50 --seeds 20 --steps 100
"""

from __future__ import annotations

import argparse
import copy
import csv
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Tuple

import numpy as np
from scipy import stats

from src.config import build_nodes, load_config
from src.interference import InterferenceEstimator, total_placement_interference
from src.metrics import count_overloaded_nodes
from src.model import compute_migration_stats
from src.research_baselines.base import (
    OurILPScheduler,
    Scheduler,
    compute_load_imbalance,
    compute_node_loads,
)
from src.research_baselines.li_interference import LiInterferenceScheduler
from src.research_baselines.rocams import ROCAMSScheduler, compute_modelled_power_watts
from src.research_baselines.tetris_mpc import TetrisMPCScheduler
from src.research_baselines.two_stage import TwoStageScheduler
from src.research_baselines.yan_stochastic import YanStochasticScheduler
from src.workload import generate_workload

SCHEDULER_ORDER = (
    "our_ilp_full",
    "rocams_2024",
    "li_2024",
    "two_stage_2022",
    "yan_2022",
    "tetris_2024",
)

BENCHMARK_METRICS = (
    "mean_nodes_used",
    "mean_interference",
    "total_migrations",
    "total_migration_cost",
    "mean_cpu_imbalance",
    "mean_mem_imbalance",
    "capacity_violations",
    "headroom_violations",
    "mean_runtime_sec",
    "mean_cpu_util_pct",
    "mean_mem_util_pct",
    "mean_modelled_power_watts",
    "common_objective_j",
    "infeasible_steps",
)


def build_schedulers(cfg: Mapping[str, Any], time_limit_seconds: int = 2) -> Dict[str, Scheduler]:
    headroom = float(cfg["cluster"]["headroom_ratio"])
    mem_unit = float(cfg["ilp"].get("migration_mem_unit_mib", 1024.0))
    sim_cfg = copy.deepcopy(dict(cfg))
    sim_cfg["ilp"]["time_limit_seconds"] = int(time_limit_seconds)

    return {
        "our_ilp_full": OurILPScheduler(sim_cfg),
        "rocams_2024": ROCAMSScheduler(
            headroom_ratio=headroom,
            mem_unit_mib=mem_unit,
            time_limit_seconds=time_limit_seconds,
            max_milp_containers=25,
        ),
        "li_2024": LiInterferenceScheduler(sim_cfg, headroom_ratio=headroom),
        "two_stage_2022": TwoStageScheduler(headroom_ratio=headroom, mem_unit_mib=mem_unit),
        "yan_2022": YanStochasticScheduler(confidence_alpha=0.95),
        "tetris_2024": TetrisMPCScheduler(
            horizon=3,
            headroom_ratio=headroom,
            mem_unit_mib=mem_unit,
            time_limit_seconds=time_limit_seconds,
            max_milp_containers=15,
        ),
    }


def _run_scale_seed(
    args: Tuple[int, int, int, int, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    scale, seed, num_steps, time_limit, cfg = args
    nodes = build_nodes(cfg, num_containers=scale)
    trace = generate_workload(scale, num_steps, cfg, seed=seed)
    est = InterferenceEstimator(cfg)
    headroom = float(cfg["cluster"]["headroom_ratio"])
    mem_unit = float(cfg["ilp"].get("migration_mem_unit_mib", 1024.0))

    # Pre-compute ground-truth pairwise interference per step (shared across all schedulers)
    pairwise_trace = [est.estimate(snap, nodes) for snap in trace]
    schedulers = build_schedulers(cfg, time_limit_seconds=time_limit)

    total_cpu_cap = sum(float(c["cpu"]) for c in nodes.values())
    total_mem_cap = sum(float(c["mem"]) for c in nodes.values())

    rows: List[Dict[str, Any]] = []
    for method_name in SCHEDULER_ORDER:
        sched = schedulers[method_name]
        sched.reset(seed=seed)

        prev_placement: Dict[str, str] | None = None
        history: List[Mapping[str, Mapping[str, Any]]] = []

        nodes_used_list: List[float] = []
        interf_list: List[float] = []
        mig_count_total = 0
        mig_cost_total = 0.0
        cpu_imb_list: List[float] = []
        mem_imb_list: List[float] = []
        cap_viol_total = 0
        headroom_viol_total = 0
        runtime_list: List[float] = []
        cpu_util_list: List[float] = []
        mem_util_list: List[float] = []
        power_list: List[float] = []
        common_j_list: List[float] = []
        infeasible_steps = 0

        # Algorithm-specific accumulators
        pred_mae_list: List[float] = []
        pred_rmse_list: List[float] = []
        inf_time_list: List[float] = []
        s1_time_list: List[float] = []
        s2_time_list: List[float] = []
        ucac_list: List[float] = []
        chance_ok_list: List[float] = []

        for step, snap in enumerate(trace):
            history.append(snap)
            pairwise = pairwise_trace[step]
            dec = sched.schedule(
                containers=snap,
                nodes=nodes,
                previous_placement=prev_placement,
                workload_state={
                    "step": step,
                    "history": history,
                    "pairwise_interference": pairwise,
                    "config": cfg,
                },
            )
            runtime_list.append(dec.runtime_sec)

            if dec.placement is None:
                infeasible_steps += 1
                if prev_placement is None:
                    continue
                active_pl = dict(prev_placement)
            else:
                active_pl = dec.placement

            n_used = len(set(active_pl.values()))
            interf = total_placement_interference(active_pl, pairwise)
            mc, mcost = compute_migration_stats(prev_placement, active_pl, snap, mem_unit_mib=mem_unit)
            c_imb, m_imb = compute_load_imbalance(active_pl, snap, nodes)
            c_viol = count_overloaded_nodes(active_pl, snap, nodes, capacity_ratio=1.0)
            h_viol = count_overloaded_nodes(active_pl, snap, nodes, capacity_ratio=headroom)
            c_load, m_load = compute_node_loads(active_pl, snap, nodes)
            watts = compute_modelled_power_watts(active_pl, snap, nodes)

            nodes_used_list.append(float(n_used))
            interf_list.append(float(interf))
            mig_count_total += mc
            mig_cost_total += mcost
            cpu_imb_list.append(c_imb)
            mem_imb_list.append(m_imb)
            cap_viol_total += c_viol
            headroom_viol_total += h_viol
            cpu_util_list.append(100.0 * sum(c_load.values()) / max(total_cpu_cap, 1e-9))
            mem_util_list.append(100.0 * sum(m_load.values()) / max(total_mem_cap, 1e-9))
            power_list.append(watts)
            common_j_list.append(10.0 * n_used + 2.0 * interf + 5.0 * mcost)

            diag = dec.diagnostics
            if "pred_mae" in diag:
                pred_mae_list.append(float(diag["pred_mae"]))
            if "pred_rmse" in diag:
                pred_rmse_list.append(float(diag["pred_rmse"]))
            if "inference_time_sec" in diag:
                inf_time_list.append(float(diag["inference_time_sec"]))
            if "stage1_time_sec" in diag:
                s1_time_list.append(float(diag["stage1_time_sec"]))
            if "stage2_time_sec" in diag:
                s2_time_list.append(float(diag["stage2_time_sec"]))
            if "cluster_ucac_cpu" in diag:
                ucac_list.append(float(diag["cluster_ucac_cpu"]))
            if "chance_constraint_satisfied" in diag:
                chance_ok_list.append(1.0 if diag["chance_constraint_satisfied"] else 0.0)

            prev_placement = active_pl

        rows.append(
            {
                "scale": scale,
                "num_nodes": len(nodes),
                "seed": seed,
                "method": method_name,
                "mean_nodes_used": round(float(np.mean(nodes_used_list)) if nodes_used_list else 0.0, 6),
                "mean_interference": round(float(np.mean(interf_list)) if interf_list else 0.0, 6),
                "total_migrations": int(mig_count_total),
                "total_migration_cost": round(float(mig_cost_total), 6),
                "mean_cpu_imbalance": round(float(np.mean(cpu_imb_list)) if cpu_imb_list else 0.0, 6),
                "mean_mem_imbalance": round(float(np.mean(mem_imb_list)) if mem_imb_list else 0.0, 6),
                "capacity_violations": int(cap_viol_total),
                "headroom_violations": int(headroom_viol_total),
                "mean_runtime_sec": round(float(np.mean(runtime_list)) if runtime_list else 0.0, 6),
                "mean_cpu_util_pct": round(float(np.mean(cpu_util_list)) if cpu_util_list else 0.0, 4),
                "mean_mem_util_pct": round(float(np.mean(mem_util_list)) if mem_util_list else 0.0, 4),
                "mean_modelled_power_watts": round(float(np.mean(power_list)) if power_list else 0.0, 4),
                "common_objective_j": round(float(np.mean(common_j_list)) if common_j_list else 0.0, 6),
                "infeasible_steps": int(infeasible_steps),
                "pred_mae": round(float(np.mean(pred_mae_list)), 6) if pred_mae_list else None,
                "pred_rmse": round(float(np.mean(pred_rmse_list)), 6) if pred_rmse_list else None,
                "inference_time_sec": round(float(np.mean(inf_time_list)), 6) if inf_time_list else None,
                "stage1_time_sec": round(float(np.mean(s1_time_list)), 6) if s1_time_list else None,
                "stage2_time_sec": round(float(np.mean(s2_time_list)), 6) if s2_time_list else None,
                "cluster_ucac_cpu": round(float(np.mean(ucac_list)), 6) if ucac_list else None,
                "chance_satisfaction_rate": round(float(np.mean(chance_ok_list)), 6) if chance_ok_list else None,
            }
        )
    return rows


def compute_summary_and_stats(
    run_rows: Sequence[Mapping[str, Any]],
) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Compute mean/std/95%CI summary and paired statistical tests vs our_ilp_full."""
    summary_rows: List[Dict[str, Any]] = []
    scales = sorted({int(r["scale"]) for r in run_rows})

    for scale in scales:
        for method in SCHEDULER_ORDER:
            sub = [r for r in run_rows if int(r["scale"]) == scale and r["method"] == method]
            if not sub:
                continue
            row: Dict[str, Any] = {
                "scale": scale,
                "num_nodes": int(sub[0]["num_nodes"]),
                "method": method,
                "num_seeds": len(sub),
            }
            for col in BENCHMARK_METRICS:
                vals = np.array([float(r[col]) for r in sub], dtype=float)
                n = len(vals)
                mean = float(np.mean(vals))
                sd = float(np.std(vals, ddof=1)) if n > 1 else 0.0
                se = sd / np.sqrt(n) if n > 1 else 0.0
                ci95 = float(stats.t.ppf(0.975, df=n - 1) * se) if n > 1 and se > 0 else 0.0
                row[f"{col}_mean"] = round(mean, 6)
                row[f"{col}_std"] = round(sd, 6)
                row[f"{col}_ci95"] = round(ci95, 6)

            for extra in (
                "pred_mae",
                "pred_rmse",
                "inference_time_sec",
                "stage1_time_sec",
                "stage2_time_sec",
                "cluster_ucac_cpu",
                "chance_satisfaction_rate",
            ):
                ex_vals = [float(r[extra]) for r in sub if r.get(extra) is not None]
                row[f"{extra}_mean"] = round(float(np.mean(ex_vals)), 6) if ex_vals else None

            summary_rows.append(row)

    # Paired statistical tests: our_ilp_full vs each competitor
    stat_rows: List[Dict[str, Any]] = []
    key_metrics = (
        "mean_interference",
        "total_migrations",
        "total_migration_cost",
        "mean_nodes_used",
        "mean_cpu_imbalance",
        "mean_mem_imbalance",
        "capacity_violations",
        "mean_runtime_sec",
        "common_objective_j",
    )

    for scale in scales:
        ours_by_seed = {
            int(r["seed"]): r
            for r in run_rows
            if int(r["scale"]) == scale and r["method"] == "our_ilp_full"
        }
        for comp in SCHEDULER_ORDER:
            if comp == "our_ilp_full":
                continue
            comp_by_seed = {
                int(r["seed"]): r
                for r in run_rows
                if int(r["scale"]) == scale and r["method"] == comp
            }
            common_seeds = sorted(set(ours_by_seed.keys()) & set(comp_by_seed.keys()))
            if len(common_seeds) < 2:
                continue

            for metric in key_metrics:
                a = np.array([float(ours_by_seed[s][metric]) for s in common_seeds], dtype=float)
                b = np.array([float(comp_by_seed[s][metric]) for s in common_seeds], dtype=float)
                diff = a - b  # negative means our_ilp_full is lower (better for cost metrics)
                mean_a = float(np.mean(a))
                mean_b = float(np.mean(b))
                imp_pct = (100.0 * (mean_b - mean_a) / abs(mean_b)) if abs(mean_b) > 1e-12 else 0.0

                if np.allclose(diff, 0.0):
                    t_p, w_p, cohen_d = 1.0, 1.0, 0.0
                else:
                    _, t_p = stats.ttest_rel(a, b)
                    try:
                        _, w_p = stats.wilcoxon(diff, zero_method="wilcox")
                    except Exception:
                        w_p = 1.0
                    sd_diff = float(np.std(diff, ddof=1))
                    cohen_d = float(np.mean(diff) / sd_diff) if sd_diff > 1e-12 else 0.0

                stat_rows.append(
                    {
                        "scale": scale,
                        "competitor": comp,
                        "metric": metric,
                        "n_pairs": len(common_seeds),
                        "our_mean": round(mean_a, 6),
                        "competitor_mean": round(mean_b, 6),
                        "improvement_pct_lower_better": round(imp_pct, 3),
                        "t_test_p_value": float(t_p) if not np.isnan(t_p) else 1.0,
                        "wilcoxon_p_value": float(w_p) if not np.isnan(w_p) else 1.0,
                        "cohens_d": round(cohen_d, 4),
                        "significant_p05": bool(float(w_p) < 0.05) if not np.isnan(w_p) else False,
                    }
                )

    return summary_rows, stat_rows


def _write_csv(rows: Sequence[Mapping[str, Any]], path: Path) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def run_benchmark(
    scales: Sequence[int] = (10, 25, 50),
    num_seeds: int = 20,
    seed_start: int = 0,
    num_steps: int = 100,
    time_limit_seconds: int = 2,
    workers: int | None = None,
    out_dir: str | Path = "results/research_benchmark",
) -> Dict[str, Any]:
    t0 = time.perf_counter()
    cfg = copy.deepcopy(load_config())
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    seeds = list(range(seed_start, seed_start + num_seeds))
    jobs = [(int(sc), int(s), int(num_steps), int(time_limit_seconds), cfg) for sc in scales for s in seeds]
    n_workers = max(1, int(workers if workers is not None else min(12, os.cpu_count() or 1)))

    run_rows: List[Dict[str, Any]] = []
    if n_workers == 1:
        for job in jobs:
            run_rows.extend(_run_scale_seed(job))
    else:
        with ProcessPoolExecutor(max_workers=n_workers) as pool:
            futs = [pool.submit(_run_scale_seed, job) for job in jobs]
            for fut in as_completed(futs):
                run_rows.extend(fut.result())

    method_idx = {m: i for i, m in enumerate(SCHEDULER_ORDER)}
    run_rows.sort(key=lambda r: (int(r["scale"]), int(r["seed"]), method_idx[r["method"]]))

    summary_rows, stat_rows = compute_summary_and_stats(run_rows)

    _write_csv(run_rows, out_path / "benchmark_runs.csv")
    _write_csv(summary_rows, out_path / "benchmark_summary.csv")
    _write_csv(stat_rows, out_path / "statistical_tests.csv")
    (out_path / "statistical_tests.json").write_text(json.dumps(stat_rows, indent=2), encoding="utf-8")

    elapsed = round(time.perf_counter() - t0, 2)
    meta = {
        "scales": list(scales),
        "seeds": seeds,
        "li_training_seeds": [100, 101, 102],
        "num_steps": num_steps,
        "time_limit_seconds": time_limit_seconds,
        "interference_source": cfg["interference"]["source"],
        "common_objective": "J = 10*N + 2*I + 5*M",
        "workers_used": n_workers,
        "total_wall_time_sec": elapsed,
    }
    (out_path / "benchmark_metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    print(f"Benchmark completed in {elapsed}s ({len(run_rows)} runs).")
    return {"runs": run_rows, "summary": summary_rows, "stats": stat_rows, "metadata": meta}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run 6-scheduler academic benchmark.")
    parser.add_argument("--scales", type=int, nargs="+", default=[10, 25, 50])
    parser.add_argument("--seeds", type=int, default=20)
    parser.add_argument("--seed-start", type=int, default=0)
    parser.add_argument("--steps", type=int, default=100)
    parser.add_argument("--time-limit", type=int, default=2)
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--out-dir", type=str, default="results/research_benchmark")
    args = parser.parse_args()

    run_benchmark(
        scales=args.scales,
        num_seeds=args.seeds,
        seed_start=args.seed_start,
        num_steps=args.steps,
        time_limit_seconds=args.time_limit,
        workers=args.workers,
        out_dir=args.out_dir,
    )


if __name__ == "__main__":
    main()
