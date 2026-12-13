"""Phase 4: Real Kubernetes (kind) experiment comparing baselines vs ILP controller.

Deploys 10 stateless workload Deployments (`replicas=1`, explicit requests & limits)
onto the 3-worker `kind` cluster, drives real changing CPU/memory workloads over
time without restarting pods, reads live usage from `metrics-server`, applies
placements and migrations by patching Deployment `nodeSelector`, and saves
per-step CSVs in the exact same schema as `src/simulator.py`.

Example:
    python -m experiments.run_k8s --steps 10 --settle-seconds 16 --interference matrix
"""

from __future__ import annotations

import argparse
import copy
import csv
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from experiments.plot_results import METHOD_COLORS, METHOD_LABELS, plot_step_traces
from src.baselines import ALL_METHODS
from src.config import build_nodes, load_config
from src.controller import make_controller
from src.k8s_adapter import APP_LABEL_KEY, APP_LABEL_VAL, K8sAdapter
from src.metrics import summarize_run
from src.workload import generate_workload


def build_k8s_schedule(
    num_containers: int,
    num_steps: int,
    config: Mapping[str, Any],
    seed: int = 42,
    mem_cap_mib: float = 384.0,
) -> List[Dict[str, Dict[str, Any]]]:
    """Generate a reproducible workload schedule safe for a single-laptop kind VM.

    Uses the exact same seeded workload generator as Phase 1-2, capping per-pod
    resident memory to `mem_cap_mib` so 10 pods stay safely within Docker Desktop RAM
    while preserving genuine CPU and memory shifts across steps.
    """
    raw_trace = generate_workload(
        num_containers=num_containers,
        num_steps=num_steps,
        config=config,
        seed=seed,
        drift_std=0.14,
        burst_prob=0.15,
        burst_scale=0.40,
    )
    scaled_trace: List[Dict[str, Dict[str, Any]]] = []
    for snap in raw_trace:
        step_map: Dict[str, Dict[str, Any]] = {}
        for cid, spec in snap.items():
            step_map[cid] = {
                "cpu": round(min(1.1, float(spec["cpu"])), 3),
                "mem": round(min(mem_cap_mib, float(spec["mem"]) * 0.45), 1),
                "profile": spec["profile"],
            }
        scaled_trace.append(step_map)
    return scaled_trace


def _wait_for_clean_namespace(adapter: K8sAdapter, timeout_sec: float = 60.0) -> None:
    """Wait until all previous study pods have been terminated."""
    deadline = time.perf_counter() + timeout_sec
    while time.perf_counter() < deadline:
        pods = adapter.core_api.list_namespaced_pod(
            adapter.namespace, label_selector=f"{APP_LABEL_KEY}={APP_LABEL_VAL}"
        ).items
        if not pods:
            return
        time.sleep(1.5)


def plot_k8s_summary(summary_rows: Sequence[Mapping[str, Any]], out_path: Path) -> Path:
    """Plot a 2x2 bar comparison of the real Kubernetes experiment across methods."""
    methods = [str(r["method"]) for r in summary_rows]
    labels = [METHOD_LABELS.get(m, m) for m in methods]
    colors = [METHOD_COLORS.get(m, "#1f77b4") for m in methods]
    x = np.arange(len(methods))

    fig, axes = plt.subplots(2, 2, figsize=(12, 8.2))
    panels = [
        (axes[0, 0], "mean_interference", "Mean pairwise interference", "Interference (Real kind Cluster)"),
        (axes[0, 1], "total_migrations", "Total pod migrations (restarts)", "Pod Migrations Applied via API"),
        (axes[1, 0], "mean_nodes_used", "Mean active worker nodes", "Active Worker Nodes Used"),
        (axes[1, 1], "mean_solve_time_sec", "Mean solve time (s)", "Controller Solve Time"),
    ]
    for ax, col, ylabel, title in panels:
        vals = [float(r[col]) for r in summary_rows]
        bars = ax.bar(x, vals, color=colors, edgecolor="black", linewidth=0.6)
        ax.set_xticks(x)
        ax.set_xticklabels(labels, rotation=18, ha="right", fontsize=9)
        ax.set_ylabel(ylabel)
        ax.set_title(title)
        ax.grid(axis="y", linestyle="--", alpha=0.4)
        for bar, val in zip(bars, vals):
            fmt = f"{val:.3f}" if col == "mean_solve_time_sec" else f"{val:.2f}"
            ax.annotate(
                fmt,
                (bar.get_x() + bar.get_width() / 2.0, bar.get_height()),
                textcoords="offset points",
                xytext=(0, 4),
                ha="center",
                fontsize=8,
            )

    fig.suptitle("Phase 4: Real Kubernetes (kind, 3 workers, 10 pods) Comparison", fontsize=13)
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=200)
    plt.close(fig)
    return out_path


def run_k8s_experiment(
    methods: Sequence[str] = ALL_METHODS,
    num_containers: int = 10,
    num_steps: int = 10,
    seed: int = 42,
    settle_seconds: float = 16.0,
    interference_source: str = "matrix",
    namespace: str = "placement-workloads",
    out_dir: str | Path = "results/k8s",
    plots_dir: str | Path = "results/plots",
    cleanup_after: bool = True,
) -> Dict[str, Any]:
    """Run all requested placement methods on the real kind cluster and save results."""
    t_start = time.perf_counter()
    cfg = copy.deepcopy(load_config())
    cfg["interference"]["source"] = interference_source
    cfg["interference"]["matrix_path"] = "data/measured_interference.json"

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    plots_path = Path(plots_dir)
    plots_path.mkdir(parents=True, exist_ok=True)

    adapter = K8sAdapter(namespace=namespace)
    workers = adapter.list_worker_nodes()
    if not workers:
        raise RuntimeError("No Kubernetes worker nodes found. Run k8s/setup_cluster.ps1 first.")

    # Map real discovered worker nodes to configured logical capacities
    default_cpu = float(cfg["cluster"]["default_node_cpu"])
    default_mem = float(cfg["cluster"]["default_node_mem_mib"])
    nodes = {w: {"cpu": default_cpu, "mem": default_mem} for w in workers}
    print(f"Connected to kind cluster: workers={workers}, logical_cap={default_cpu} CPU / {default_mem} MiB")

    schedule = build_k8s_schedule(
        num_containers=num_containers,
        num_steps=num_steps,
        config=cfg,
        seed=seed,
    )

    summary_rows: List[Dict[str, Any]] = []
    trace_files: Dict[str, Path] = {}

    for method in methods:
        print(f"\n=== Running method={method} on real kind cluster ({num_containers} pods, {num_steps} steps) ===", flush=True)
        adapter.delete_all_workloads()
        _wait_for_clean_namespace(adapter)

        # Deploy initial unpinned workloads and wait for Ready + first metrics-server scrape
        adapter.deploy_workloads(schedule[0])
        deadline = time.perf_counter() + 90.0
        while time.perf_counter() < deadline:
            cur = adapter.get_current_placement()
            if len(cur) == num_containers:
                if adapter.wait_for_placement_ready(cur, timeout_sec=30.0):
                    break
            time.sleep(1.5)

        print(f"  Pods ready; waiting {settle_seconds:.0f}s for initial metrics-server scrape...", flush=True)
        time.sleep(settle_seconds)

        ctrl = make_controller(method, adapter=adapter, config=cfg, seed=seed)
        ctrl.nodes = nodes
        csv_file = out_path / f"k8s_{method}.csv"

        def _log_step(idx: int, m, migs: List[str]) -> None:
            print(
                f"  step={idx:2d} | nodes={m.nodes_used} interf={m.total_interference:.3f} "
                f"migs={m.migration_count} cost={m.migration_cost:.2f} "
                f"overld={m.overloaded_nodes} reopt={str(m.reoptimized):<5} "
                f"t={m.solve_time_sec:.3f}s status={m.status}",
                flush=True,
            )

        records = ctrl.run_scenario(
            demand_schedule=schedule,
            settle_seconds=settle_seconds,
            csv_path=csv_file,
            on_step=_log_step,
        )
        trace_files[method] = csv_file
        s = summarize_run(records)
        summary_rows.append(
            {
                "method": method,
                "steps": int(s["steps"]),
                "mean_nodes_used": round(s["mean_nodes_used"], 4),
                "mean_interference": round(s["mean_interference"], 4),
                "total_migrations": int(s["total_migrations"]),
                "total_migration_cost": round(s["total_migration_cost"], 4),
                "total_overloaded_node_steps": int(s["total_overloaded_node_steps"]),
                "reoptimizations": int(s["reoptimizations"]),
                "mean_solve_time_sec": round(s["mean_solve_time_sec"], 5),
                "max_solve_time_sec": round(s["max_solve_time_sec"], 5),
            }
        )

    if cleanup_after:
        adapter.delete_all_workloads()

    # Save summary CSV & metadata
    summary_csv = out_path / "k8s_summary.csv"
    with summary_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(summary_rows[0].keys()))
        writer.writeheader()
        writer.writerows(summary_rows)

    elapsed = time.perf_counter() - t_start
    metadata = {
        "cluster_workers": workers,
        "logical_node_cpu": default_cpu,
        "logical_node_mem_mib": default_mem,
        "headroom_ratio": cfg["cluster"]["headroom_ratio"],
        "num_containers": num_containers,
        "num_steps": num_steps,
        "seed": seed,
        "settle_seconds": settle_seconds,
        "interference_source": interference_source,
        "matrix_path": cfg["interference"]["matrix_path"],
        "weights": cfg["ilp"]["weights"],
        "change_threshold": cfg["simulation"]["change_threshold"],
        "hysteresis_steps": cfg["simulation"]["hysteresis_steps"],
        "total_wall_time_sec": round(elapsed, 2),
    }
    (out_path / "k8s_metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    # Generate plots using shared plotting functions
    plot_k8s_summary(summary_rows, plots_path / "k8s_comparison.png")
    plot_step_traces(
        trace_files,
        plots_path / "step_traces_k8s.png",
        title=f"Phase 4: Real Kubernetes (kind) Step Trajectories (10 pods, {interference_source} interference)",
    )

    print("\n=== Phase 4 Real Kubernetes Summary ===")
    print(f"{'Method':<22} {'Nodes':>6} {'Interf':>8} {'Migs':>6} {'MigCost':>8} {'Overld':>7} {'Reopt':>6} {'MeanT(s)':>9}")
    print("-" * 80)
    for r in summary_rows:
        print(
            f"{r['method']:<22} {r['mean_nodes_used']:>6.2f} {r['mean_interference']:>8.3f} "
            f"{r['total_migrations']:>6d} {r['total_migration_cost']:>8.2f} "
            f"{r['total_overloaded_node_steps']:>7d} {r['reoptimizations']:>6d} "
            f"{r['mean_solve_time_sec']:>9.4f}"
        )

    return {"summary": summary_rows, "metadata": metadata}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Phase 4 real Kubernetes (kind) experiment.")
    parser.add_argument("--steps", type=int, default=10)
    parser.add_argument("--containers", type=int, default=10)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--settle-seconds", type=float, default=16.0)
    parser.add_argument("--interference", choices=("matrix", "proxy"), default="matrix")
    parser.add_argument("--namespace", type=str, default="placement-workloads")
    parser.add_argument("--out-dir", type=str, default="results/k8s")
    parser.add_argument("--plots-dir", type=str, default="results/plots")
    parser.add_argument("--keep-workloads", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    run_k8s_experiment(
        num_containers=args.containers,
        num_steps=args.steps,
        seed=args.seed,
        settle_seconds=args.settle_seconds,
        interference_source=args.interference,
        namespace=args.namespace,
        out_dir=args.out_dir,
        plots_dir=args.plots_dir,
        cleanup_after=not args.keep_workloads,
    )


if __name__ == "__main__":
    main()
