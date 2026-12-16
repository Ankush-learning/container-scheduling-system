"""Service for reading and aggregating CSV/JSON results from research and UI experiments."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.core.config import (
    DATA_DIR,
    INTERFERENCE_RESULTS_DIR,
    K8S_RESULTS_DIR,
    SIM_RESULTS_DIR,
    UI_EXPERIMENTS_DIR,
)


def _read_csv_rows(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    with path.open("r", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    parsed: List[Dict[str, Any]] = []
    for row in rows:
        item: Dict[str, Any] = {}
        for k, v in row.items():
            if v is None or v == "":
                item[k] = None
                continue
            if v in ("True", "true"):
                item[k] = True
                continue
            if v in ("False", "false"):
                item[k] = False
                continue
            try:
                if "." in v or "e" in v.lower():
                    item[k] = float(v)
                else:
                    item[k] = int(v)
            except ValueError:
                item[k] = v
        parsed.append(item)
    return parsed


def _read_json(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


class ResultsService:
    """Reads simulation, Kubernetes, interference, and UI experiment results."""

    def get_experiment_results(self, experiment_id: str) -> Optional[Dict[str, Any]]:
        exp_dir = UI_EXPERIMENTS_DIR / experiment_id
        meta_path = exp_dir / "metadata.json"
        if not meta_path.exists():
            return None
        meta = _read_json(meta_path)
        res_dir = exp_dir / "results"
        kind = meta.get("kind", "simulation")

        if kind == "simulation":
            summary = _read_csv_rows(res_dir / "sim_summary.csv")
            runs = _read_csv_rows(res_dir / "sim_runs.csv")
            scalability = _read_csv_rows(res_dir / "ilp_scalability.csv")
            traces: Dict[str, List[Dict[str, Any]]] = {}
            if res_dir.exists():
                for tf in sorted(res_dir.glob("trace_*.csv")):
                    traces[tf.stem] = _read_csv_rows(tf)
        elif kind in ("research_benchmark", "k8s_research_benchmark"):
            summary = _read_csv_rows(res_dir / "benchmark_summary.csv")
            runs = _read_csv_rows(res_dir / "benchmark_runs.csv")
            scalability = []
            traces = {}
        else:
            summary = _read_csv_rows(res_dir / "k8s_summary.csv")
            runs = _read_csv_rows(res_dir / "k8s_runs.csv")
            scalability = []
            traces = {}
            if res_dir.exists():
                for tf in sorted(res_dir.glob("k8s_*.csv")):
                    if tf.name in ("k8s_summary.csv", "k8s_runs.csv"):
                        continue
                    traces[tf.stem] = _read_csv_rows(tf)

        return {
            "experiment_id": experiment_id,
            "kind": kind,
            "status": meta.get("status", "unknown"),
            "metadata": meta,
            "summary": summary,
            "runs": runs,
            "scalability": scalability,
            "traces": traces,
        }

    def get_analytics_summary(self) -> Dict[str, Any]:
        sim_meta = _read_json(SIM_RESULTS_DIR / "run_metadata.json")
        k8s_meta = _read_json(K8S_RESULTS_DIR / "k8s_metadata.json")

        ui_exps: List[Dict[str, Any]] = []
        if UI_EXPERIMENTS_DIR.exists():
            for d in sorted(UI_EXPERIMENTS_DIR.iterdir(), reverse=True):
                mp = d / "metadata.json"
                if mp.exists():
                    m = _read_json(mp)
                    ui_exps.append(
                        {
                            "experiment_id": m.get("experiment_id", d.name),
                            "kind": m.get("kind", "simulation"),
                            "name": m.get("name", d.name),
                            "status": m.get("status", "unknown"),
                            "created_at": m.get("created_at"),
                            "has_results": m.get("has_results", False),
                        }
                    )

        return {
            "sim_available": (SIM_RESULTS_DIR / "sim_summary.csv").exists(),
            "k8s_available": (K8S_RESULTS_DIR / "k8s_summary.csv").exists(),
            "interference_available": (DATA_DIR / "measured_interference.json").exists(),
            "sim_metadata": sim_meta,
            "k8s_metadata": k8s_meta,
            "ui_experiment_count": len(ui_exps),
            "available_experiments": ui_exps,
        }

    def get_comparison(
        self,
        source: str = "simulation",
        experiment_id: Optional[str] = None,
        scale: Optional[int] = None,
        method: Optional[str] = None,
    ) -> Dict[str, Any]:
        if experiment_id:
            exp_res = self.get_experiment_results(experiment_id)
            if exp_res is None:
                return {"source": source, "experiment_id": experiment_id, "summary": [], "traces": {}}
            summary = exp_res["summary"]
            traces = exp_res["traces"]
            source = exp_res["kind"]
        elif source == "kubernetes":
            summary = _read_csv_rows(K8S_RESULTS_DIR / "k8s_summary.csv")
            traces = {}
            if K8S_RESULTS_DIR.exists():
                for tf in sorted(K8S_RESULTS_DIR.glob("k8s_*.csv")):
                    if tf.name not in ("k8s_summary.csv", "k8s_runs.csv"):
                        traces[tf.stem] = _read_csv_rows(tf)
        else:
            summary = _read_csv_rows(SIM_RESULTS_DIR / "sim_summary.csv")
            traces = {}
            if SIM_RESULTS_DIR.exists():
                for tf in sorted(SIM_RESULTS_DIR.glob("trace_*.csv")):
                    traces[tf.stem] = _read_csv_rows(tf)

        if scale is not None:
            summary = [r for r in summary if r.get("scale") == scale]
        if method:
            summary = [r for r in summary if r.get("method") == method]

        return {
            "source": source,
            "experiment_id": experiment_id,
            "summary": summary,
            "traces": traces,
        }

    def get_scalability(self, experiment_id: Optional[str] = None) -> Dict[str, Any]:
        if experiment_id:
            path = UI_EXPERIMENTS_DIR / experiment_id / "results" / "ilp_scalability.csv"
            rows = _read_csv_rows(path)
            summary = _read_csv_rows(UI_EXPERIMENTS_DIR / experiment_id / "results" / "sim_summary.csv")
        else:
            rows = _read_csv_rows(SIM_RESULTS_DIR / "ilp_scalability.csv")
            summary = _read_csv_rows(SIM_RESULTS_DIR / "sim_summary.csv")
        return {"ilp_scalability": rows, "sim_summary": summary}

    def get_interference_data(self) -> Dict[str, Any]:
        measured = _read_json(DATA_DIR / "measured_interference.json")
        pair_summary = _read_csv_rows(INTERFERENCE_RESULTS_DIR / "pair_summary.csv")
        return {
            "measured_matrix": measured,
            "pair_summary": pair_summary,
        }

    def get_migrations_data(
        self,
        source: str = "simulation",
        experiment_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        comp = self.get_comparison(source=source, experiment_id=experiment_id)
        return {
            "source": comp["source"],
            "experiment_id": experiment_id,
            "summary": comp["summary"],
            "traces": comp["traces"],
        }

    def get_research_benchmark(self, scale: Optional[int] = None) -> Dict[str, Any]:
        from backend.core.config import RESULTS_DIR

        bench_dir = RESULTS_DIR / "research_benchmark"
        summary = _read_csv_rows(bench_dir / "benchmark_summary.csv")
        stats = _read_csv_rows(bench_dir / "statistical_tests.csv")
        metadata = _read_json(bench_dir / "benchmark_metadata.json")
        if scale is not None:
            summary = [r for r in summary if r.get("scale") == scale]
            stats = [r for r in stats if r.get("scale") == scale]
        return {
            "available": len(summary) > 0,
            "summary": summary,
            "statistical_tests": stats,
            "metadata": metadata,
        }
