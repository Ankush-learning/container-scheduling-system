# Paper 4 Analysis: Yan et al. (2022)

**Citation:** Jie Yan, Yunlei Lu, Liting Chen, et al. *"Solving the Batch Stochastic Bin Packing Problem in Cloud: A Chance-Constrained Optimization Approach."* KDD 2022 / arXiv:2207.11122 (2022).
**URL:** https://arxiv.org/abs/2207.11122

---

## 1. Classification
**Class B — Reproduction with documented adaptations.**
*Reason:* The paper's core contribution — **Used Capacity at Confidence (UCaC)** under Gaussian approximation of stochastic container demands, chance-constrained bin capacity, and the **UCaC Best Fit** heuristic — is reproduced directly. The adaptation is that our simulator provides a rolling history of observed container demands rather than Microsoft Azure's proprietary multi-day generative workload trace, so per-container mean $\mu_c$ and standard deviation $\sigma_c$ are estimated online from historical observations up to step $t$ (with a cold-start prior on step 0).

---

## 2. Mathematical Formulation (Chance-Constrained SBPP)

### Stochastic Resource Model
Each container $c \in C$ has stochastic CPU (and memory) demand modeled as a random variable $X_c$ with mean $\mu_c$ and variance $\sigma_c^2$ (assuming independence across containers on a node $m$).

For node $m$ hosting container set $S_m \subseteq C$:
- Aggregate mean demand: $\mu_m = \sum_{c \in S_m} \mu_c$
- Aggregate standard deviation: $\sigma_m = \sqrt{\sum_{c \in S_m} \sigma_c^2}$

### Chance Constraint & UCaC Metric
For a required confidence level $\alpha \in (0.5, 1)$ (e.g., $\alpha = 0.95$ or $\alpha = 0.99$, where $\Phi^{-1}(\alpha)$ is the standard normal inverse CDF):
$$\mathbb{P}\left(\sum_{c \in S_m} X_c \le C_m\right) \ge \alpha \quad \Longleftrightarrow \quad \text{UCaC}_m(\alpha) = \mu_m + \Phi^{-1}(\alpha) \cdot \sigma_m \le C_m$$

### Native Objective
Minimize **Cluster UCaC** across all hosts $m \in M$:
$$\min \;\; \sum_{m \in M} \text{UCaC}_m(\alpha) = \sum_{m \in M} \left( \mu_m + \Phi^{-1}(\alpha) \cdot \sqrt{\sum_{c \in S_m} \sigma_c^2} \right)$$
subject to:
1. $\text{UCaC}_m^{\text{cpu}}(\alpha) \le C_m^{\text{cpu}}$ and $\text{UCaC}_m^{\text{mem}}(\alpha) \le C_m^{\text{mem}} \quad \forall m \in M$.
2. Every container assigned to exactly one node.

### UCaC Best Fit Scheduling Algorithm
1. Maintain rolling $(\mu_c, \sigma_c)$ estimates per container from observed history (no future ground truth).
2. Keep existing feasible placements when all nodes satisfy the chance constraint (avoiding gratuitous migrations).
3. For any unplaced container or containers evicted from a node violating $\text{UCaC}_m(\alpha) > C_m$, sort by descending $\mu_c + \Phi^{-1}(\alpha)\sigma_c$ and place onto the feasible node $m$ that **minimizes the marginal increase in $\text{UCaC}_m(\alpha)$** (equivalently tightest UCaC fit / minimum variance growth).

---

## 3. Resource, Workload & Evaluation Metrics
- **Metrics in paper:** Cluster UCaC, capacity violation probability, chance-constraint satisfaction rate, active nodes, resource utilization, and runtime.
- **Interference Model:** None.
- **Limitations:** Does not model pairwise co-location interference; assumes independent Gaussian demands per container.
