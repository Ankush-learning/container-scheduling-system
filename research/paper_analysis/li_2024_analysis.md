# Paper 1 Analysis: Li et al. (2024)

**Citation:** Xiang Li, Linfeng Wen, Minxian Xu, Kejiang Ye. *"An Interference-Aware Approach for Co-located Container Orchestration with Novel Metric."* arXiv:2402.08917 (2024).
**URL:** https://arxiv.org/abs/2402.08917

---

## 1. Classification
**Class C — Paper-inspired implementation (with documented adaptations).**
*Reason:* The original paper uses Linux kernel eBPF `runqlat` (scheduler run-queue latency) histograms, online service QPS, and mixed online/offline service traces from a live cluster to train its ML interference predictor. Our repository's simulator operates on CPU/memory demand traces and Docker `stress-ng` pairwise slowdown measurements (`data/measured_interference.json`) rather than kernel `runqlat` traces or QPS telemetry.

---

## 2. Core Problem & Novel Metric
- **Problem:** Co-locating latency-sensitive **online services** with resource-intensive **offline batch jobs** causes performance degradation that raw CPU/memory utilization metrics fail to capture accurately.
- **Novel Metric:** **Scheduling Latency (`runqlat`)** — the time a runnable thread waits in the OS scheduler run queue before getting CPU time, which correlates strongly with online service tail latency (p90 / p99 response time).

---

## 3. Mathematical Formulation & Scheduling Mechanism
1. **ML Interference Predictor:**
   - Evaluates supervised regressors/classifiers including **Random Forest**, **XGBoost**, **MLP**, **SVR**, and **Linear Regression** to predict host-level interference (quantified via scheduling latency / performance degradation) from:
     - Workload type / profile
     - Traffic intensity (QPS)
     - Container CPU & memory allocations
     - Host state / background utilization & baseline scheduling latency features
   - **Resource Allocation Model:** Predicts CPU/memory requirements for online services from workload type and QPS.
2. **Interference-Aware Scheduling:**
   - For each candidate container $c$ and host $m$:
     - Check hard capacity feasibility (CPU and memory).
     - Query the trained ML model to predict the resulting interference $\hat{I}(c, m, \text{state}_m)$ if $c$ is placed on $m$.
     - Select the feasible host $m^*$ minimizing predicted interference (breaking ties by load balance / remaining capacity).
   - **Native Objective (scheduling stage):**
     $$\min \sum_{c} \hat{I}(c, x_c) + \lambda \cdot \text{Imbalance}(x)$$
     subject to $\sum_{c \in m} \text{cpu}_c \le C_m^{\text{cpu}}$ and $\sum_{c \in m} \text{mem}_c \le C_m^{\text{mem}}$.

---

## 4. Resource, Workload & Migration Assumptions
- **Resources:** Host CPU and memory capacities; kernel run-queue contention.
- **Workloads:** Heterogeneous online (latency-critical) + offline (batch) co-located containers.
- **Migration:** Primarily placement/rescheduling oriented; does not explicitly optimize a memory-proportional migration cost term in the core interference-prediction formulation.

---

## 5. Experimental Environment, Metrics & Published Claims
- **Metrics in paper:** Average, p90, and p99 response time of online services; prediction accuracy (MAE / RMSE); resource utilization.
- **Published claims (abstract & summary):** Reduces average, p90, and p99 response times of online services compared to baseline schedulers while maintaining balanced cluster utilization.
- **Limitations:** Requires kernel-level `runqlat` instrumentation (`bcc`/`eBPF`) and labeled co-location training traces; does not include explicit migration-cost or hysteresis anti-thrashing constraints.

---

## 6. Adaptation Plan for Our Repository
- **Training/Evaluation Separation:** Train a `scikit-learn` `RandomForestRegressor` (with strict train/eval split — no leakage of evaluation seeds) on synthetic + measured co-location samples derived from `data/measured_interference.json` and proxy contention features (container CPU/mem, host CPU/mem utilization, co-located container count, profile indicators).
- **Diagnostics:** Report prediction **MAE**, **RMSE**, and **ML inference overhead (sec)** alongside placement metrics, and compare predicted interference $\hat{I}$ against actual measured/proxy interference $I$.
