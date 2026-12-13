# Dynamic, Interference-Aware & Migration-Aware Container Placement (ILP on Kubernetes)

A student research prototype that dynamically places containers onto Kubernetes worker nodes using **Integer Linear Programming (ILP)** with **PuLP (`2.9.0`)**, balancing three competing objectives:

1. **Node consolidation** — pack workloads onto fewer active worker nodes (`w1`).
2. **Pairwise interference reduction** — avoid co-locating containers that degrade each other's performance (`w2`).
3. **Migration awareness** — migrate containers only when the benefit outweighs a **memory-proportional migration cost** (`w3`), guarded by a demand-change trigger and per-container **hysteresis** to prevent thrashing.

---

## System Architecture & Workflow

```mermaid
flowchart LR
    M["1. Monitor<br/>(Simulator or kubectl top)"] --> D{"2. Demand change<br/>&gt; threshold?"}
    D -- "No" --> S["Skip re-optimization<br/>(0 migrations)"]
    D -- "Yes" --> I["3. Estimate Pairwise<br/>Interference<br/>(Proxy or Measured JSON)"]
    I --> O["4. Solve Placement<br/>(ILP via PuLP/CBC<br/>or Greedy Fallback)"]
    O --> H["5. Apply Hysteresis<br/>&amp; Migration Check"]
    H --> A["6. Apply Placement<br/>(Patch Deployment nodeSelector)"]
    A --> L["7. Log Metrics CSV"]
```

### ILP Formulation (`src/model.py`)

Given containers $C$, worker nodes $N$, logical node capacities $(\text{CPU}_m, \text{MEM}_m)$, headroom factor $\alpha = 0.80$, pairwise interference matrix $P_{a,b} \ge 0$, and current placement $\text{prev}(c)$:

- **Binary decision variables**:
  - $x_{c,m} \in \{0,1\}$: container $c$ runs on node $m$.
  - $y_m \in \{0,1\}$: node $m$ is active (hosts at least one container).
  - $s_{(a,b),m} \in \{0,1\}$: auxiliary variable equal to $1$ if both $a$ and $b$ are placed on node $m$ (for pairs with $P_{a,b} > 0$).
  - $z_c \in \{0,1\}$: equal to $1$ if container $c$ migrates away from $\text{prev}(c)$.

- **Objective**:
$$\min \; w_1 \sum_{m \in N} y_m + w_2 \sum_{(a,b)} \sum_{m \in N} P_{a,b}\, s_{(a,b),m} + w_3 \sum_{c \in C} \frac{\text{mem}_c}{1024}\, z_c$$

- **Constraints**:
  1. **Single placement**: $\sum_{m \in N} x_{c,m} = 1 \quad \forall c \in C$.
  2. **Logical capacity with 80% headroom**:
     $$\sum_{c \in C} \text{cpu}_c\, x_{c,m} \le \alpha \cdot \text{CPU}_m \cdot y_m, \qquad \sum_{c \in C} \text{mem}_c\, x_{c,m} \le \alpha \cdot \text{MEM}_m \cdot y_m \quad \forall m \in N.$$
  3. **Pairwise interference linearization**: $s_{(a,b),m} \ge x_{a,m} + x_{b,m} - 1 \quad \forall (a,b), m$.
  4. **Migration indicator**: $z_c \ge 1 - x_{c,\text{prev}(c)} \quad \forall c \in C$.
  5. **Hysteresis lock**: $x_{c,\text{prev}(c)} = 1$ for containers migrated fewer than `hysteresis_steps` ago (automatically relaxed if keeping locked containers pinned would violate node headroom).

---

## Repository Structure

```text
container-scheduling-system/
├── config.yaml                  # node capacities, cluster scaling, ILP weights, thresholds, interference config
├── requirements.txt             # pinned Python dependencies (pulp==2.9.0, PyYAML, numpy, matplotlib, pytest)
├── data/
│   ├── sample_interference.json # synthetic test fixture for matrix mode
│   └── measured_interference.json # (Phase 3) real pairwise slowdown matrix from Docker stress-ng tests
├── src/
│   ├── config.py                # YAML loader + per-scale / auto-scale cluster builder
│   ├── interference.py          # switchable pairwise interference (proxy vs JSON matrix)
│   ├── model.py                 # PuLP 2.9.0 ILP formulation + CBC time limit + solve-time logging
│   ├── baselines.py             # First Fit, Best Fit, ILP-no-interference, ILP-no-migration, Greedy Fallback
│   ├── workload.py              # seeded synthetic workload generator (4 profiles, drifting CPU/mem)
│   ├── metrics.py               # unified per-step CSV schema for simulation and Kubernetes runs
│   ├── simulator.py             # 100-step pure-Python time loop with threshold trigger & hysteresis
│   ├── k8s_adapter.py           # (Phase 4) Kubernetes API & metrics-server adapter
│   └── controller.py            # (Phase 4) live cluster control loop
├── experiments/
│   ├── run_sim.py               # Phase 2: multi-seed, multi-scale simulation + raw ILP scalability probe
│   ├── plot_results.py          # matplotlib plots for simulation and real-cluster CSVs
│   ├── measure_interference.py  # (Phase 3) Docker stress-ng pairwise slowdown benchmark
│   └── run_k8s.py               # (Phase 4) real kind-cluster comparison
├── tests/                       # unit & integration tests (pytest)
└── results/                     # real generated CSVs, metadata JSON, and plots
```

---

## Setup & Reproduction

### Prerequisites (Windows + WSL2 + Docker Desktop)
- Python **3.10+** (verified on Python `3.12.10`)
- WSL2 + Docker Desktop (required for Phases 3–4)
- `kind` and `kubectl` (required for Phase 4)

### Local Python Environment
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -v
```

### Reproducing Phase 2 Simulated Experiments
```powershell
# Run 20 seeds (0..19) across scales 10, 25, 50 containers (100 steps each) + raw ILP scalability probe
.\.venv\Scripts\python.exe -m experiments.run_sim --scales 10 25 50 --seeds 20 --steps 100 --time-limit 2 --max-ilp-containers 25 --out-dir results/sim

# Regenerate all matplotlib plots from CSVs
.\.venv\Scripts\python.exe -m experiments.plot_results --sim-dir results/sim --out-dir results/plots
```

---

## Phase 2 Results: Simulated Multi-Seed Experiments

All numbers below come from a real run (`results/sim/run_metadata.json`):
- **Seeds**: `0..19` (20 seeds per scale)
- **Steps**: `100` per run, `change_threshold = 0.15`, `hysteresis_steps = 5`, `headroom_ratio = 0.80`
- **Cluster scaling**: `10 pods -> 3 nodes`, `25 pods -> 8 nodes`, `50 pods -> 15 nodes` (each node `4.0` CPU, `4096` MiB)
- **Weights**: `w1 = 10`, `w2 = 2`, `w3 = 5`, `interference = proxy`, per-solve ILP `time_limit = 2s`, greedy fallback enabled at `N > 25` or when CBC finds no feasible incumbent within the time limit.

| Scale (Nodes) | Method | Active Nodes | Mean Interference | Total Migrations | Migration Cost (GiB) | Overloaded | Mean Solve Time (s) | TimeLimit % | Fallback % |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **10** (3) | First Fit | 2.04 ± 0.08 | 2.07 ± 0.45 | 49.7 ± 18.9 | 21.86 ± 10.84 | 0.0 | 0.000 ± 0.000 | 0% | 0% |
| **10** (3) | Best Fit | 2.04 ± 0.08 | 2.07 ± 0.45 | 49.5 ± 18.4 | 21.83 ± 10.72 | 0.0 | 0.000 ± 0.000 | 0% | 0% |
| **10** (3) | ILP (no interf.) | 2.00 ± 0.02 | 2.04 ± 0.38 | 3.1 ± 2.9 | 0.94 ± 1.20 | 0.0 | 0.051 ± 0.004 | 0% | 0% |
| **10** (3) | ILP (no mig.) | 2.00 ± 0.00 | 1.47 ± 0.33 | 475.3 ± 26.3 | 219.32 ± 14.33 | 0.0 | 0.901 ± 0.136 | 1% | 0% |
| **10** (3) | **ILP (full)** | **2.01 ± 0.02** | **1.93 ± 0.38** | **3.6 ± 3.2** | **1.07 ± 1.02** | **0.0** | **0.094 ± 0.016** | **0%** | **0%** |
| **25** (8) | First Fit | 4.90 ± 0.10 | 5.61 ± 0.61 | 361.8 ± 51.6 | 154.58 ± 30.02 | 0.0 | 0.000 ± 0.000 | 0% | 0% |
| **25** (8) | Best Fit | 4.90 ± 0.10 | 5.61 ± 0.61 | 358.7 ± 49.0 | 154.14 ± 29.37 | 0.0 | 0.000 ± 0.000 | 0% | 0% |
| **25** (8) | ILP (no interf.) | 4.66 ± 0.21 | 5.26 ± 0.50 | 82.6 ± 29.5 | 25.81 ± 9.61 | 0.0 | 0.301 ± 0.246 | 1% | 0% |
| **25** (8) | ILP (no mig.) | 6.58 ± 0.17 | 2.81 ± 0.62 | 1977.3 ± 71.9 | 881.46 ± 36.57 | 0.0 | 2.576 ± 0.476 | 100% | 19% |
| **25** (8) | **ILP (full)** | **4.98 ± 0.14** | **4.40 ± 0.53** | **53.5 ± 19.9** | **17.13 ± 6.33** | **0.0** | **1.090 ± 0.407** | **21%** | **0%** |
| **50** (15) | First Fit | 8.99 ± 0.10 | 11.46 ± 0.83 | 1046.5 ± 66.9 | 432.30 ± 36.85 | 0.0 | 0.000 ± 0.000 | 0% | 0% |
| **50** (15) | Best Fit | 8.99 ± 0.10 | 11.46 ± 0.84 | 1036.2 ± 64.5 | 429.40 ± 33.65 | 0.0 | 0.000 ± 0.000 | 0% | 0% |
| **50** (15) | ILP (no interf.) | 9.87 ± 0.19 | 10.34 ± 0.80 | 46.4 ± 6.3 | 13.00 ± 1.73 | 0.0 | 0.000 ± 0.000 | 0% | 100% |
| **50** (15) | ILP (no mig.) | 8.84 ± 0.11 | 12.07 ± 0.67 | 2711.2 ± 61.3 | 1252.12 ± 34.21 | 0.0 | 0.001 ± 0.000 | 0% | 100% |
| **50** (15) | **ILP (full, fallback)** | **10.04 ± 0.41** | **9.56 ± 0.72** | **51.9 ± 10.7** | **13.89 ± 2.92** | **0.0** | **0.001 ± 0.000** | **0%** | **100%** |

![Phase 2 Summary Dashboard](results/plots/summary_dashboard.png)

### Where Exact ILP Stops Being Practical (Raw CBC Scalability, No Fallback, 10s Cap)

Data from `results/sim/ilp_scalability.csv` (5 seeds `0..4`):

| Containers | Nodes | Nonzero Pairs | Cold-start `init` (s) | `init` TimeLimit % | Warm `reopt` (s) | `reopt` TimeLimit % |
|---:|---:|---:|---:|---:|---:|---:|
| 10 | 3 | 21 | 0.927 ± 0.299 | 0% | 0.064 ± 0.020 | 0% |
| 15 | 5 | 48 | 10.086 ± 0.008 | 100% | 0.130 ± 0.026 | 0% |
| 20 | 6 | 79 | 10.085 ± 0.011 | 100% | 0.732 ± 0.647 | 0% |
| 25 | 8 | 121 | 10.143 ± 0.009 | 100% | 3.482 ± 4.138 | 20% |
| 35 | 10 | 260 | 10.235 ± 0.089 | 100% | 9.010 ± 2.818 | 80% |
| 50 | 15 | 497 | 10.568 ± 0.231 | 100% | 10.507 ± 0.144 | 100% |

![Solve Time & Raw ILP Scalability](results/plots/solve_time_vs_scale.png)

- **Key observation**: Because pairwise linearization introduces $O(N^2 \cdot M)$ binary variables (`same[i][m]`), exact cold-start ILP hits the 10s limit by 15 containers (due to homogeneous node symmetry), while warm migration-aware re-optimization remains practical up to **20–25 containers** and hits 80–100% time limits at 35–50 containers. Enabling the incremental greedy fallback above 25 containers keeps solve time at `~1 ms` while still reducing interference by `16.6%` and migration cost by `31×` versus First Fit / Best Fit.

![Interference vs Scale](results/plots/interference_vs_scale.png)
![Migrations vs Scale](results/plots/migrations_vs_scale.png)
![Nodes Used vs Scale](results/plots/nodes_used_vs_scale.png)
![Representative 100-Step Trajectory](results/plots/step_traces_sim.png)

---

## Phase 3 Results: Real Interference Measurements (Docker + `stress-ng`)

Measured on this laptop using `experiments/measure_interference.py` (`--repeats 3 --duration 6 --cpuset 0-1`, image `placement-workload:v1` based on `alpine:3.20` + `stress-ng 0.17.08`). Containers were pinned to the same 2-core slice (`--cpuset-cpus=0-1`) so co-located pairs genuinely contend for shared CPU/cache/memory resources.

- **Reproduce**:
  ```powershell
  .\.venv\Scripts\python.exe -m experiments.measure_interference --repeats 3 --duration 6 --cpuset 0-1
  ```
- **Outputs**: `data/measured_interference.json` (directly loadable by setting `interference.source: "matrix"` in `config.yaml`), `results/interference/raw_measurements.csv`, and `results/interference/pair_summary.csv`.

### Solo Baselines (3 repeats each)

| Profile | Stressor | Mean Throughput (bogo ops/s) | Std Dev | CV |
|---|---|---:|---:|---:|
| `cpu-heavy` | `cpu` (2× matrixprod) | 1693.92 | 129.44 | 7.6% |
| `mem-heavy` | `vm` (2× 256M write64) | 1697.27 | 78.13 | 4.6% |
| `mixed` | `cpu` (1×) / `vm` (1× 128M) | 888.41 / 864.28 | 7.70 / 11.99 | 0.9% / 1.4% |
| `light` | `cpu` (1× 25% load) | 188.74 | 4.22 | 2.2% |

### Pairwise Co-location Slowdown Matrix (3 repeats per pair)

| Pair (`A \| B`) | Slowdown A (mean ± std) | Slowdown B (mean ± std) | Combined Penalty (`A + B`) |
|---|---:|---:|---:|
| `mem-heavy \| mem-heavy` | 0.530 ± 0.069 | 0.565 ± 0.055 | **1.095 ± 0.124** |
| `mem-heavy \| mixed` | 0.525 ± 0.074 | 0.535 ± 0.041 | **1.060 ± 0.111** |
| `mixed \| mixed` | 0.515 ± 0.028 | 0.518 ± 0.034 | **1.033 ± 0.051** |
| `cpu-heavy \| cpu-heavy` | 0.513 ± 0.015 | 0.516 ± 0.031 | **1.029 ± 0.046** |
| `cpu-heavy \| mem-heavy` | 0.498 ± 0.022 | 0.525 ± 0.022 | **1.024 ± 0.038** |
| `cpu-heavy \| mixed` | 0.496 ± 0.024 | 0.527 ± 0.007 | **1.022 ± 0.020** |
| `mixed \| light` | 0.193 ± 0.039 | 0.000 ± 0.000 | **0.193 ± 0.039** |
| `mem-heavy \| light` | 0.154 ± 0.054 | 0.000 ± 0.000 | **0.154 ± 0.054** |
| `cpu-heavy \| light` | 0.117 ± 0.069 | 0.000 ± 0.000 | **0.117 ± 0.069** |
| `light \| light` | 0.042 ± 0.007 | 0.046 ± 0.000 | **0.089 ± 0.007** |

![Measured Interference Heatmap](results/plots/measured_interference_heatmap.png)

**Honest Noise & Validity Assessment**:
- `max_baseline_CV = 7.6%`, `median_pair_CV = 9.1%`: pinning to `--cpuset-cpus=0-1` kept variance low enough to separate heavy-heavy contention (`1.02–1.10`) cleanly from heavy-light (`0.12–0.19`) and light-light (`0.09`).
- Caveat: on a 2-core pinned slice, `stress-ng --vm 2` also saturates 2 CPU threads while writing memory, so `cpu-heavy | mem-heavy` (`1.024`) reflects shared CPU scheduling plus memory contention rather than pure isolated DRAM bandwidth; `mem-heavy | mem-heavy` (`1.095`) shows ~7% extra memory/cache penalty above pure CPU sharing (`1.029`). Laptop thermal/turbo frequency scaling accounts for the 7.6% baseline CV on `cpu-heavy`.

## Phase 4 Results: Real Kubernetes (`kind`) Prototype (Pending)
*Will be updated after running `experiments/run_k8s.py`.*

---

## Limitations
- **Shared laptop CPU**: All Docker containers and `kind` worker nodes share one physical laptop CPU/memory hierarchy, so measured interference can include host-level contention and background OS noise.
- **Logical capacities**: Worker node capacities (`4.0` CPU, `4096` MiB) are enforced logically by the ILP/controller rather than representing physically isolated machines.
- **Small scale**: Exact ILP with pairwise linearization scales only to ~20–25 containers with CBC; larger clusters rely on the greedy fallback.
- **Stateless migration only**: Kubernetes migration is implemented by patching a Deployment's `nodeSelector` (`kubernetes.io/hostname`), which recreates the pod on the target node without live memory checkpoint/restore.
- **Synthetic workloads**: Workload traces and `stress-ng` containers model resource profiles synthetically rather than replaying production microservice traffic.
