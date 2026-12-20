"""Tests for barren shallow overburden leaching & Phase 10.1 dump/stockpile capacity backpressure."""
import numpy as np
import pytest

from mine import tools
from mine.config import load_config, merged
from mine.geology import DOMAIN_OVERBURDEN, DOMAIN_OXIDE, BlockModel
from mine.world import World


def test_shallow_overburden_is_predominantly_barren_waste():
    cfg = load_config()
    bm = BlockModel.from_config(cfg)
    cutoff = cfg["geology"]["cutoff_grade_gt"]

    ob_grades = bm.grades_gt[bm.domains == DOMAIN_OVERBURDEN]
    ox_grades = bm.grades_gt[bm.domains == DOMAIN_OXIDE]
    assert ob_grades.size > 0 and ox_grades.size > 0
    # Shallow overburden should have far lower mean grade & ore fraction than deeper oxide rock
    assert float(np.mean(ob_grades)) < float(np.mean(ox_grades))
    ob_ore_frac = float(np.mean(ob_grades >= cutoff))
    assert ob_ore_frac < 0.05


def test_stockpile_throttle_and_plant_coupled_hard_backpressure():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    z1 = w.sim.block_model.zones[0]
    cx = min(max(round(z1.cx), 90.0), 210.0)
    cy = min(max(round(z1.cy), 90.0), 290.0)

    # Pit over Zone 1 + Waste Dump + deliberately compact Ore Stockpile (40x40 m) + small Plant + TSF
    assert tools.propose_pit(w, cx=cx, cy=cy, width=80.0, length=80.0, depth=20.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=350.0, y=240.0, width=100.0, length=100.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_stockpile(w, x=350.0, y=80.0, width=40.0, length=40.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_plant(w, x=240.0, y=310.0, width=60.0, length=40.0, throughput_tpd=500.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_tsf(w, x=20.0, y=270.0, width=90.0, length=80.0, dam_height_m=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_conveyor(w)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_pipeline(w)["ok"]
    assert tools.confirm_build(w)["ok"]

    # Auto-route haul roads from Pit 1 to Waste Dump 1 & Ore Stockpile 2
    assert tools.propose_auto_roads(w)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=1, stockpile_id=2)["ok"]

    sp = w.layout.dumps[2]
    assert sp.design_capacity_m3 > 0.0
    assert sp.capacity_state() == "normal"

    # Pre-fill stockpile to 85% to verify immediate soft throttling (50% rate -> 2x pass time)
    base_pass = w.sim.pass_time_s
    fill_85_m3 = sp.design_capacity_m3 * 0.85
    fill_85_t = fill_85_m3 / w.sim.swell * w.sim.density
    sp.place(fill_85_m3, tonnes=fill_85_t, gold_g=fill_85_t * 2.0)
    assert sp.capacity_state(0.80) == "high"
    assert w.sim._effective_pass_time_s() == pytest.approx(base_pass * 2.0, rel=1e-3)
    alerts = w.sim.feedback_alerts()
    assert any(a["severity"] == "throttle" and "Ore Stockpile 2" in a["source"] for a in alerts)

    # Top up stockpile to 100% -> hard halt alert and backpressure with connected plant
    rem_m3 = sp.remaining_capacity_m3 + 5.0
    rem_t = rem_m3 / w.sim.swell * w.sim.density
    sp.place(rem_m3, tonnes=rem_t, gold_g=rem_t * 2.0)
    assert sp.capacity_state(0.80) == "full"
    alerts_full = w.sim.feedback_alerts()
    assert any(a["severity"] == "halt" and "Ore Stockpile 2" in a["source"] for a in alerts_full)

    # Advance 12 h: plant reclaims ore from the full stockpile, lowering fill_pct cleanly
    before_sp_t = sp.placed_tonnes
    w.advance(12 * 3600)
    assert w.sim.ore_processed_t > 0.0
    assert sp.placed_tonnes != before_sp_t
    mb = w.sim.mass_balance()
    assert mb["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert mb["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-5)


def test_stockpile_backpressure_hysteresis_prevents_flicker():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.propose_pit(w, x=155.0, y=150.0, width=80.0, length=80.0, depth=20.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=350.0, y=240.0, width=100.0, length=100.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_stockpile(w, x=350.0, y=80.0, width=40.0, length=40.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    sp = w.layout.dumps[2]

    # Hit 100% -> halted
    rem_m3 = sp.design_capacity_m3 + 5.0
    rem_t = rem_m3 / w.sim.swell * w.sim.density
    sp.place(rem_m3, tonnes=rem_t, gold_g=rem_t * 2.0)
    assert w.sim._pad_is_halted(2, sp) is True

    # Small reclaim to ~98% stays halted (hysteresis holds until below 96%)
    small_t = rem_t * 0.02
    sp.reclaim(small_t, w.sim.density, w.sim.swell)
    assert sp.fill_pct > 0.96
    assert w.sim._pad_is_halted(2, sp) is True
    alerts_mid = w.sim.feedback_alerts()
    assert any(a["severity"] == "halt" and "Ore Stockpile 2" in a["source"] for a in alerts_mid)

    # Larger reclaim below 96% releases halt back into soft throttle (never "100% throttle")
    more_t = rem_t * 0.06
    sp.reclaim(more_t, w.sim.density, w.sim.swell)
    assert sp.fill_pct < 0.96
    assert w.sim._pad_is_halted(2, sp) is False
    alerts_rel = w.sim.feedback_alerts()
    assert any(a["severity"] == "throttle" and "100%" not in a["message"] for a in alerts_rel)
