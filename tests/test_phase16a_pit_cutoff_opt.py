"""Tests for Phase 16a: Optimised Pit Shells (Starter + Ultimate) & Lane-Style Cut-Off Grade."""
from __future__ import annotations

from mine import tools
from mine.config import load_config, merged
from mine.geology import BlockModel
from mine.optimize import optimize_cutoff_grade, optimize_pit_shell
from mine.world import World


def test_pit_shell_and_lane_cutoff_optimization_on_easy_gold():
    cfg = load_config()
    bm = BlockModel(500.0, 400.0, 100.0, seed=101, deposit="gold", difficulty="easy")

    pit_opt = optimize_pit_shell(bm, cfg, max_depth_m=35.0)
    ult = pit_opt["ultimate_shell"]
    st = pit_opt["starter_shell"]
    assert ult["net_value_usd"] > 0.0
    assert ult["ore_tonnes"] > 10_000.0
    assert ult["net_value_usd"] >= st["net_value_usd"]
    assert pit_opt["student_why"]

    co_opt = optimize_cutoff_grade(bm, cfg, pit_rect=tuple(ult["rect"]), depth_m=ult["depth_m"])
    assert len(co_opt["curve"]) == 8
    assert co_opt["optimal_npv_usd"] == max(pt["npv_usd"] for pt in co_opt["curve"])
    assert co_opt["optimal_cutoff"] > 0.0
    assert co_opt["student_why"]


def test_optimize_pit_and_cutoff_tool_populates_3d_shell_and_applies_cutoff():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.set_geology_seed(w, seed_code="AU-EASY-101")["ok"]
    r = tools.optimize_pit_and_cutoff(w, max_depth_m=35.0, apply_cutoff=True)
    assert r["ok"] is True
    assert w.sim.optimal_pit_shell is not None
    assert w.sim.cutoff_grade_gt == r["cutoff_optimization"]["optimal_cutoff"]
    assert w.sim.stats()["optimal_pit_shell"] is not None
