"""Background experiment launch, status, logs, results, and cancellation endpoints."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, HTTPException, status

from backend.schemas.experiments import (
    ExperimentLogsResponse,
    ExperimentMetadata,
    ExperimentResultsResponse,
    K8sResearchBenchmarkRequest,
    KubernetesExperimentRequest,
    ResearchBenchmarkRequest,
    SimulationExperimentRequest,
)
from backend.services import registry

router = APIRouter(prefix="/api/experiments", tags=["experiments"])


@router.post("/simulation", response_model=ExperimentMetadata, status_code=status.HTTP_202_ACCEPTED)
def launch_simulation(req: SimulationExperimentRequest) -> ExperimentMetadata:
    return registry.experiment_manager.launch_simulation(req)


@router.post("/kubernetes", response_model=ExperimentMetadata, status_code=status.HTTP_202_ACCEPTED)
def launch_kubernetes_experiment(req: KubernetesExperimentRequest) -> ExperimentMetadata:
    return registry.experiment_manager.launch_kubernetes(req)


@router.post(
    "/research-benchmark",
    response_model=ExperimentMetadata,
    status_code=status.HTTP_202_ACCEPTED,
)
def launch_research_benchmark(req: ResearchBenchmarkRequest) -> ExperimentMetadata:
    return registry.experiment_manager.launch_research_benchmark(req)


@router.post(
    "/k8s-research-benchmark",
    response_model=ExperimentMetadata,
    status_code=status.HTTP_202_ACCEPTED,
)
def launch_k8s_research_benchmark(req: K8sResearchBenchmarkRequest) -> ExperimentMetadata:
    return registry.experiment_manager.launch_k8s_research_benchmark(req)


@router.get("", response_model=List[ExperimentMetadata])
def list_experiments() -> List[ExperimentMetadata]:
    return registry.experiment_manager.list_experiments()


@router.get("/{experiment_id}", response_model=ExperimentMetadata)
def get_experiment(experiment_id: str) -> ExperimentMetadata:
    return registry.experiment_manager.get_experiment(experiment_id)


@router.get("/{experiment_id}/logs", response_model=ExperimentLogsResponse)
def get_experiment_logs(experiment_id: str) -> ExperimentLogsResponse:
    return registry.experiment_manager.get_logs(experiment_id)


@router.get("/{experiment_id}/results", response_model=ExperimentResultsResponse)
def get_experiment_results(experiment_id: str) -> ExperimentResultsResponse:
    meta = registry.experiment_manager.get_experiment(experiment_id)
    results = registry.results_service.get_experiment_results(experiment_id)
    if results is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Results for '{experiment_id}' not found (status={meta.status}).",
        )
    return ExperimentResultsResponse(**results)


@router.post("/{experiment_id}/cancel", response_model=ExperimentMetadata)
def cancel_experiment(experiment_id: str) -> ExperimentMetadata:
    return registry.experiment_manager.cancel_experiment(experiment_id)
