"""Service registry for FastAPI dependency injection and testability."""

from __future__ import annotations

from backend.services.cluster_service import ClusterService
from backend.services.experiment_manager import ExperimentManager
from backend.services.results_service import ResultsService
from backend.services.scheduler_service import SchedulerService

cluster_service = ClusterService()
scheduler_service = SchedulerService(cluster_service=cluster_service)
experiment_manager = ExperimentManager()
results_service = ResultsService()
