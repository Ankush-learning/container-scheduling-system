"""Kubernetes cluster discovery, metrics, and health endpoints."""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query, status

from backend.schemas.cluster import (
    ClusterHealthResponse,
    ClusterMetricsResponse,
    NodeInfo,
    PodInfo,
)
from backend.services import registry

router = APIRouter(prefix="/api/cluster", tags=["cluster"])


@router.get("/health", response_model=ClusterHealthResponse)
def get_cluster_health(namespace: Optional[str] = Query(default=None)) -> ClusterHealthResponse:
    return registry.cluster_service.get_health(namespace=namespace)


@router.get("/nodes", response_model=List[NodeInfo])
def get_cluster_nodes(namespace: Optional[str] = Query(default=None)) -> List[NodeInfo]:
    try:
        snapshot = registry.cluster_service.get_cluster_snapshot(namespace=namespace)
        return snapshot.nodes
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Unable to reach Kubernetes cluster: {exc}",
        ) from exc


@router.get("/pods", response_model=List[PodInfo])
def get_cluster_pods(namespace: Optional[str] = Query(default=None)) -> List[PodInfo]:
    try:
        snapshot = registry.cluster_service.get_cluster_snapshot(namespace=namespace)
        return snapshot.pods
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Unable to reach Kubernetes cluster: {exc}",
        ) from exc


@router.get("/metrics", response_model=ClusterMetricsResponse)
def get_cluster_metrics(namespace: Optional[str] = Query(default=None)) -> ClusterMetricsResponse:
    try:
        return registry.cluster_service.get_cluster_snapshot(namespace=namespace)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Unable to reach Kubernetes cluster: {exc}",
        ) from exc
