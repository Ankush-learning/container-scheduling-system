"""Unit tests for the common Scheduler interface and all 5 published research baselines."""

from __future__ import annotations

import pytest

from src.config import build_nodes, load_config
from src.interference import InterferenceEstimator
from src.research_baselines.base import OurILPScheduler, Scheduler
from src.research_baselines.li_interference import LiInterferenceScheduler
from src.research_baselines.rocams import ROCAMSScheduler
from src.research_baselines.tetris_mpc import TetrisMPCScheduler
from src.research_baselines.two_stage import TwoStageScheduler
from src.research_baselines.yan_stochastic import YanStochasticScheduler
from src.workload import generate_workload


def _build_all_schedulers(cfg):
    return [
        OurILPScheduler(cfg),
        ROCAMSScheduler(headroom_ratio=cfg["cluster"]["headroom_ratio"], time_limit_seconds=2),
        LiInterferenceScheduler(cfg, headroom_ratio=cfg["cluster"]["headroom_ratio"]),
        TwoStageScheduler(headroom_ratio=cfg["cluster"]["headroom_ratio"]),
        YanStochasticScheduler(confidence_alpha=0.95),
        TetrisMPCScheduler(horizon=3, headroom_ratio=cfg["cluster"]["headroom_ratio"]),
    ]


@pytest.mark.parametrize(
    "scheduler_idx",
    [0, 1, 2, 3, 4, 5],
    ids=["our_ilp", "rocams", "li_2024", "two_stage", "yan_2022", "tetris_2024"],
)
def test_scheduler_multi_step_feasibility_and_diagnostics(scheduler_idx: int):
    cfg = load_config()
    nodes = build_nodes(cfg, num_containers=10)
    trace = generate_workload(10, 6, cfg, seed=11)
    est = InterferenceEstimator(cfg)

    sched: Scheduler = _build_all_schedulers(cfg)[scheduler_idx]
    sched.reset(seed=11)

    prev = None
    history = []
    for step, snap in enumerate(trace):
        history.append(snap)
        pairwise = est.estimate(snap, nodes)
        dec = sched.schedule(
            containers=snap,
            nodes=nodes,
            previous_placement=prev,
            workload_state={
                "step": step,
                "history": history,
                "pairwise_interference": pairwise,
                "config": cfg,
            },
        )
        assert dec.placement is not None
        assert set(dec.placement.keys()) == set(snap.keys())
        assert all(m in nodes for m in dec.placement.values())
        assert dec.runtime_sec >= 0.0

        # Verify physical node capacities are never exceeded
        cpu_load = {m: 0.0 for m in nodes}
        mem_load = {m: 0.0 for m in nodes}
        for c, m in dec.placement.items():
            cpu_load[m] += float(snap[c]["cpu"])
            mem_load[m] += float(snap[c]["mem"])
        for m, cap in nodes.items():
            assert cpu_load[m] <= float(cap["cpu"]) + 1e-6
            assert mem_load[m] <= float(cap["mem"]) + 1e-6

        prev = dec.placement
