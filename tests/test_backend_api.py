"""Integration tests for the FastAPI backend (REST API, experiment manager, and mocked K8s)."""

from __future__ import annotations

import shutil
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from backend.core.config import UI_EXPERIMENTS_DIR
from backend.main import app
from backend.services import registry
from src.k8s_adapter import (
    APP_LABEL_KEY,
    APP_LABEL_VAL,
    PROFILE_LABEL_KEY,
    WORKLOAD_LABEL_KEY,
    K8sAdapter,
)


def _make_mock_k8s_adapter(metrics_server_up: bool = True):
    core_api = MagicMock()
    apps_api = MagicMock()
    custom_api = MagicMock()

    state = {
        "placement": {"c0": "kind-worker", "c1": "kind-worker", "c2": "kind-worker2"},
    }

    def list_node():
        def _node(name, is_cp=False, ready=True):
            labels = {"node-role.kubernetes.io/control-plane": ""} if is_cp else {}
            return SimpleNamespace(
                metadata=SimpleNamespace(name=name, labels=labels),
                status=SimpleNamespace(
                    allocatable={"cpu": "4", "memory": "4096Mi"},
                    conditions=[SimpleNamespace(type="Ready", status="True" if ready else "False")],
                ),
            )

        return SimpleNamespace(
            items=[
                _node("kind-control-plane", is_cp=True),
                _node("kind-worker"),
                _node("kind-worker2"),
                _node("kind-worker3"),
            ]
        )

    def list_pods(namespace, label_selector=None):
        items = []
        for wl, node in state["placement"].items():
            items.append(
                SimpleNamespace(
                    metadata=SimpleNamespace(
                        name=f"{wl}-pod",
                        deletion_timestamp=None,
                        labels={
                            APP_LABEL_KEY: APP_LABEL_VAL,
                            WORKLOAD_LABEL_KEY: wl,
                            PROFILE_LABEL_KEY: "cpu-heavy" if wl != "c2" else "mem-heavy",
                        },
                    ),
                    spec=SimpleNamespace(
                        node_name=node,
                        containers=[
                            SimpleNamespace(
                                resources=SimpleNamespace(
                                    requests={"cpu": "400m", "memory": "256Mi"}
                                )
                            )
                        ],
                    ),
                    status=SimpleNamespace(
                        phase="Running",
                        conditions=[SimpleNamespace(type="Ready", status="True")],
                    ),
                )
            )
        return SimpleNamespace(items=items)

    def list_cluster_custom_object(group, version, plural):
        if not metrics_server_up:
            raise RuntimeError("metrics-server unavailable")
        return {
            "items": [
                {"metadata": {"name": "kind-worker"}, "usage": {"cpu": "900m", "memory": "512Mi"}},
                {"metadata": {"name": "kind-worker2"}, "usage": {"cpu": "350m", "memory": "256Mi"}},
                {"metadata": {"name": "kind-worker3"}, "usage": {"cpu": "50m", "memory": "128Mi"}},
            ]
        }

    def list_namespaced_custom_object(group, version, namespace, plural):
        if not metrics_server_up:
            raise RuntimeError("metrics-server unavailable")
        return {
            "items": [
                {
                    "metadata": {"name": "c0-pod"},
                    "containers": [{"usage": {"cpu": "500m", "memory": "300Mi"}}],
                },
                {
                    "metadata": {"name": "c1-pod"},
                    "containers": [{"usage": {"cpu": "450m", "memory": "280Mi"}}],
                },
                {
                    "metadata": {"name": "c2-pod"},
                    "containers": [{"usage": {"cpu": "250m", "memory": "600Mi"}}],
                },
            ]
        }

    def patch_deployment(name, namespace, body):
        target = body["spec"]["template"]["spec"]["nodeSelector"]["kubernetes.io/hostname"]
        state["placement"][name] = target
        return SimpleNamespace(metadata=SimpleNamespace(name=name))

    core_api.list_node.side_effect = list_node
    core_api.list_namespaced_pod.side_effect = list_pods
    custom_api.list_cluster_custom_object.side_effect = list_cluster_custom_object
    custom_api.list_namespaced_custom_object.side_effect = list_namespaced_custom_object
    apps_api.patch_namespaced_deployment.side_effect = patch_deployment

    adapter = K8sAdapter(
        namespace="placement-workloads",
        core_api=core_api,
        apps_api=apps_api,
        custom_api=custom_api,
    )
    return adapter, state, apps_api


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def test_api_health(client: TestClient):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert "timestamp" in data


def test_analytics_endpoints_read_existing_results(client: TestClient):
    summary = client.get("/api/analytics/summary")
    assert summary.status_code == 200
    assert summary.json()["sim_available"] is True
    assert summary.json()["k8s_available"] is True

    sim_comp = client.get("/api/analytics/comparison?source=simulation")
    assert sim_comp.status_code == 200
    assert len(sim_comp.json()["summary"]) > 0

    k8s_comp = client.get("/api/analytics/comparison?source=kubernetes")
    assert k8s_comp.status_code == 200
    assert len(k8s_comp.json()["summary"]) > 0

    scal = client.get("/api/analytics/scalability")
    assert scal.status_code == 200
    assert len(scal.json()["ilp_scalability"]) > 0

    interf = client.get("/api/analytics/interference")
    assert interf.status_code == 200
    assert "pairs" in interf.json()["measured_matrix"]


def test_scheduler_optimize_simulation_and_history(client: TestClient):
    resp = client.post(
        "/api/scheduler/optimize",
        json={
            "mode": "simulation",
            "method": "ilp_full",
            "interference_source": "proxy",
            "num_containers": 8,
            "num_nodes": 3,
            "seed": 7,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["mode"] == "simulation"
    assert data["method"] == "ilp_full"
    assert len(data["proposed_placement"]) == 8
    assert data["nodes_used"] >= 1
    assert "objective_breakdown" in data

    hist = client.get("/api/scheduler/history")
    assert hist.status_code == 200
    assert len(hist.json()) >= 1


def test_kubernetes_discovery_metrics_and_missing_metrics_server(client: TestClient, monkeypatch):
    adapter, _, _ = _make_mock_k8s_adapter(metrics_server_up=True)
    monkeypatch.setattr(registry.cluster_service, "_adapter_factory", lambda ns: adapter)

    health = client.get("/api/cluster/health")
    assert health.status_code == 200
    assert health.json()["connected"] is True
    assert health.json()["metrics_server_available"] is True
    assert health.json()["worker_node_count"] == 3

    nodes = client.get("/api/cluster/nodes")
    assert nodes.status_code == 200
    assert len(nodes.json()) == 4

    metrics = client.get("/api/cluster/metrics")
    assert metrics.status_code == 200
    mdata = metrics.json()
    assert mdata["metrics_server_available"] is True
    assert mdata["measured_pod_count"] == 3

    # Missing metrics-server falls back gracefully to pod requests
    fallback_adapter, _, _ = _make_mock_k8s_adapter(metrics_server_up=False)
    monkeypatch.setattr(registry.cluster_service, "_adapter_factory", lambda ns: fallback_adapter)
    fb_metrics = client.get("/api/cluster/metrics")
    assert fb_metrics.status_code == 200
    fb_data = fb_metrics.json()
    assert fb_data["metrics_server_available"] is False
    assert fb_data["stale_or_fallback_count"] == 3
    assert all(p["metrics_source"] == "requests-fallback" for p in fb_data["pods"])


def test_kubernetes_preview_approval_and_apply(client: TestClient, monkeypatch):
    adapter, state, apps_api = _make_mock_k8s_adapter(metrics_server_up=True)
    monkeypatch.setattr(registry.cluster_service, "_adapter_factory", lambda ns: adapter)

    preview = client.post(
        "/api/scheduler/preview",
        json={
            "mode": "kubernetes",
            "method": "ilp_full",
            "interference_source": "proxy",
            "namespace": "placement-workloads",
        },
    )
    assert preview.status_code == 200
    pdata = preview.json()
    assert pdata["mode"] == "kubernetes"
    proposed = pdata["proposed_placement"]
    assert set(proposed.keys()) == {"c0", "c1", "c2"}

    # Applying without approval must be rejected
    unapproved = client.post(
        "/api/scheduler/apply",
        json={"proposed_placement": proposed, "approved": False, "namespace": "placement-workloads"},
    )
    assert unapproved.status_code == 400
    assert apps_api.patch_namespaced_deployment.call_count == 0

    # System namespace must be forbidden
    sys_ns = client.post(
        "/api/scheduler/apply",
        json={"proposed_placement": proposed, "approved": True, "namespace": "kube-system"},
    )
    assert sys_ns.status_code == 403

    # Approved apply executes nodeSelector patch
    target_placement = {"c0": "kind-worker3", "c1": "kind-worker", "c2": "kind-worker2"}
    applied = client.post(
        "/api/scheduler/apply",
        json={
            "proposed_placement": target_placement,
            "approved": True,
            "namespace": "placement-workloads",
            "wait_for_rollout": True,
        },
    )
    assert applied.status_code == 200
    adata = applied.json()
    assert adata["applied"] is True
    assert "c0" in adata["migrated_workloads"]
    assert state["placement"]["c0"] == "kind-worker3"


def test_simulation_experiment_lifecycle_and_results(client: TestClient):
    created_ids = []
    try:
        # Invalid config rejected
        bad = client.post(
            "/api/experiments/simulation",
            json={"scales": [], "num_seeds": 0, "num_steps": 5},
        )
        assert bad.status_code == 422

        # Launch a fast mini simulation
        launch = client.post(
            "/api/experiments/simulation",
            json={
                "name": "pytest-mini-sim",
                "scales": [6],
                "num_seeds": 1,
                "num_steps": 4,
                "methods": ["first_fit", "ilp_full"],
                "time_limit_seconds": 2,
                "run_scalability_probe": False,
            },
        )
        assert launch.status_code == 202
        exp_id = launch.json()["experiment_id"]
        created_ids.append(exp_id)

        # Poll until completed
        status_val = None
        for _ in range(60):
            st = client.get(f"/api/experiments/{exp_id}")
            assert st.status_code == 200
            status_val = st.json()["status"]
            if status_val in ("completed", "failed", "cancelled"):
                break
            time.sleep(0.25)

        assert status_val == "completed"

        logs = client.get(f"/api/experiments/{exp_id}/logs")
        assert logs.status_code == 200
        assert "Completed" in logs.json()["stdout"]

        res = client.get(f"/api/experiments/{exp_id}/results")
        assert res.status_code == 200
        rdata = res.json()
        assert len(rdata["summary"]) == 2
        assert len(rdata["traces"]) == 2
    finally:
        for eid in created_ids:
            shutil.rmtree(UI_EXPERIMENTS_DIR / eid, ignore_errors=True)


def test_simulation_experiment_cancellation(client: TestClient):
    created_ids = []
    try:
        launch = client.post(
            "/api/experiments/simulation",
            json={
                "name": "pytest-cancel-sim",
                "scales": [10, 25],
                "num_seeds": 5,
                "num_steps": 50,
                "methods": ["ilp_full"],
                "time_limit_seconds": 5,
                "run_scalability_probe": False,
            },
        )
        assert launch.status_code == 202
        exp_id = launch.json()["experiment_id"]
        created_ids.append(exp_id)

        time.sleep(0.2)
        cancel = client.post(f"/api/experiments/{exp_id}/cancel")
        assert cancel.status_code == 200
        assert cancel.json()["status"] in ("cancelled", "completed")
    finally:
        for eid in created_ids:
            shutil.rmtree(UI_EXPERIMENTS_DIR / eid, ignore_errors=True)


def test_experiment_not_found_and_config_get(client: TestClient):
    missing = client.get("/api/experiments/does_not_exist")
    assert missing.status_code == 404

    cfg = client.get("/api/config")
    assert cfg.status_code == 200
    assert cfg.json()["headroom_ratio"] == pytest.approx(0.80)
