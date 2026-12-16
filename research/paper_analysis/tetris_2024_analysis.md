# Paper 5 Analysis: Tetris (2024)

**Citation:** Fei Xu, Xiyue Shen, Shuohao Lin, Li Chen, Zhi Zhou, Fen Xiao, Fangming Liu. *"Tetris: Proactive Container Scheduling for Long-Term Load Balancing in Shared Clusters."* *IEEE Transactions on Services Computing*, Vol. 17, No. 5, Sept.–Oct. 2024.
**URL:** https://fangmingliu.github.io/files/TSC24-Tetris.pdf

---

## 1. Classification
**Class B — Reproduction with documented adaptations.**
*Reason:* We reproduce Tetris's two core architectural pillars — (1) **online time-series resource forecasting** using historical observations only (Holt's linear exponential smoothing / ARIMA-style trend+level forecasting without any access to future ground truth) and (2) **Model Predictive Control (MPC) receding-horizon optimization** over horizon $W$ that jointly minimizes load imbalance and migration cost, applying **only the first step ($t_0$)** before replanning. Adaptations: we use our simulator's 100-step CPU/memory traces instead of ML training cluster traces, and solve the horizon-$W$ MPC subproblem via a fast rolling-horizon MILP/local-search solver within the per-step time budget.

---

## 2. Mathematical Formulation (Predictive MPC)

### Stage 1: Container Resource Predictor (Causal / Online)
Given historical observations $\{u_c(t - k), \dots, u_c(t)\}$ (strictly causal — no future demand access), forecast $\hat{u}_c(t + \tau)$ for $\tau = 0, 1, \dots, W - 1$ using **Holt's Double Exponential Smoothing** (level $\ell_t$ + trend $b_t$):
$$\ell_t = \alpha_{\text{lvl}} \, u_t + (1 - \alpha_{\text{lvl}})(\ell_{t-1} + b_{t-1})$$
$$b_t = \beta_{\text{tr}} \, (\ell_t - \ell_{t-1}) + (1 - \beta_{\text{tr}}) b_{t-1}$$
$$\hat{u}_c(t + \tau) = \text{clip}\left(\ell_t + \tau \, b_t,\; u_{\min},\; u_{\max}\right)$$

### Stage 2: Receding-Horizon MPC Optimization
Over planning horizon $\tau \in \{0, \dots, W - 1\}$ (e.g., $W = 4$):
$$\min_{\{x(\tau)\}_{\tau=0}^{W-1}} \;\; \sum_{\tau=0}^{W-1} \left( \alpha \cdot \text{Imbalance}(x(\tau), \hat{u}(t + \tau)) + \beta \cdot \text{MigrationCost}(x(\tau), x(\tau - 1)) \right)$$
subject to:
1. Assignment: $\sum_{m \in M} x_{c,m}(\tau) = 1 \quad \forall c, \tau$.
2. Forecasted capacity: $\sum_{c \in C} \hat{u}_c^{\text{cpu}}(t + \tau) x_{c,m}(\tau) \le C_m^{\text{cpu}}$ and $\sum_{c \in C} \hat{u}_c^{\text{mem}}(t + \tau) x_{c,m}(\tau) \le C_m^{\text{mem}}$.
3. Migration indicator: $z_c(\tau) \ge 1 - \sum_m x_{c,m}(\tau) x_{c,m}(\tau - 1)$ (linearized in MILP).

**Receding-Horizon Execution:** Apply **only** $x^*(0)$ (the first step's placement decision) to the cluster, observe the true demand at $t + 1$, update the predictor, and re-solve.

---

## 3. Evaluation Metrics & Limitations
- **Metrics in paper:** Prediction MAE/RMSE, cluster load imbalance, total/invalid migrations, SLO/capacity violations, and horizon $W$ sensitivity.
- **Limitations:** Does not model pairwise co-location interference; depends on forecast accuracy (sudden unpredicted bursts can still cause temporary imbalance or capacity violations).
