"""Background subprocess experiment manager with allowlist, logging, and cancellation."""

from __future__ import annotations

import copy
import json
import logging
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from fastapi import HTTPException, status

from backend.core.config import (
    REPO_ROOT,
    UI_EXPERIMENTS_DIR,
    ensure_directories,
    is_read_only_mode,
    read_platform_config,
)
from backend.core.security import (
    ALLOWED_EXPERIMENT_MODULES,
    assert_write_allowed,
    cluster_guard,
    validate_workload_namespace,
)
from backend.schemas.experiments import (
    ExperimentLogsResponse,
    ExperimentMetadata,
    K8sResearchBenchmarkRequest,
    KubernetesExperimentRequest,
    ResearchBenchmarkRequest,
    SimulationExperimentRequest,
)

logger = logging.getLogger(__name__)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ExperimentManager:
    """Manages background simulation and Kubernetes experiments via subprocesses."""

    def __init__(self) -> None:
        ensure_directories()
        self._lock = threading.Lock()
        self._processes: Dict[str, subprocess.Popen[Any]] = {}
        self._cancelled_ids: set[str] = set()
        self._reconcile_stale_experiments()

    def _meta_path(self, experiment_id: str) -> Path:
        return UI_EXPERIMENTS_DIR / experiment_id / "metadata.json"

    def _read_meta(self, experiment_id: str) -> Optional[ExperimentMetadata]:
        mp = self._meta_path(experiment_id)
        if not mp.exists():
            return None
        data = json.loads(mp.read_text(encoding="utf-8"))
        return ExperimentMetadata(**data)

    def _write_meta(self, meta: ExperimentMetadata) -> None:
        mp = self._meta_path(meta.experiment_id)
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_text(meta.model_dump_json(indent=2), encoding="utf-8")

    def _reconcile_stale_experiments(self) -> None:
        """Mark any leftover running/queued experiments from a prior process as failed."""
        if not UI_EXPERIMENTS_DIR.exists():
            return
        for d in UI_EXPERIMENTS_DIR.iterdir():
            mp = d / "metadata.json"
            if not mp.exists():
                continue
            try:
                meta = ExperimentMetadata(**json.loads(mp.read_text(encoding="utf-8")))
                if meta.status in ("queued", "running"):
                    meta.status = "failed"
                    meta.finished_at = _utc_now()
                    meta.error = "Backend restarted while experiment was running."
                    self._write_meta(meta)
            except Exception as exc:
                logger.warning("Failed to reconcile metadata in %s: %s", d, exc)

    def list_experiments(self) -> List[ExperimentMetadata]:
        ensure_directories()
        items: List[ExperimentMetadata] = []
        for d in UI_EXPERIMENTS_DIR.iterdir():
            mp = d / "metadata.json"
            if not mp.exists():
                continue
            try:
                items.append(ExperimentMetadata(**json.loads(mp.read_text(encoding="utf-8"))))
            except Exception:
                continue
        items.sort(key=lambda m: m.created_at, reverse=True)
        return items

    def get_experiment(self, experiment_id: str) -> ExperimentMetadata:
        meta = self._read_meta(experiment_id)
        if meta is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Experiment '{experiment_id}' not found.",
            )
        return meta

    def get_logs(self, experiment_id: str) -> ExperimentLogsResponse:
        meta = self.get_experiment(experiment_id)
        exp_dir = UI_EXPERIMENTS_DIR / experiment_id
        stdout_path = exp_dir / "stdout.log"
        stderr_path = exp_dir / "stderr.log"
        stdout = stdout_path.read_text(encoding="utf-8", errors="replace") if stdout_path.exists() else ""
        stderr = stderr_path.read_text(encoding="utf-8", errors="replace") if stderr_path.exists() else ""
        return ExperimentLogsResponse(
            experiment_id=experiment_id,
            status=meta.status,
            stdout=stdout,
            stderr=stderr,
        )

    def launch_simulation(self, req: SimulationExperimentRequest) -> ExperimentMetadata:
        exp_id = f"sim_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        exp_dir = UI_EXPERIMENTS_DIR / exp_id
        res_dir = exp_dir / "results"
        plots_dir = exp_dir / "plots"
        res_dir.mkdir(parents=True, exist_ok=True)
        plots_dir.mkdir(parents=True, exist_ok=True)

        # Build isolated config.yaml for this experiment
        cfg = copy.deepcopy(read_platform_config())
        cfg["cluster"]["headroom_ratio"] = float(req.headroom_ratio)
        cfg["cluster"]["default_node_cpu"] = float(req.node_cpu)
        cfg["cluster"]["default_node_mem_mib"] = float(req.node_mem_mib)
        for sc in req.scales:
            if sc in cfg["cluster"].get("scales", {}):
                cfg["cluster"]["scales"][sc]["cpu"] = float(req.node_cpu)
                cfg["cluster"]["scales"][sc]["mem_mib"] = float(req.node_mem_mib)
        cfg["cluster"]["auto_scale"]["cpu"] = float(req.node_cpu)
        cfg["cluster"]["auto_scale"]["mem_mib"] = float(req.node_mem_mib)
        cfg["ilp"]["weights"]["w1_nodes"] = float(req.w1_nodes)
        cfg["ilp"]["weights"]["w2_interference"] = float(req.w2_interference)
        cfg["ilp"]["weights"]["w3_migration"] = float(req.w3_migration)
        cfg["ilp"]["time_limit_seconds"] = int(req.time_limit_seconds)
        cfg["ilp"]["greedy_fallback"]["max_ilp_containers"] = int(req.max_ilp_containers)
        cfg["simulation"]["change_threshold"] = float(req.change_threshold)
        cfg["simulation"]["hysteresis_steps"] = int(req.hysteresis_steps)
        cfg["interference"]["source"] = req.interference_source

        cfg_path = exp_dir / "config.yaml"
        cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

        module = ALLOWED_EXPERIMENT_MODULES["simulation"]
        cmd = [
            sys.executable,
            "-u",
            "-m",
            module,
            "--scales",
            *[str(s) for s in req.scales],
            "--seeds",
            str(req.num_seeds),
            "--seed-start",
            str(req.seed_start),
            "--steps",
            str(req.num_steps),
            "--time-limit",
            str(req.time_limit_seconds),
            "--max-ilp-containers",
            str(req.max_ilp_containers),
            "--workers",
            "1",
            "--out-dir",
            str(res_dir),
            "--config",
            str(cfg_path),
            "--methods",
            *req.methods,
        ]
        if not req.run_scalability_probe:
            cmd.append("--skip-scalability")

        meta = ExperimentMetadata(
            experiment_id=exp_id,
            kind="simulation",
            name=req.name or f"Simulation ({','.join(str(s) for s in req.scales)} containers)",
            status="queued",
            progress_pct=0.0,
            created_at=_utc_now(),
            config=req.model_dump(),
            result_dir=str(res_dir),
        )
        self._write_meta(meta)
        self._start_subprocess(exp_id, exp_dir, cmd, acquire_cluster_lock=False)
        return self.get_experiment(exp_id)

    def launch_k8s_research_benchmark(self, req: K8sResearchBenchmarkRequest) -> ExperimentMetadata:
        if not req.approved:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Explicit approval (approved=true) is required to run a live Kubernetes benchmark.",
            )
        assert_write_allowed(is_read_only_mode())
        ns = validate_workload_namespace(req.namespace)

        if cluster_guard.active_operation is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cluster operation already in progress: {cluster_guard.active_operation}",
            )

        exp_id = f"k8s_bench_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        exp_dir = UI_EXPERIMENTS_DIR / exp_id
        res_dir = exp_dir / "results"
        res_dir.mkdir(parents=True, exist_ok=True)

        module = ALLOWED_EXPERIMENT_MODULES["k8s_research_benchmark"]
        cmd = [
            sys.executable,
            "-u",
            "-m",
            module,
            "--seeds",
            *[str(s) for s in req.seeds],
            "--steps",
            str(req.num_steps),
            "--containers",
            str(req.num_containers),
            "--settle-seconds",
            str(req.settle_seconds),
            "--interference",
            req.interference_source,
            "--namespace",
            ns,
            "--time-limit",
            str(req.time_limit_seconds),
            "--out-dir",
            str(res_dir),
        ]
        if not req.cleanup_after:
            cmd.append("--keep-workloads")

        meta = ExperimentMetadata(
            experiment_id=exp_id,
            kind="k8s_research_benchmark",
            name=req.name or f"Live K8s 6-Paper Benchmark ({req.num_containers} pods, {req.num_steps} steps)",
            status="queued",
            progress_pct=0.0,
            created_at=_utc_now(),
            config=req.model_dump(),
            result_dir=str(res_dir),
        )
        self._write_meta(meta)
        self._start_subprocess(exp_id, exp_dir, cmd, acquire_cluster_lock=True)
        return self.get_experiment(exp_id)

    def launch_kubernetes(self, req: KubernetesExperimentRequest) -> ExperimentMetadata:
        if not req.approved:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Explicit approval (approved=true) is required to run a live Kubernetes experiment.",
            )
        assert_write_allowed(is_read_only_mode())
        ns = validate_workload_namespace(req.namespace)

        if cluster_guard.active_operation is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cluster operation already in progress: {cluster_guard.active_operation}",
            )

        exp_id = f"k8s_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        exp_dir = UI_EXPERIMENTS_DIR / exp_id
        res_dir = exp_dir / "results"
        plots_dir = exp_dir / "plots"
        res_dir.mkdir(parents=True, exist_ok=True)
        plots_dir.mkdir(parents=True, exist_ok=True)

        module = ALLOWED_EXPERIMENT_MODULES["kubernetes"]
        cmd = [
            sys.executable,
            "-u",
            "-m",
            module,
            "--seeds",
            *[str(s) for s in req.seeds],
            "--steps",
            str(req.num_steps),
            "--containers",
            str(req.num_containers),
            "--settle-seconds",
            str(req.settle_seconds),
            "--interference",
            req.interference_source,
            "--namespace",
            ns,
            "--out-dir",
            str(res_dir),
            "--plots-dir",
            str(plots_dir),
            "--methods",
            *req.methods,
        ]
        if not req.cleanup_after:
            cmd.append("--keep-workloads")

        meta = ExperimentMetadata(
            experiment_id=exp_id,
            kind="kubernetes",
            name=req.name or f"Kubernetes ({req.num_containers} pods, {req.num_steps} steps)",
            status="queued",
            progress_pct=0.0,
            created_at=_utc_now(),
            config=req.model_dump(),
            result_dir=str(res_dir),
        )
        self._write_meta(meta)
        self._start_subprocess(exp_id, exp_dir, cmd, acquire_cluster_lock=True)
        return self.get_experiment(exp_id)

    def launch_research_benchmark(self, req: ResearchBenchmarkRequest) -> ExperimentMetadata:
        exp_id = f"bench_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        exp_dir = UI_EXPERIMENTS_DIR / exp_id
        res_dir = exp_dir / "results"
        res_dir.mkdir(parents=True, exist_ok=True)

        module = ALLOWED_EXPERIMENT_MODULES["research_benchmark"]
        cmd = [
            sys.executable,
            "-u",
            "-m",
            module,
            "--scales",
            *[str(s) for s in req.scales],
            "--seeds",
            str(req.num_seeds),
            "--seed-start",
            str(req.seed_start),
            "--steps",
            str(req.num_steps),
            "--time-limit",
            str(req.time_limit_seconds),
            "--workers",
            "1",
            "--out-dir",
            str(res_dir),
        ]

        meta = ExperimentMetadata(
            experiment_id=exp_id,
            kind="research_benchmark",
            name=req.name or f"6-Paper Benchmark ({','.join(str(s) for s in req.scales)} containers)",
            status="queued",
            progress_pct=0.0,
            created_at=_utc_now(),
            config=req.model_dump(),
            result_dir=str(res_dir),
        )
        self._write_meta(meta)
        self._start_subprocess(exp_id, exp_dir, cmd, acquire_cluster_lock=False)
        return self.get_experiment(exp_id)

    def launch_k8s_research_benchmark(self, req: K8sResearchBenchmarkRequest) -> ExperimentMetadata:
        if not req.approved:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Explicit approval (approved=true) is required to run a live Kubernetes benchmark.",
            )
        assert_write_allowed(is_read_only_mode())
        ns = validate_workload_namespace(req.namespace)

        if cluster_guard.active_operation is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cluster operation already in progress: {cluster_guard.active_operation}",
            )

        exp_id = f"k8s_bench_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        exp_dir = UI_EXPERIMENTS_DIR / exp_id
        res_dir = exp_dir / "results"
        res_dir.mkdir(parents=True, exist_ok=True)

        module = ALLOWED_EXPERIMENT_MODULES["k8s_research_benchmark"]
        cmd = [
            sys.executable,
            "-u",
            "-m",
            module,
            "--seeds",
            *[str(s) for s in req.seeds],
            "--steps",
            str(req.num_steps),
            "--containers",
            str(req.num_containers),
            "--settle-seconds",
            str(req.settle_seconds),
            "--interference",
            req.interference_source,
            "--namespace",
            ns,
            "--time-limit",
            str(req.time_limit_seconds),
            "--out-dir",
            str(res_dir),
        ]
        if not req.cleanup_after:
            cmd.append("--keep-workloads")

        meta = ExperimentMetadata(
            experiment_id=exp_id,
            kind="k8s_research_benchmark",
            name=req.name or f"Live K8s 6-Paper Benchmark ({req.num_containers} pods, {req.num_steps} steps)",
            status="queued",
            progress_pct=0.0,
            created_at=_utc_now(),
            config=req.model_dump(),
            result_dir=str(res_dir),
        )
        self._write_meta(meta)
        self._start_subprocess(exp_id, exp_dir, cmd, acquire_cluster_lock=True)
        return self.get_experiment(exp_id)

    def _start_subprocess(
        self,
        experiment_id: str,
        exp_dir: Path,
        cmd: List[str],
        acquire_cluster_lock: bool,
    ) -> None:
        stdout_file = (exp_dir / "stdout.log").open("w", encoding="utf-8")
        stderr_file = (exp_dir / "stderr.log").open("w", encoding="utf-8")

        proc = subprocess.Popen(
            cmd,
            cwd=str(REPO_ROOT),
            stdout=stdout_file,
            stderr=stderr_file,
            text=True,
        )

        with self._lock:
            self._processes[experiment_id] = proc

        meta = self.get_experiment(experiment_id)
        meta.status = "running"
        meta.started_at = _utc_now()
        meta.pid = proc.pid
        meta.progress_pct = 5.0
        self._write_meta(meta)

        def _monitor() -> None:
            try:
                if acquire_cluster_lock:
                    with cluster_guard.acquire(f"experiment:{experiment_id}"):
                        rc = proc.wait()
                else:
                    rc = proc.wait()
            except HTTPException:
                rc = proc.wait()
            finally:
                stdout_file.close()
                stderr_file.close()
                with self._lock:
                    self._processes.pop(experiment_id, None)
                    was_cancelled = experiment_id in self._cancelled_ids
                    self._cancelled_ids.discard(experiment_id)

                current = self._read_meta(experiment_id)
                if current is not None:
                    current.exit_code = rc
                    current.finished_at = _utc_now()
                    res_dir = exp_dir / "results"
                    has_res = res_dir.exists() and any(res_dir.glob("*.csv"))
                    current.has_results = has_res
                    if was_cancelled:
                        current.status = "cancelled"
                    elif rc == 0:
                        current.status = "completed"
                        current.progress_pct = 100.0
                    else:
                        current.status = "failed"
                        err_txt = (exp_dir / "stderr.log").read_text(encoding="utf-8", errors="replace")
                        current.error = err_txt.strip()[-1000:] if err_txt.strip() else f"Exited with code {rc}"
                    self._write_meta(current)

        thread = threading.Thread(target=_monitor, daemon=True, name=f"exp-{experiment_id}")
        thread.start()

    def cancel_experiment(self, experiment_id: str) -> ExperimentMetadata:
        meta = self.get_experiment(experiment_id)
        with self._lock:
            proc = self._processes.get(experiment_id)
            if proc is None:
                if meta.status in ("completed", "failed", "cancelled"):
                    return meta
                meta.status = "cancelled"
                meta.finished_at = _utc_now()
                self._write_meta(meta)
                return meta
            self._cancelled_ids.add(experiment_id)

        proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2.0)

        time.sleep(0.05)
        return self.get_experiment(experiment_id)
