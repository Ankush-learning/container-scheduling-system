"""Live Kubernetes 6-scheduler research benchmark (Our ILP vs. 5 published papers).

Runs `our_ilp_full`, `rocams_2024`, `li_2024`, `two_stage_2022`, `yan_2022`, and
`tetris_2024` against a live Kubernetes cluster using `K8sAdapter`, `metrics-server`,
and `nodeSelector` pod migrations, recording unified metrics + actual `ops_per_core`.

Example:
    python -m experiments.run_k8s_research_benchmark --seeds 42 --steps 8 --containers 6
"""

from __future__ import annotations

import argparse
import copy
import csv
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence

import numpy as np

from experiments.run_k8s import _wait_for_clean_namespace, build_k8s_burst_schedule
from experiments.run_research_benchmark import SCHEDULER_ORDER, build_schedulers
from src.config import load_config
from src.interference import InterferenceEstimator, total_placement_interference
from src.k8s_adapter import K8sAdapter
from src.metrics import count_overloaded_nodes
from src.model import compute_migration_stats
from src.research_baselines.base import compute_load_imbalance, compute_node_loads


def _write_csv(rows: Sequence[Mapping[str, Any]], path: Path) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def run_k8s_research_benchmark(
    seeds: Sequence[int] = (42,),
    num_containers: int = 6,
    num_steps: int = 8,
    settle_seconds: float = 8.0,
    interference_source: str = "proxy",
    namespace: str = "placement-workloads",
    time_limit_seconds: int = 3,
    out_dir: str | Path = "results/k8s_research_benchmark",
    cleanup_after: bool = True,
) -> Dict[str, Any]:
    t0 = time.perf_counter()
    cfg = copy.deepcopy(load_config())
    cfg["interference"]["source"] = interference_source
    cfg["ilp"]["time_limit_seconds"] = int(time_limit_seconds)

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    adapter = K8sAdapter(namespace=namespace)
    workers = adapter.list_worker_nodes()
    if not workers:
        raise RuntimeError("No Kubernetes worker nodes found.")

    default_cpu = float(cfg["cluster"]["default_node_cpu"])
    default_mem = float(cfg["cluster"]["default_node_mem_mib"])
    headroom = float(cfg["cluster"]["headroom_ratio"])
    mem_unit = float(cfg["ilp"].get("migration_mem_unit_mib", 1024.0))
    nodes = {w: {"cpu": default_cpu, "mem": default_mem} for w in workers}
    estimator = InterferenceEstimator(cfg)

    print(
        f"Live K8s 6-Paper Benchmark: workers={len(workers)}, containers={num_containers}, "
        f"steps={num_steps}, seeds={list(seeds)}, interference={interference_source}",
        flush=True,
    )

    run_rows: List[Dict[str, Any]] = []
    schedulers = build_schedulers(cfg, time_limit_seconds=time_limit_seconds)

    for seed in seeds:
        schedule = build_k8s_burst_schedule(
            num_containers=num_containers,
            num_steps=num_steps,
            seed=int(seed),
        )
        for method_name in SCHEDULER_ORDER:
            print(f"\n=== [seed={seed}] method={method_name} ===", flush=True)
            adapter.delete_all_workloads()
            _wait_for_clean_namespace(adapter)

            initial_map = {
                cid: workers[idx % min(2, len(workers))]
                for idx, cid in enumerate(sorted(schedule[0].keys()))
            }
            adapter.deploy_workloads(schedule[0], initial_placement=initial_map)
            adapter.wait_for_placement_ready(initial_map, timeout_sec=60.0)
            time.sleep(settle_seconds)

            sched = schedulers[method_name]
            sched.reset(seed=int(seed))
            current_placement = dict(initial_map)
            history: List[Mapping[str, Mapping[str, Any]]] = []

            nodes_used_list: List[float] = []
            interf_list: List[float] = []
            mig_count_total = 0
            mig_cost_total = 0.0
            cpu_imb_list: List[float] = []
            mem_imb_list: List[float] = []
            cap_viol_total = 0
            runtime_list: List[float] = []
            opc_list: List[float] = []
            common_j_list: List[float] = []

            for step_idx, step_demands in enumerate(schedule):
                if step_idx > 0:
                    adapter.push_live_targets(step_demands)
                    if settle_seconds > 0:
                        time.sleep(settle_seconds)

                live_demands, _ = adapter.get_live_usage(fallback_demands=step_demands)
                history.append(live_demands)
                pairwise = estimator.estimate(live_demands, nodes)

                dec = sched.schedule(
                    containers=live_demands,
                    nodes=nodes,
                    previous_placement=current_placement,
                    workload_state={
                        "step": step_idx,
                        "history": history,
                        "pairwise_interference": pairwise,
                        "config": cfg,
                    },
                )
                runtime_list.append(dec.runtime_sec)

                old_pl = dict(current_placement)
                if dec.placement is not None:
                    migrated = adapter.apply_placement(
                        target_placement=dec.placement,
                        current_placement=current_placement,
                    )
                    if migrated:
                        ready = adapter.wait_for_placement_ready(dec.placement, timeout_sec=90.0)
                        if ready:
                            current_placement = dict(dec.placement)
                        else:
                            obs = adapter.get_current_placement()
                            if obs:
                                current_placement.update({k: v for k, v in obs.items() if k in live_demands})
                    else:
                        current_placement = dict(dec.placement)

                n_used = len(set(current_placement.values()))
                interf = total_placement_interference(current_placement, pairwise)
                mc, mcost = compute_migration_stats(old_pl, current_placement, live_demands, mem_unit_mib=mem_unit)
                c_imb, m_imb = compute_load_imbalance(current_placement, live_demands, nodes)
                c_viol = count_overloaded_nodes(current_placement, live_demands, nodes, capacity_ratio=1.0)
                tp = adapter.get_pod_throughput()
                avg_opc = float(np.mean([v["ops_per_core"] for v in tp.values()])) if tp else 0.0

                nodes_used_list.append(float(n_used))
                interf_list.append(float(interf))
                mig_count_total += mc
                mig_cost_total += mcost
                cpu_imb_list.append(c_imb)
                mem_imb_list.append(m_imb)
                cap_viol_total += c_viol
                if avg_opc > 0:
                    opc_list.append(avg_opc / 1000.0)
                common_j_list.append(10.0 * n_used + 2.0 * interf + 5.0 * mcost)

                print(
                    f"  step={step_idx:2d} | nodes={n_used} interf={interf:.2f} "
                    f"migs={mc} ops/core={avg_opc/1000.0:6.1f}k t={dec.runtime_sec:.3f}s",
                    flush=True,
                )

            run_rows.append(
                {
                    "scale": num_containers,
                    "seed": int(seed),
                    "method": method_name,
                    "mean_nodes_used": round(float(np.mean(nodes_used_list)), 4),
                    "mean_interference": round(float(np.mean(interf_list)), 4),
                    "total_migrations": int(mig_count_total),
                    "total_migration_cost": round(float(mig_cost_total), 4),
                    "mean_cpu_imbalance": round(float(np.mean(cpu_imb_list)), 4),
                    "mean_mem_imbalance": round(float(np.mean(mem_imb_list)), 4),
                    "capacity_violations": int(cap_viol_total),
                    "mean_runtime_sec": round(float(np.mean(runtime_list)), 5),
                    "mean_ops_per_core_k": round(float(np.mean(opc_list)) if opc_list else 0.0, 3),
                    "common_objective_j": round(float(np.mean(common_j_list)), 4),
                }
            )

    if cleanup_after:
        adapter.delete_all_workloads()

    summary_rows: List[Dict[str, Any]] = []
    metric_cols = (
        "mean_nodes_used",
        "mean_interference",
        "total_migrations",
        "total_migration_cost",
        "mean_cpu_imbalance",
        "mean_mem_imbalance",
        "capacity_violations",
        "mean_runtime_sec",
        "mean_ops_per_core_k",
        "common_objective_j",
    )
    for method_name in SCHEDULER_ORDER:
        sub = [r for r in run_rows if r["method"] == method_name]
        if not sub:
            continue
        row: Dict[str, Any] = {
            "scale": num_containers,
            "method": method_name,
            "num_seeds": len(sub),
        }
        for col in metric_cols:
            vals = np.array([float(r[col]) for r in sub], dtype=float)
            ddof = 1 if len(vals) > 1 else 0
            row[f"{col}_mean"] = round(float(np.mean(vals)), 5)
            row[f"{col}_std"] = round(float(np.std(vals, ddof=ddof)), 5)
        summary_rows.append(row)

    _write_csv(run_rows, out_path / "benchmark_runs.csv")
    _write_csv(summary_rows, out_path / "benchmark_summary.csv")

    elapsed = round(time.perf_counter() - t0, 2)
    meta = {
        "cluster_workers": workers,
        "num_containers": num_containers,
        "num_steps": num_steps,
        "seeds": [int(s) for s in seeds],
        "settle_seconds": settle_seconds,
        "interference_source": interference_source,
        "total_wall_time_sec": elapsed,
    }
    (out_path / "k8s_benchmark_metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"\nLive K8s 6-Paper Benchmark completed in {elapsed}s.", flush=True)
    return {"runs": run_rows, "summary": summary_rows, "metadata": meta}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run 6-scheduler live Kubernetes benchmark.")
    parser.add_argument("--seeds", type=int, nargs="+", default=[42])
    parser.add_argument("--steps", type=int, default=8)
    parser.add_argument("--containers", type=int, default=6)
    parser.add_argument("--settle-seconds", type=float, default=8.0)
    parser.add_argument("--interference", choices=("proxy", "matrix"), default="proxy")
    parser.add_argument("--namespace", type=str, default="placement-workloads")
    parser.add_argument("--time-limit", type=int, default=3)
    parser.add_argument("--out-dir", type=str, default="results/k8s_research_benchmark")
    parser.add_argument("--keep-workloads", action="store_true")
    args = parser.parse_args()

    run_k8s_research_benchmark(
        seeds=args.seeds,
        num_containers=args.containers,
        num_steps=args.steps,
        settle_seconds=args.settle_seconds,
        interference_source=args.interference,
        namespace=args.namespace,
        time_limit_seconds=args.time_limit,
        out_dir=args.out_dir,
        cleanup_after=not args.keep_workloads,
    )


if __name__ == "__main__":
    main()
