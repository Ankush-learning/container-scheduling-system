# Paper 3 Analysis: Two-Stage Container Management (2022)

**Citation:** Weiwen Zhang, Lei Chen, Jinzhou Luo, Jianqi Liu. *"A two-stage container management in the cloud for optimizing the load balancing and migration cost."* *Future Generation Computer Systems* (Elsevier), Vol. 135, pp. 303–314, 2022. DOI: `10.1016/j.future.2022.05.002`.

---

## 1. Classification
**Class B — Reproduction with documented adaptations.**
*Reason:* The two-stage architecture — **Stage 1: Balance-Aware Container Placement (BACP)** on a long time scale, and **Stage 2: Adaptive Threshold Container Migration (ATCM)** on a short time scale — is clearly established in the paper. Where exact internal hyperparameter constants of the Elsevier full text are behind paywall, we document our parameterized thresholds and preserve the strict two-stage separation, variance-based load-balancing objective, and migration-cost model.

---

## 2. Two-Stage Algorithm & Mathematical Formulation

### Stage 1: Balance-Aware Container Placement (BACP)
- **Trigger:** Initial deployment or when unplaced containers arrive (long time scale).
- **Objective:** Minimize cluster-wide resource utilization variance across servers $m \in M$:
  $$\min \;\; \text{Var}(U) = \frac{1}{|M|} \sum_{m \in M} \left( u_m - \bar{u} \right)^2$$
  where $u_m = \frac{1}{2}\left(\frac{\text{load}_m^{\text{cpu}}}{C_m^{\text{cpu}}} + \frac{\text{load}_m^{\text{mem}}}{C_m^{\text{mem}}}\right)$ is the normalized combined utilization of node $m$.
- **Mechanism:** Iteratively places each container $c$ onto the feasible host $m$ (respecting CPU and memory capacity) that yields the **minimum resulting cluster utilization variance** $\text{Var}(U)$.

### Stage 2: Adaptive Threshold Container Migration (ATCM)
- **Trigger:** Runtime workload fluctuation (short time scale).
- **Adaptive Thresholds:**
  - Compute current mean cluster utilization $\bar{u}$ and standard deviation $\sigma_u$ across nodes.
  - Upper overload threshold: $T_{\text{upper}} = \min(H_{\text{cap}}, \max(T_{\text{base\_hi}}, \bar{u} + k \cdot \sigma_u))$ (where $H_{\text{cap}}$ is node capacity/headroom).
  - Lower underload threshold: $T_{\text{lower}} = \max(0.0, \bar{u} - k \cdot \sigma_u)$.
- **Migration Selection & Cost:**
  - Identify overloaded nodes ($u_m > T_{\text{upper}}$ or exceeding CPU/memory capacity) and underloaded/balanced target nodes ($u_m < T_{\text{upper}}$).
  - From each overloaded node, select container(s) $c$ minimizing **migration cost** $\text{Cost}_c = \text{mem}_c / \text{mem\_unit}$ (or maximizing imbalance reduction per unit migration cost) and move to the feasible target node that minimizes post-migration variance $\text{Var}(U)$ without pushing the target above $T_{\text{upper}}$.
  - If all nodes are within $[T_{\text{lower}}, T_{\text{upper}}]$ and no capacity is violated, **0 migrations** are triggered.

---

## 3. Resource, Workload & Migration Assumptions
- **Resources:** Multi-dimensional CPU and memory capacities on cloud servers.
- **Interference Model:** None (focuses purely on load balancing vs. migration cost).
- **Metrics in paper:** Cluster load-balance degree (utilization variance / std), migration count, migration cost, and execution time (compared against PSO and CRO metaheuristics).
- **Limitations:** Spreads containers across all nodes to minimize variance rather than consolidating onto fewer active nodes, and does not account for pairwise co-location interference.

---

## 4. Adaptation Notes for Our Simulator
- Both Stage 1 (BACP) and Stage 2 (ATCM) are implemented as explicit, separate functions/steps and timed independently (`stage1_time_sec`, `stage2_time_sec`) in diagnostics.
- On step 0 (initial placement) or when new containers appear, Stage 1 (BACP) runs; on subsequent steps, Stage 2 (ATCM) runs.
