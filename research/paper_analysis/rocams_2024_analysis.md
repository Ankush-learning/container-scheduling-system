# Paper 2 Analysis: ROCAMS (2024)

**Citation:** Reza Rabieyan, Ramin Yahyapour, Patrick Jahnke / Michael Schmidt. *"Optimization of containerized application deployment in virtualized environments: a novel mathematical framework for resource-efficient and energy-aware server infrastructure."* *The Journal of Supercomputing* (Springer, 2024). DOI: `10.1007/s11227-024-06304-5`.

---

## 1. Classification
**Class B — Reproduction with documented adaptations.**
*Reason:* Full Springer PDF is paywalled; however, the published abstract, metadata, and framework structure (MILP container placement, replacement, and migration optimization minimizing server power/energy, resource imbalance, and migration overhead) are clearly documented. We derive an independent MILP formulation in PuLP/CBC using standard linear server power modeling and explicit replacement/migration decision variables, and document the virtualized-VM vs. Kubernetes-node adaptation.

---

## 2. Mathematical Formulation (Independently Derived from ROCAMS)
Let $C$ be the set of containers and $M$ be the set of physical/virtual hosts.

### Decision Variables
- $x_{c,m} \in \{0, 1\}$: $1$ if container $c \in C$ is placed on host $m \in M$.
- $y_m \in \{0, 1\}$: $1$ if host $m \in M$ is active (powered on).
- $r_c \in \{0, 1\}$: $1$ if container $c$ is replaced/migrated from its previous host $\text{prev}(c)$ ($r_c \ge 1 - x_{c,\text{prev}(c)}$).
- $u_m^{\text{cpu}} \in [0, 1]$: normalized CPU utilization of host $m$.
- $d_{\max} \ge 0$: maximum resource utilization disparity across active hosts (linearized load-balance term).

### Native Objective Function
ROCAMS jointly minimizes **(1) server power/energy consumption**, **(2) resource utilization disparity**, and **(3) container replacement/migration overhead**:

$$\min \;\; \alpha_E \sum_{m \in M} \left( P_m^{\text{idle}} \, y_m + (P_m^{\text{max}} - P_m^{\text{idle}}) \, u_m^{\text{cpu}} \right) + \alpha_B \, d_{\max} + \alpha_R \sum_{c \in C} \text{Cost}_c^{\text{mig}} \, r_c$$

*(No pairwise interference term $I$ is present in ROCAMS.)*

### Constraints
1. **Assignment:** $\sum_{m \in M} x_{c,m} = 1 \quad \forall c \in C$.
2. **Host Capacity & Active Linking:**
   $$\sum_{c \in C} \text{cpu}_c \, x_{c,m} \le C_m^{\text{cpu}} \, y_m, \quad \sum_{c \in C} \text{mem}_c \, x_{c,m} \le C_m^{\text{mem}} \, y_m \quad \forall m \in M.$$
3. **CPU Utilization Definition:** $u_m^{\text{cpu}} = \frac{1}{C_m^{\text{cpu}}} \sum_{c \in C} \text{cpu}_c \, x_{c,m}$.
4. **Linearized Resource Balance:** $|u_m^{\text{cpu}} - \bar{u}^{\text{cpu}}| \le d_{\max}$ for active hosts (or $\max_m u_m^{\text{cpu}} - \min_{m \text{ active}} u_m^{\text{cpu}}$ / deviation from target utilization).
5. **Replacement / Migration Tracking:** $r_c \ge 1 - x_{c,\text{prev}(c)} \quad \forall c \in C$ with $\text{prev}(c) \in M$.

---

## 3. Resource, Workload & Environment Assumptions
- **Environment:** Virtualized cloud servers (VMs/hosts) with idle power $P^{\text{idle}}$ and dynamic CPU-linear power $(P^{\text{max}} - P^{\text{idle}}) u_m^{\text{cpu}}$ (standard data-center server model, e.g. $P^{\text{idle}} = 120\text{ W}$, $P^{\text{max}} = 250\text{ W}$ per host).
- **Interference Model:** None (assumes performance is preserved as long as CPU/memory capacities and load balance are respected).
- **Limitations:** Does not model pairwise co-location interference or hysteresis locks; in large clusters MILP can hit solver time limits (ROCAMS pairs MILP with metaheuristics like PSO/GA).

---

## 4. Adaptation Notes for Our Simulator
- Physical/virtualized hosts map 1-to-1 to our logical worker nodes (`node-0`, ..., `node-{N-1}`).
- Energy is reported using the explicit linear server power model $E = \sum_m (P^{\text{idle}} y_m + (P^{\text{max}} - P^{\text{idle}}) u_m^{\text{cpu}}) \cdot \Delta t$ and labelled as **modelled energy (Watts / Wh)** rather than hardware watt-meter measurements.
- If CBC times out or is infeasible, an energy- and balance-aware greedy fallback repairs/places containers so all runs return valid diagnostics.
