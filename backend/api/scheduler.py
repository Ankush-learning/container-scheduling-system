"""Scheduler optimization, preview, history, and approved migration endpoints."""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query, status

from backend.schemas.scheduler import (
    ApplyPlacementRequest,
    ApplyPlacementResponse,
    OptimizeRequest,
    OptimizeResponse,
    SchedulerHistoryItem,
)
from backend.services import registry

router = APIRouter(prefix="/api/scheduler", tags=["scheduler"])


@router.post("/optimize", response_model=OptimizeResponse)
def optimize_placement(req: OptimizeRequest) -> OptimizeResponse:
    return registry.scheduler_service.optimize(req)


@router.post("/preview", response_model=OptimizeResponse)
def preview_placement(req: OptimizeRequest) -> OptimizeResponse:
    return registry.scheduler_service.optimize(req)


@router.get("/placement", response_model=OptimizeResponse)
def get_current_placement(mode: Optional[str] = Query(default=None)) -> OptimizeResponse:
    latest = registry.scheduler_service.get_latest_placement(mode=mode)
    if latest is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No placement optimization has been executed yet.",
        )
    return latest


@router.get("/history", response_model=List[SchedulerHistoryItem])
def get_scheduler_history() -> List[SchedulerHistoryItem]:
    return registry.scheduler_service.get_history()


@router.post("/apply", response_model=ApplyPlacementResponse)
def apply_placement(req: ApplyPlacementRequest) -> ApplyPlacementResponse:
    return registry.scheduler_service.apply_kubernetes_placement(req)
