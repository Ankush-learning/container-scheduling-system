"""Scheduling optimization, placement preview, and approved Kubernetes migration service."""

from __future__ import annotations

import copy
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional

from fastapi import HTTPException, status

from backend.core.config import get_default_namespace, is_read_only_mode, read_platform_config
from backend.core.security import assert_write_allowed, cluster_guard, validate_workload_namespace
from backend.schemas.scheduler import (
    ApplyPlacementRequest,
    ApplyPlacementResponse,
    MigrationDiff,
    NodeUtilizationSummary,
    ObjectiveBreakdown,
    OptimizeRequest,
    OptimizeResponse,
    PodMigrationStatus,
    SchedulerHistoryItem,
)
from backend.services.cluster_service import ClusterService
from src.baselines import FirstFitPlacer, make_placer
from src.config import build_nodes
from src.interference import InterferenceEstimator, total_placement_interference
from src.model import compute_migration_stats
from src.workload import generate_workload


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _compute_node_utilization(
    placement: Mapping[str, str],
    containers: Mapping[str, Mapping[str, Any]],
    nodes: Mapping[str, Mapping[str, float]],
) -> List[NodeUtilizationSummary]:
    load_cpu = {m: 0.0 for m in nodes}
    load_mem = {m: 0.0 for m in nodes}
    members: Dict[str, List[str]] = {m: [] for m in nodes}

    for cid, node_name in placement.items():
        if node_name in nodes and cid in containers:
            load_cpu[node_name] += float(containers[cid]["cpu"])
            load_mem[node_name] += float(containers[cid]["mem"])
            members[node_name].append(cid)

    summaries: List[NodeUtilizationSummary] = []
    for m in sorted(nodes.keys()):
        cap_cpu = float(nodes[m]["cpu"])
        cap_mem = float(nodes[m]["mem"])
        used_cpu = round(load_cpu[m], 4)
        used_mem = round(load_mem[m], 2)
        summaries.append(
            NodeUtilizationSummary(
                node=m,
                cpu_capacity=cap_cpu,
                mem_capacity_mib=cap_mem,
                cpu_used=used_cpu,
                mem_used_mib=used_mem,
                cpu_pct=round(100.0 * used_cpu / max(cap_cpu, 1e-9), 2),
                mem_pct=round(100.0 * used_mem / max(cap_mem, 1e-9), 2),
                containers=sorted(members[m]),
            )
        )
    return summaries


class SchedulerService:
    """Runs the existing PuLP/baseline placement engine and manages previews/migrations."""

    def __init__(self, cluster_service: ClusterService) -> None:
        self.cluster_service = cluster_service
        self._latest_by_mode: Dict[str, OptimizeResponse] = {}
        self._history: List[SchedulerHistoryItem] = []

    def get_latest_placement(self, mode: Optional[str] = None) -> Optional[OptimizeResponse]:
        if mode:
            return self._latest_by_mode.get(mode)
        return self._latest_by_mode.get("kubernetes") or self._latest_by_mode.get("simulation")

    def get_history(self) -> List[SchedulerHistoryItem]:
        return list(reversed(self._history))

    def optimize(self, req: OptimizeRequest) -> OptimizeResponse:
        cfg = copy.deepcopy(read_platform_config())
        cfg["cluster"]["headroom_ratio"] = float(req.headroom_ratio)
        cfg["ilp"]["weights"]["w1_nodes"] = float(req.w1_nodes)
        cfg["ilp"]["weights"]["w2_interference"] = float(req.w2_interference)
        cfg["ilp"]["weights"]["w3_migration"] = float(req.w3_migration)
        cfg["ilp"]["time_limit_seconds"] = int(req.time_limit_seconds)
        if req.max_ilp_containers is not None:
            cfg["ilp"]["greedy_fallback"]["max_ilp_containers"] = int(req.max_ilp_containers)
        cfg["interference"]["source"] = req.interference_source

        mem_unit_mib = float(cfg["ilp"].get("migration_mem_unit_mib", 1024.0))

        if req.mode == "simulation":
            nodes = build_nodes(
                cfg,
                num_containers=req.num_containers,
                num_nodes=req.num_nodes,
                node_cpu=req.node_cpu,
                node_mem_mib=req.node_mem_mib,
            )
            trace = generate_workload(req.num_containers, 3, cfg, seed=req.seed)
            initial_containers = trace[0]
            containers = trace[2]
            init_res = FirstFitPlacer(headroom_ratio=req.headroom_ratio).place(
                initial_containers, nodes
            )
            current_placement = init_res.placement or {}
        else:
            ns = validate_workload_namespace(req.namespace or get_default_namespace())
            snapshot = self.cluster_service.get_cluster_snapshot(ns)
            worker_nodes = [n for n in snapshot.nodes if n.role == "worker" and n.ready]
            if not worker_nodes:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="No Ready Kubernetes worker nodes found.",
                )
            nodes = {
                n.name: {"cpu": n.logical_cpu, "mem": n.logical_mem_mib}
                for n in worker_nodes
            }
            containers = {}
            current_placement = {}
            for pod in snapshot.pods:
                if pod.phase not in ("Running", "Pending"):
                    continue
                eff_cpu = pod.live_cpu if pod.live_cpu is not None else max(0.05, pod.requested_cpu)
                eff_mem = (
                    pod.live_mem_mib
                    if pod.live_mem_mib is not None
                    else max(32.0, pod.requested_mem_mib)
                )
                containers[pod.workload] = {
                    "cpu": round(float(eff_cpu), 4),
                    "mem": round(float(eff_mem), 2),
                    "profile": pod.profile,
                }
                if pod.node_name and pod.node_name in nodes:
                    current_placement[pod.workload] = pod.node_name

            if not containers:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"No schedulable pods found in namespace '{ns}'.",
                )

        estimator = InterferenceEstimator(cfg)
        pairwise = estimator.estimate(containers, nodes)

        research_methods = {
            "rocams_2024",
            "li_2024",
            "two_stage_2022",
            "yan_2022",
            "tetris_2024",
        }
        if req.method in research_methods:
            from experiments.run_research_benchmark import build_schedulers

            sched = build_schedulers(cfg, time_limit_seconds=int(req.time_limit_seconds))[req.method]
            sched.reset(seed=req.seed)
            dec = sched.schedule(
                containers=containers,
                nodes=nodes,
                previous_placement=current_placement if current_placement else None,
                workload_state={
                    "step": 0,
                    "history": [containers],
                    "pairwise_interference": pairwise,
                    "config": cfg,
                },
            )
            from src.model import PlacementResult

            result = PlacementResult(
                placement=dec.placement,
                status=dec.status,
                objective=dec.native_objective,
                solve_time_sec=dec.runtime_sec,
            )
        else:
            placer = make_placer(req.method, cfg)
            result = placer.place(
                containers=containers,
                nodes=nodes,
                interference=pairwise,
                current=current_placement if current_placement else None,
            )

        if result.placement is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Solver '{req.method}' could not find a feasible placement (status={result.status}).",
            )

        proposed = result.placement
        nodes_used = len(set(proposed.values()))
        total_interf = total_placement_interference(proposed, pairwise)
        mig_count, mig_cost = compute_migration_stats(
            current_placement, proposed, containers, mem_unit_mib=mem_unit_mib
        )

        # Compute objective components consistent with src/model.py
        eff_w2 = 0.0 if req.method == "ilp_no_interference" else float(req.w2_interference)
        eff_w3 = 0.0 if req.method == "ilp_no_migration" else float(req.w3_migration)
        w1_term = float(req.w1_nodes) * nodes_used
        w2_term = eff_w2 * total_interf
        w3_term = eff_w3 * mig_cost
        total_obj = (
            float(result.objective)
            if result.objective is not None
            else (w1_term + w2_term + w3_term)
        )

        migrations: List[MigrationDiff] = []
        for cid in sorted(proposed.keys()):
            from_node = current_placement.get(cid)
            to_node = proposed[cid]
            if from_node is not None and from_node != to_node:
                c_mem = float(containers[cid]["mem"])
                migrations.append(
                    MigrationDiff(
                        container=cid,
                        from_node=from_node,
                        to_node=to_node,
                        cpu=float(containers[cid]["cpu"]),
                        mem_mib=c_mem,
                        migration_cost=round(c_mem / mem_unit_mib, 4),
                    )
                )

        run_id = f"opt_{uuid.uuid4().hex[:10]}"
        now = _utc_now()
        response = OptimizeResponse(
            run_id=run_id,
            mode=req.mode,
            method=req.method,
            interference_source=req.interference_source,
            status=result.status,
            solve_time_sec=round(result.solve_time_sec, 6),
            locks_relaxed=result.locks_relaxed,
            nodes_used=nodes_used,
            total_nodes=len(nodes),
            total_interference=round(total_interf, 6),
            migration_count=mig_count,
            migration_cost=round(mig_cost, 6),
            objective_breakdown=ObjectiveBreakdown(
                w1_nodes_term=round(w1_term, 4),
                w2_interference_term=round(w2_term, 4),
                w3_migration_term=round(w3_term, 4),
                total_objective=round(total_obj, 4),
            ),
            current_placement=current_placement,
            proposed_placement=proposed,
            migrations=migrations,
            containers=containers,
            before_utilization=_compute_node_utilization(current_placement, containers, nodes),
            after_utilization=_compute_node_utilization(proposed, containers, nodes),
            created_at=now,
        )

        self._latest_by_mode[req.mode] = response
        self._history.append(
            SchedulerHistoryItem(
                run_id=run_id,
                mode=req.mode,
                method=req.method,
                status=result.status,
                nodes_used=nodes_used,
                total_interference=round(total_interf, 6),
                migration_count=mig_count,
                migration_cost=round(mig_cost, 6),
                solve_time_sec=round(result.solve_time_sec, 6),
                created_at=now,
                applied=False,
            )
        )
        return response

    def apply_kubernetes_placement(self, req: ApplyPlacementRequest) -> ApplyPlacementResponse:
        if not req.approved:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Explicit user approval (approved=true) is required before applying Kubernetes migrations.",
            )
        assert_write_allowed(is_read_only_mode())
        ns = validate_workload_namespace(req.namespace or get_default_namespace())

        with cluster_guard.acquire("apply_placement"):
            adapter = self.cluster_service.get_adapter(ns)
            current = adapter.get_current_placement()
            worker_nodes = set(adapter.list_worker_nodes())

            for wl, target_node in req.proposed_placement.items():
                if worker_nodes and target_node not in worker_nodes:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Target node '{target_node}' for workload '{wl}' is not a valid worker node.",
                    )

            results: List[PodMigrationStatus] = []
            migrated: List[str] = []

            for wl, target_node in sorted(req.proposed_placement.items()):
                if current.get(wl) == target_node:
                    results.append(
                        PodMigrationStatus(
                            workload=wl,
                            target_node=target_node,
                            status="unchanged",
                            detail="Already running on target node.",
                        )
                    )
                    continue
                try:
                    patched = adapter.apply_placement(
                        target_placement={wl: target_node},
                        current_placement=current,
                    )
                    if patched:
                        migrated.extend(patched)
                        results.append(
                            PodMigrationStatus(
                                workload=wl,
                                target_node=target_node,
                                status="migrated",
                                detail=f"Patched Deployment nodeSelector to {target_node}",
                            )
                        )
                    else:
                        results.append(
                            PodMigrationStatus(
                                workload=wl,
                                target_node=target_node,
                                status="unchanged",
                            )
                        )
                except Exception as exc:
                    results.append(
                        PodMigrationStatus(
                            workload=wl,
                            target_node=target_node,
                            status="failed",
                            detail=str(exc),
                        )
                    )

            rollout_ready = True
            if migrated and req.wait_for_rollout:
                rollout_ready = adapter.wait_for_placement_ready(
                    req.proposed_placement, timeout_sec=req.rollout_timeout_sec
                )

            refreshed = adapter.get_current_placement()
            if self._history:
                self._history[-1].applied = True

            return ApplyPlacementResponse(
                applied=True,
                namespace=ns,
                migrated_workloads=migrated,
                rollout_ready=rollout_ready,
                results=results,
                current_placement=refreshed,
                timestamp=_utc_now(),
            )
