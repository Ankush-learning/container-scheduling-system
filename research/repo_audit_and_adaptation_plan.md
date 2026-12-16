# Phase 2 & 3: Existing Repository Audit, Compatibility Report & Adaptation Plan

## 1. Existing Repository Audit

| File | Current Role | Integration & Preservation Strategy |
|---|---|---|
| `src/model.py` | PuLP 2.9.0 / CBC exact ILP solver (`solve_placement`) minimizing `10N + 2I + 5M` with 80% headroom, pairwise `same[i][m]` linearization, memory-proportional migration cost, and hysteresis lock relaxation. | **Preserved untouched.** Our proposed `ilp_full` continues to use `solve_placement` unchanged. |
| `src/baselines.py` | Implements `FirstFitPlacer`, `BestFitPlacer`, `ILPPlacer` (`ilp_no_interference`, `ilp_no_migration`, `ilp_full`), and `greedy_fallback_place` (triggered for `N > 25` or solver timeout). | **Preserved untouched.** Wrapped via an adapter into the common `Scheduler` interface for fair benchmarking. |
| `src/workload.py` | Seeded mean-reverting Gaussian drift + burst workload generator (`generate_workload`) across `cpu-heavy`, `mem-heavy`, `mixed`, `light`. | **Reused identically** across all 6 schedulers for matched paired seeds (`0..19` for evaluation; `100..104` for Li et al. ML training & Yan/Tetris tuning). |
| `src/interference.py` | `InterferenceEstimator` supporting `"proxy"` and `"matrix"` (`data/measured_interference.json`). | Used by our `ilp_full` and as the **ground-truth evaluation oracle** for measuring actual pairwise interference $I$ on every scheduler's placement (never leaked to non-interference or ML-predicted schedulers during solving). |
| `src/simulator.py` | 100-step closed-loop simulation (`run_simulation`) with 15% `change_threshold` and 5-step `hysteresis_steps`. | **Preserved untouched.** A dedicated benchmark runner (`experiments/run_research_benchmark.py`) will run all 6 schedulers on identical traces while allowing each scheduler's native triggering/replanning cadence (e.g., Tetris replans every step with MPC, Two-Stage runs Stage 2 ATCM, Yan checks chance constraints). |
| `src/metrics.py` | Unified `StepMetric` CSV schema. | **Preserved untouched.** Extended in the benchmark runner to record all 14+ unified evaluation metrics and algorithm-specific diagnostics. |
| `config.yaml` | Cluster capacities (`4.0 CPU`, `4096 MiB`), scales (`10->3`, `25->8`, `50->15`), `headroom_ratio: 0.80`, weights `w1=10, w2=2, w3=5`. | **Preserved untouched.** |
| `results/` | Existing 20-seed `sim/`, `k8s/`, `interference/`, `plots/`. | **Preserved untouched.** New benchmark outputs will be written to `results/research_benchmark/`. |

### Pre-Change Test Baseline
- Existing test suite (`pytest -v`): **54 passed** (46 original research tests + 8 backend API tests).

---

## 2. Common Scheduler Interface Design (`src/research_baselines/base.py`)

Every scheduler implements:
```python
@dataclass
class ScheduleDecision:
    placement: Optional[Dict[str, str]]
    runtime_sec: float
    status: str
    migrations: List[str]
    native_objective: Optional[float]
    diagnostics: Dict[str, Any]

class Scheduler:
    name: str
    def reset(self, seed: int) -> None: ...
    def schedule(
        self,
        containers: Mapping[str, Mapping[str, Any]],
        nodes: Mapping[str, Mapping[str, float]],
        previous_placement: Optional[Mapping[str, str]],
        workload_state: Mapping[str, Any],
    ) -> ScheduleDecision:
        raise NotImplementedError
```
`workload_state` carries strictly causal information up to step $t$:
- `step`: current step index $t$
- `history`: list of past demand snapshots `[0..t]` (never future steps)
- `pairwise_interference`: ground-truth pairwise dict (used **only** by `ilp_full` when configured; competitors use their own models)
- `config`: platform config dict

---

## 3. Fair Comparison & Anti-Leakage Rules
1. **No Future Ground Truth:** `Tetris` and `Yan` only observe `history[0..t]`.
2. **Train/Eval Separation for Li et al.:** The `RandomForestRegressor` in `li_interference.py` is trained exclusively on separate tuning seeds (`100..104`) and evaluated on held-out seeds (`0..19`).
3. **Native Objective Preservation:** Each published scheduler optimizes **only** its native objective during `schedule()`. Our common objective $J = 10N + 2I + 5M$ is computed post-hoc by the benchmark evaluator for cross-comparison.
4. **Infeasible / Timeout Inclusion:** Any failed or infeasible step is recorded explicitly (never silently dropped).
