"""Research analytics endpoints backed by real CSV/JSON outputs."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Query

from backend.schemas.analytics import AnalyticsSummaryResponse
from backend.services import registry

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("/summary", response_model=AnalyticsSummaryResponse)
def get_analytics_summary() -> AnalyticsSummaryResponse:
    return AnalyticsSummaryResponse(**registry.results_service.get_analytics_summary())


@router.get("/comparison")
def get_comparison(
    source: str = Query(default="simulation", pattern="^(simulation|kubernetes)$"),
    experiment_id: Optional[str] = Query(default=None),
    scale: Optional[int] = Query(default=None, ge=1),
    method: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    return registry.results_service.get_comparison(
        source=source, experiment_id=experiment_id, scale=scale, method=method
    )


@router.get("/scalability")
def get_scalability(experiment_id: Optional[str] = Query(default=None)) -> Dict[str, Any]:
    return registry.results_service.get_scalability(experiment_id=experiment_id)


@router.get("/interference")
def get_interference() -> Dict[str, Any]:
    return registry.results_service.get_interference_data()


@router.get("/migrations")
def get_migrations(
    source: str = Query(default="simulation", pattern="^(simulation|kubernetes)$"),
    experiment_id: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    return registry.results_service.get_migrations_data(
        source=source, experiment_id=experiment_id
    )


@router.get("/research-benchmark")
def get_research_benchmark(scale: Optional[int] = Query(default=None, ge=1)) -> Dict[str, Any]:
    return registry.results_service.get_research_benchmark(scale=scale)
