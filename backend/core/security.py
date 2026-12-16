"""Security guards, namespace protections, concurrency locks, and allowlists."""

from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Iterator, Optional

from fastapi import HTTPException, status

SYSTEM_NAMESPACES = frozenset(
    {
        "kube-system",
        "kube-public",
        "kube-node-lease",
        "local-path-storage",
    }
)

ALLOWED_EXPERIMENT_MODULES = {
    "simulation": "experiments.run_sim",
    "kubernetes": "experiments.run_k8s",
    "research_benchmark": "experiments.run_research_benchmark",
    "k8s_research_benchmark": "experiments.run_k8s_research_benchmark",
}


class ClusterOperationGuard:
    """Prevents concurrent scheduling/migration mutations on the Kubernetes cluster."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active_operation: Optional[str] = None

    @property
    def active_operation(self) -> Optional[str]:
        return self._active_operation

    @contextmanager
    def acquire(self, operation_name: str) -> Iterator[None]:
        acquired = self._lock.acquire(blocking=False)
        if not acquired:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cluster operation already in progress: {self._active_operation}",
            )
        self._active_operation = operation_name
        try:
            yield
        finally:
            self._active_operation = None
            self._lock.release()


cluster_guard = ClusterOperationGuard()


def validate_workload_namespace(namespace: str) -> str:
    """Reject system namespaces and empty namespace names."""
    ns = (namespace or "").strip()
    if not ns:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Namespace must not be empty.",
        )
    if ns in SYSTEM_NAMESPACES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Operations on system namespace '{ns}' are forbidden.",
        )
    return ns


def assert_write_allowed(read_only: bool) -> None:
    """Block cluster-mutating operations when read-only mode is active."""
    if read_only:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Platform is running in read-only mode; cluster mutations are disabled.",
        )
