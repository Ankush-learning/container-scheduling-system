"""Kubernetes cluster discovery, live metrics collection, and health service."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.core.config import get_default_namespace, is_read_only_mode, read_platform_config
from backend.core.security import cluster_guard, validate_workload_namespace
from backend.schemas.cluster import (
    ClusterHealthResponse,
    ClusterMetricsResponse,
    NodeInfo,
    PodInfo,
)
from src.k8s_adapter import (
    APP_LABEL_KEY,
    APP_LABEL_VAL,
    PROFILE_LABEL_KEY,
    WORKLOAD_LABEL_KEY,
    K8sAdapter,
    parse_k8s_cpu,
    parse_k8s_mem_mib,
)

logger = logging.getLogger(__name__)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _create_k8s_adapter(namespace: str) -> K8sAdapter:
    """Create a K8sAdapter using kubeconfig or in-cluster service account."""
    import os
    from kubernetes import client, config as k8s_config

    existing_no_proxy = os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or ""
    bypass = [x.strip() for x in existing_no_proxy.split(",") if x.strip()]
    for host in ("127.0.0.1", "localhost"):
        if host not in bypass:
            bypass.append(host)
    no_proxy_val = ",".join(bypass)
    os.environ["NO_PROXY"] = no_proxy_val
    os.environ["no_proxy"] = no_proxy_val

    try:
        k8s_config.load_kube_config()
    except Exception:
        k8s_config.load_incluster_config()

    return K8sAdapter(
        namespace=namespace,
        core_api=client.CoreV1Api(),
        apps_api=client.AppsV1Api(),
        custom_api=client.CustomObjectsApi(),
    )


class ClusterService:
    """Service for Kubernetes cluster discovery and live telemetry."""

    def __init__(self, adapter_factory: Optional[Callable[[str], K8sAdapter]] = None) -> None:
        self._adapter_factory = adapter_factory or _create_k8s_adapter

    def get_adapter(self, namespace: Optional[str] = None) -> K8sAdapter:
        ns = validate_workload_namespace(namespace or get_default_namespace())
        return self._adapter_factory(ns)

    def get_health(self, namespace: Optional[str] = None) -> ClusterHealthResponse:
        ns = validate_workload_namespace(namespace or get_default_namespace())
        read_only = is_read_only_mode()
        try:
            adapter = self.get_adapter(ns)
            nodes = adapter.core_api.list_node().items
            workers = []
            ready_count = 0
            for n in nodes:
                labels = n.metadata.labels or {}
                if "node-role.kubernetes.io/control-plane" in labels:
                    continue
                workers.append(n.metadata.name)
                conds = (n.status.conditions or []) if n.status else []
                if any(c.type == "Ready" and c.status == "True" for c in conds):
                    ready_count += 1

            pods = adapter.core_api.list_namespaced_pod(ns).items
            running_pods = sum(
                1
                for p in pods
                if p.metadata.deletion_timestamp is None
                and p.status
                and p.status.phase == "Running"
            )

            metrics_ok = False
            try:
                adapter.custom_api.list_cluster_custom_object(
                    group="metrics.k8s.io", version="v1beta1", plural="nodes"
                )
                metrics_ok = True
            except Exception:
                metrics_ok = False

            return ClusterHealthResponse(
                connected=True,
                read_only_mode=read_only,
                namespace=ns,
                metrics_server_available=metrics_ok,
                worker_node_count=len(workers),
                ready_node_count=ready_count,
                running_pod_count=running_pods,
                active_operation=cluster_guard.active_operation,
                checked_at=_utc_now(),
            )
        except Exception as exc:
            logger.info("Kubernetes cluster unavailable: %s", exc)
            return ClusterHealthResponse(
                connected=False,
                read_only_mode=read_only,
                namespace=ns,
                metrics_server_available=False,
                active_operation=cluster_guard.active_operation,
                error=str(exc),
                checked_at=_utc_now(),
            )

    def get_cluster_snapshot(self, namespace: Optional[str] = None) -> ClusterMetricsResponse:
        ns = validate_workload_namespace(namespace or get_default_namespace())
        cfg = read_platform_config()
        cluster_cfg = cfg.get("cluster", {})
        default_cpu = float(cluster_cfg.get("default_node_cpu", 4.0))
        default_mem = float(cluster_cfg.get("default_node_mem_mib", 4096.0))
        kind_nodes = cluster_cfg.get("kind_nodes", {})

        adapter = self.get_adapter(ns)
        raw_nodes = adapter.core_api.list_node().items
        raw_pods = adapter.core_api.list_namespaced_pod(ns).items

        # Query node metrics from metrics-server
        node_metrics: Dict[str, Tuple[float, float]] = {}
        metrics_server_ok = False
        try:
            resp = adapter.custom_api.list_cluster_custom_object(
                group="metrics.k8s.io", version="v1beta1", plural="nodes"
            )
            for item in resp.get("items", []):
                name = item["metadata"]["name"]
                usage = item.get("usage", {})
                node_metrics[name] = (
                    parse_k8s_cpu(usage.get("cpu", "0")),
                    parse_k8s_mem_mib(usage.get("memory", "0")),
                )
            metrics_server_ok = True
        except Exception as exc:
            logger.warning("Node metrics-server unavailable: %s", exc)

        # Query pod metrics from metrics-server
        pod_metrics: Dict[str, Tuple[float, float]] = {}
        try:
            presp = adapter.custom_api.list_namespaced_custom_object(
                group="metrics.k8s.io",
                version="v1beta1",
                namespace=ns,
                plural="pods",
            )
            for item in presp.get("items", []):
                pname = item["metadata"]["name"]
                cpu_sum = sum(
                    parse_k8s_cpu(c.get("usage", {}).get("cpu", "0"))
                    for c in item.get("containers", [])
                )
                mem_sum = sum(
                    parse_k8s_mem_mib(c.get("usage", {}).get("memory", "0"))
                    for c in item.get("containers", [])
                )
                pod_metrics[pname] = (round(cpu_sum, 4), round(mem_sum, 2))
            metrics_server_ok = True
        except Exception as exc:
            logger.warning("Pod metrics-server unavailable: %s", exc)

        # Build pods list and accumulate per-node requests
        pods: List[PodInfo] = []
        node_req_cpu: Dict[str, float] = {}
        node_req_mem: Dict[str, float] = {}
        node_pod_counts: Dict[str, int] = {}
        measured_count = 0
        stale_count = 0

        for pod in raw_pods:
            if pod.metadata.deletion_timestamp is not None:
                continue
            labels = pod.metadata.labels or {}
            wl = labels.get(WORKLOAD_LABEL_KEY) or pod.metadata.name
            profile = labels.get(PROFILE_LABEL_KEY, "mixed")
            node_name = pod.spec.node_name if pod.spec else None
            phase = (pod.status.phase if pod.status else "Unknown") or "Unknown"
            conds = (pod.status.conditions or []) if pod.status else []
            is_ready = any(c.type == "Ready" and c.status == "True" for c in conds)

            req_cpu = 0.0
            req_mem = 0.0
            for c in (pod.spec.containers or []) if pod.spec else []:
                reqs = (c.resources.requests or {}) if c.resources else {}
                if "cpu" in reqs:
                    req_cpu += parse_k8s_cpu(reqs["cpu"])
                if "memory" in reqs:
                    req_mem += parse_k8s_mem_mib(reqs["memory"])

            if pod.metadata.name in pod_metrics:
                live_cpu, live_mem = pod_metrics[pod.metadata.name]
                src = "metrics-server"
                measured_count += 1
            elif req_cpu > 0 or req_mem > 0:
                live_cpu = round(req_cpu, 4)
                live_mem = round(req_mem, 2)
                src = "requests-fallback"
                stale_count += 1
            else:
                live_cpu = None
                live_mem = None
                src = "unavailable"
                stale_count += 1

            if node_name:
                node_req_cpu[node_name] = node_req_cpu.get(node_name, 0.0) + req_cpu
                node_req_mem[node_name] = node_req_mem.get(node_name, 0.0) + req_mem
                node_pod_counts[node_name] = node_pod_counts.get(node_name, 0) + 1

            pods.append(
                PodInfo(
                    name=pod.metadata.name,
                    workload=wl,
                    namespace=ns,
                    node_name=node_name,
                    phase=phase,
                    ready=is_ready,
                    profile=profile,
                    requested_cpu=round(req_cpu, 4),
                    requested_mem_mib=round(req_mem, 2),
                    live_cpu=live_cpu,
                    live_mem_mib=live_mem,
                    metrics_source=src,
                )
            )

        nodes: List[NodeInfo] = []
        total_cpu_cap = 0.0
        total_mem_cap = 0.0
        total_cpu_used = 0.0
        total_mem_used = 0.0

        for n in sorted(raw_nodes, key=lambda item: item.metadata.name):
            name = n.metadata.name
            labels = n.metadata.labels or {}
            role = "control-plane" if "node-role.kubernetes.io/control-plane" in labels else "worker"
            conds = (n.status.conditions or []) if n.status else []
            ready = any(c.type == "Ready" and c.status == "True" for c in conds)

            alloc = (n.status.allocatable or {}) if n.status else {}
            alloc_cpu = parse_k8s_cpu(alloc.get("cpu", "0")) or default_cpu
            alloc_mem = parse_k8s_mem_mib(alloc.get("memory", "0")) or default_mem

            kind_spec = kind_nodes.get(name, {})
            logical_cpu = float(kind_spec.get("cpu", default_cpu))
            logical_mem = float(kind_spec.get("mem_mib", default_mem))

            req_c = round(node_req_cpu.get(name, 0.0), 4)
            req_m = round(node_req_mem.get(name, 0.0), 2)

            if name in node_metrics:
                u_cpu, u_mem = node_metrics[name]
                m_avail = True
            else:
                u_cpu = None
                u_mem = None
                m_avail = False

            eff_cpu = u_cpu if u_cpu is not None else req_c
            eff_mem = u_mem if u_mem is not None else req_m

            cpu_pct = round(100.0 * eff_cpu / max(logical_cpu, 1e-9), 2) if role == "worker" else None
            mem_pct = round(100.0 * eff_mem / max(logical_mem, 1e-9), 2) if role == "worker" else None

            if role == "worker":
                total_cpu_cap += logical_cpu
                total_mem_cap += logical_mem
                total_cpu_used += eff_cpu
                total_mem_used += eff_mem

            nodes.append(
                NodeInfo(
                    name=name,
                    role=role,
                    ready=ready,
                    allocatable_cpu=round(alloc_cpu, 3),
                    allocatable_mem_mib=round(alloc_mem, 1),
                    logical_cpu=logical_cpu,
                    logical_mem_mib=logical_mem,
                    used_cpu=round(u_cpu, 4) if u_cpu is not None else None,
                    used_mem_mib=round(u_mem, 2) if u_mem is not None else None,
                    requested_cpu=req_c,
                    requested_mem_mib=req_m,
                    cpu_utilization_pct=cpu_pct,
                    mem_utilization_pct=mem_pct,
                    pod_count=node_pod_counts.get(name, 0),
                    metrics_available=m_avail,
                )
            )

        return ClusterMetricsResponse(
            timestamp=_utc_now(),
            namespace=ns,
            metrics_server_available=metrics_server_ok,
            stale_or_fallback_count=stale_count,
            measured_pod_count=measured_count,
            total_pod_count=len(pods),
            total_cpu_capacity=round(total_cpu_cap, 3),
            total_mem_capacity_mib=round(total_mem_cap, 1),
            total_cpu_used=round(total_cpu_used, 4),
            total_mem_used_mib=round(total_mem_used, 2),
            cpu_utilization_pct=round(100.0 * total_cpu_used / max(total_cpu_cap, 1e-9), 2),
            mem_utilization_pct=round(100.0 * total_mem_used / max(total_mem_cap, 1e-9), 2),
            nodes=nodes,
            pods=pods,
        )
