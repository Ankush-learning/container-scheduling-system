"""Schemas for research analytics endpoints."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel


class AnalyticsSummaryResponse(BaseModel):
    sim_available: bool
    k8s_available: bool
    interference_available: bool
    sim_metadata: Dict[str, Any]
    k8s_metadata: Dict[str, Any]
    ui_experiment_count: int
    available_experiments: List[Dict[str, Any]]
