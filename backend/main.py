"""FastAPI application entrypoint, REST routers, and WebSocket streams."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Dict

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from backend.api import analytics, cluster, configuration, experiments, scheduler
from backend.core.config import ensure_directories, is_read_only_mode
from backend.services import registry

app = FastAPI(
    title="Container Scheduling & Optimization Platform",
    description=(
        "Full-stack research platform for dynamic, interference-aware and "
        "migration-aware container placement across Simulation and Live Kubernetes."
    ),
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(cluster.router)
app.include_router(scheduler.router)
app.include_router(experiments.router)
app.include_router(analytics.router)
app.include_router(configuration.router)


@app.on_event("startup")
def on_startup() -> None:
    ensure_directories()


@app.get("/api/health")
def health_check() -> Dict[str, Any]:
    return {
        "status": "ok",
        "service": "container-scheduling-platform",
        "read_only_mode": is_read_only_mode(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.websocket("/ws/cluster")
async def cluster_ws(websocket: WebSocket) -> None:
    await websocket.accept()
    namespace = websocket.query_params.get("namespace")
    try:
        while True:
            health = registry.cluster_service.get_health(namespace=namespace)
            payload: Dict[str, Any] = {
                "type": "cluster_update",
                "health": health.model_dump(),
                "metrics": None,
            }
            if health.connected:
                try:
                    snap = registry.cluster_service.get_cluster_snapshot(namespace=namespace)
                    payload["metrics"] = snap.model_dump()
                except Exception as exc:
                    payload["error"] = str(exc)
            await websocket.send_json(payload)
            await asyncio.sleep(3.0)
    except WebSocketDisconnect:
        return


@app.websocket("/ws/experiments/{experiment_id}")
async def experiment_ws(websocket: WebSocket, experiment_id: str) -> None:
    await websocket.accept()
    last_stdout_len = 0
    last_stderr_len = 0
    try:
        while True:
            try:
                meta = registry.experiment_manager.get_experiment(experiment_id)
                logs = registry.experiment_manager.get_logs(experiment_id)
            except Exception as exc:
                await websocket.send_json({"type": "error", "detail": str(exc)})
                await websocket.close()
                return

            new_out = logs.stdout[last_stdout_len:]
            new_err = logs.stderr[last_stderr_len:]
            last_stdout_len = len(logs.stdout)
            last_stderr_len = len(logs.stderr)

            await websocket.send_json(
                {
                    "type": "experiment_update",
                    "experiment": meta.model_dump(),
                    "stdout_chunk": new_out,
                    "stderr_chunk": new_err,
                }
            )
            if meta.status in ("completed", "failed", "cancelled"):
                await websocket.close()
                return
            await asyncio.sleep(1.0)
    except WebSocketDisconnect:
        return
