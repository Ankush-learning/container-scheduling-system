# Full-Stack Platform Setup & Operations Guide

## Architecture Overview

- **Backend (`backend/`)**: FastAPI + Pydantic + WebSockets wrapping the existing PuLP ILP engine (`src/model.py`), baselines (`src/baselines.py`), interference estimator (`src/interference.py`), simulator (`src/simulator.py`), and Kubernetes adapter (`src/k8s_adapter.py`).
- **Frontend (`frontend/`)**: React + TypeScript + Vite + Tailwind CSS + Recharts + React Flow (`@xyflow/react`).
- **Results Storage**: Existing research CSVs/JSONs in `results/sim`, `results/k8s`, and `results/interference` are preserved read-only. UI-launched experiments write isolated artifacts to `results/ui_experiments/<experiment_id>/`.

## Running Locally (Development)

### 1. Backend (Port 8000)

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000
```

API documentation is available at `http://localhost:8000/docs`.

### 2. Frontend (Port 5173)

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`.

## Running via Docker Compose

```powershell
docker compose up --build
```

- Frontend: `http://localhost:5173`
- Backend API: `http://localhost:8000`
- Swagger Docs: `http://localhost:8000/docs`

## Operating Modes

### Mode A: Simulation Environment (No Kubernetes Required)
1. Select **Simulation** in the top navigation bar.
2. Use **Scheduler** to run single-step placement previews across `first_fit`, `best_fit`, `ilp_no_interference`, `ilp_no_migration`, or `ilp_full`.
3. Use **Experiment Lab** to launch multi-seed, multi-scale background simulations (`experiments/run_sim.py`), stream live logs via WebSocket, cancel running jobs, and inspect generated CSVs/traces.
4. Use **Analytics** to explore the 20-seed research results or any UI-launched experiment.

### Mode B: Live Kubernetes Environment
1. Provision a local `kind` cluster with `metrics-server` using `k8s/setup_cluster.ps1` (or `k8s/setup_cluster.sh`), or ensure your `kubeconfig` points to a target cluster.
2. Select **Live Kubernetes** in the top navigation bar.
3. **Overview** and **Cluster Visualizer** display discovered worker nodes, running pods in `placement-workloads`, and live CPU/memory metrics from `metrics.k8s.io/v1beta1` (with explicit fallback indicators if `metrics-server` is unavailable).
4. **Scheduler** previews proposed placements and requires explicit approval before patching Deployment `nodeSelector` (`kubernetes.io/hostname`). Note: `nodeSelector` patches trigger pod recreation, not live checkpoint/restore migration.
5. Set `PLATFORM_READ_ONLY=true` to disable all cluster-mutating endpoints.

## Running Automated Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
