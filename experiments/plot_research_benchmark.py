"""Generate comparative research plots from results/research_benchmark/benchmark_summary.csv."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path
from typing import Any, Dict, List

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

METHOD_LABELS = {
    "our_ilp_full": "Our Full ILP",
    "rocams_2024": "ROCAMS (2024)",
    "li_2024": "Li et al. (2024)",
    "two_stage_2022": "Two-Stage (2022)",
    "yan_2022": "Yan et al. (2022)",
    "tetris_2024": "Tetris MPC (2024)",
}

METHOD_COLORS = {
    "our_ilp_full": "#2563eb",
    "rocams_2024": "#059669",
    "li_2024": "#d97706",
    "two_stage_2022": "#7c3aed",
    "yan_2022": "#dc2626",
    "tetris_2024": "#0891b2",
}


def _load_csv(path: Path) -> List[Dict[str, Any]]:
    with path.open("r", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _grouped_bar_ci(
    rows: List[Dict[str, Any]],
    metric: str,
    ylabel: str,
    title: str,
    out_path: Path,
) -> None:
    scales = sorted({int(r["scale"]) for r in rows})
    methods = [m for m in METHOD_LABELS if any(r["method"] == m for r in rows)]
    x = np.arange(len(scales))
    width = 0.8 / max(1, len(methods))

    fig, ax = plt.subplots(figsize=(10.5, 5.0))
    for idx, m in enumerate(methods):
        means = []
        cis = []
        for sc in scales:
            match = [r for r in rows if int(r["scale"]) == sc and r["method"] == m]
            if match:
                means.append(float(match[0][f"{metric}_mean"]))
                cis.append(float(match[0][f"{metric}_ci95"]))
            else:
                means.append(0.0)
                cis.append(0.0)
        offset = (idx - (len(methods) - 1) / 2.0) * width
        ax.bar(
            x + offset,
            means,
            width,
            yerr=cis,
            capsize=3,
            label=METHOD_LABELS[m],
            color=METHOD_COLORS[m],
            edgecolor="black",
            linewidth=0.4,
        )

    ax.set_xticks(x)
    ax.set_xticklabels([f"{sc} containers" for sc in scales])
    ax.set_ylabel(ylabel)
    ax.set_title(title)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.legend(ncol=3, fontsize=8, loc="upper left")
    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=200)
    plt.close(fig)


def generate_all_plots(
    bench_dir: str | Path = "results/research_benchmark",
    plots_dir: str | Path = "results/research_benchmark/plots",
) -> None:
    bpath = Path(bench_dir)
    ppath = Path(plots_dir)
    ppath.mkdir(parents=True, exist_ok=True)
    rows = _load_csv(bpath / "benchmark_summary.csv")

    charts = [
        ("mean_interference", "Mean Pairwise Interference", "Pairwise Interference Comparison (95% CI)", "interference_comparison.png"),
        ("total_migrations", "Total Migrations (100 steps)", "Total Migration Count Comparison (95% CI)", "migrations_comparison.png"),
        ("total_migration_cost", "Total Migration Cost (GiB)", "Total Migration Cost Comparison (95% CI)", "migration_cost_comparison.png"),
        ("mean_cpu_imbalance", "CPU Utilization Std Dev", "CPU Load Imbalance Comparison (95% CI)", "cpu_imbalance_comparison.png"),
        ("mean_mem_imbalance", "Memory Utilization Std Dev", "Memory Load Imbalance Comparison (95% CI)", "mem_imbalance_comparison.png"),
        ("mean_nodes_used", "Mean Active Nodes", "Active Worker Nodes Comparison (95% CI)", "active_nodes_comparison.png"),
        ("capacity_violations", "Capacity Violation Node-Steps", "Physical Capacity Violations (95% CI)", "capacity_violations_comparison.png"),
        ("mean_runtime_sec", "Mean Solve Time (s)", "Scheduling Runtime & Scalability (95% CI)", "runtime_scalability_comparison.png"),
        ("common_objective_j", "Common Objective J = 10N + 2I + 5M", "Common Weighted Objective Score (95% CI)", "common_objective_comparison.png"),
    ]
    for metric, ylabel, title, fname in charts:
        _grouped_bar_ci(rows, metric, ylabel, title, ppath / fname)

    # Pareto frontier: Interference vs Migration Cost across scales
    fig, ax = plt.subplots(figsize=(8.5, 5.5))
    for m in METHOD_LABELS:
        sub = [r for r in rows if r["method"] == m]
        if not sub:
            continue
        xs = [float(r["total_migration_cost_mean"]) for r in sub]
        ys = [float(r["mean_interference_mean"]) for r in sub]
        ax.scatter(xs, ys, s=70, color=METHOD_COLORS[m], label=METHOD_LABELS[m], edgecolors="black")
        for r in sub:
            ax.annotate(f"N={r['scale']}", (float(r["total_migration_cost_mean"]), float(r["mean_interference_mean"])),
                        textcoords="offset points", xytext=(4, 4), fontsize=7)
    ax.set_xlabel("Total Migration Cost (GiB)")
    ax.set_ylabel("Mean Pairwise Interference")
    ax.set_title("Pareto Trade-Off: Interference vs. Migration Cost Across Scales")
    ax.grid(True, linestyle="--", alpha=0.35)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(ppath / "pareto_frontier_ci.png", dpi=200)
    plt.close(fig)

    # Prediction accuracy comparison (Li et al. vs Tetris)
    pred_rows = [r for r in rows if r["method"] in ("li_2024", "tetris_2024") and r.get("pred_mae_mean")]
    if pred_rows:
        fig, ax = plt.subplots(figsize=(7.5, 4.5))
        scales = sorted({int(r["scale"]) for r in pred_rows})
        x = np.arange(len(scales))
        w = 0.35
        for idx, m in enumerate(("li_2024", "tetris_2024")):
            maes = [
                float(next((r["pred_mae_mean"] for r in pred_rows if int(r["scale"]) == sc and r["method"] == m), 0.0))
                for sc in scales
            ]
            ax.bar(x + (idx - 0.5) * w, maes, w, label=METHOD_LABELS[m], color=METHOD_COLORS[m])
        ax.set_xticks(x)
        ax.set_xticklabels([f"{sc} containers" for sc in scales])
        ax.set_ylabel("Mean Absolute Error (MAE)")
        ax.set_title("Predictor Accuracy (Li: Interference MAE, Tetris: CPU Demand MAE)")
        ax.grid(axis="y", linestyle="--", alpha=0.35)
        ax.legend()
        fig.tight_layout()
        fig.savefig(ppath / "prediction_accuracy.png", dpi=200)
        plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description="Plot 6-scheduler research benchmark results.")
    parser.add_argument("--bench-dir", type=str, default="results/research_benchmark")
    parser.add_argument("--plots-dir", type=str, default="results/research_benchmark/plots")
    args = parser.parse_args()
    generate_all_plots(args.bench_dir, args.plots_dir)


if __name__ == "__main__":
    main()
