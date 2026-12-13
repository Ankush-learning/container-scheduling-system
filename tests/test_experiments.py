"""Tests for Phase 2 experiment runner (fast mini-run verifying CSV & metadata output)."""

import json

from experiments.run_sim import run_experiments


def test_run_experiments_mini_end_to_end(tmp_path):
    out = run_experiments(
        scales=[10],
        num_seeds=2,
        seed_start=0,
        num_steps=5,
        time_limit_seconds=2,
        max_ilp_containers=25,
        workers=1,
        out_dir=tmp_path,
        run_scalability_probe=True,
        scalability_scales=[10],
        scalability_seeds=1,
        scalability_time_limit=2,
    )
    assert len(out["runs"]) == 2 * 5  # 2 seeds * 5 methods
    assert len(out["summary"]) == 5
    assert len(out["scalability"]) == 2  # init + reopt

    assert (tmp_path / "sim_runs.csv").exists()
    assert (tmp_path / "sim_summary.csv").exists()
    assert (tmp_path / "ilp_scalability.csv").exists()
    meta_path = tmp_path / "run_metadata.json"
    assert meta_path.exists()
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["seeds"] == [0, 1]
    assert meta["scales"] == [10]
