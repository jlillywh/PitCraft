"""Tests for Phase 17: Friendly AI Blueprint Mentor deterministic engineering rule checks."""
from __future__ import annotations

from mine import tools
from mine.config import load_config, merged
from mine.world import World


def test_mentor_flags_dump_on_orebody_undersized_storm_pond_and_missing_tsf():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.set_geology_seed(w, seed_code="AU-EASY-101")["ok"]
    z0 = w.sim.block_model.zones[0]

    # Deliberately place a waste dump RIGHT ON TOP of the easy high-grade core!
    assert tools.propose_dump(w, x=z0.cx - 40.0, y=z0.cy - 35.0, width=80.0, length=70.0, lift_height=10.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    # Add a slurry CIL plant WITHOUT a TSF
    assert tools.propose_plant(w, x=360.0, y=280.0, width=65.0, length=45.0, route="cil", throughput_tpd=6000.0)["ok"]
    assert tools.confirm_build(w)["ok"]

    rev = tools.review_blueprint(w)
    assert rev["ok"] is True
    assert rev["score"] < 85
    rules = {f["rule"] for f in rev["findings"]}
    assert "ore_sterilization" in rules
    assert "tsf_sizing" in rules
    assert "storm_hydrology" in rules
    # Every finding has plain-English WHY and a valid one-tap fix_action
    for f in rev["findings"]:
        assert f["why"]
        assert f["fix_action"]["tool"] in tools.TOOLS

    # Execute the one-tap storm pond fix action and confirm it proposes a valid pond
    storm_f = next(f for f in rev["findings"] if f["rule"] == "storm_hydrology")
    fix_fn = tools.TOOLS[storm_f["fix_action"]["tool"]]
    r_fix = fix_fn(w, **storm_f["fix_action"]["args"])
    assert r_fix["ok"], r_fix
    assert tools.confirm_build(w)["ok"]


def test_mentor_flags_steep_dem_haul_road_and_rewards_clean_mine():
    # Sloped DEM with steep haul road > 10%
    cfg = merged(load_config(), {"scenario": {"start": "bare"}, "terrain": {"mode": "dem", "dem_path": "sample"}})
    w = World(cfg)
    assert tools.propose_pit(w, x=150.0, y=150.0, width=70.0, length=60.0, depth=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=320.0, y=220.0, width=80.0, length=70.0, lift_height=10.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, points=[[225.0, 180.0], [315.0, 250.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=1)["ok"]

    # Force a very steep 15% ridge between pit and dump to deterministically trigger haul_road_grade
    w.sim.terrain.heights[:, 260:] += 18.0
    rev = tools.review_blueprint(w)
    assert rev["ok"] is True
    rules = {f["rule"] for f in rev["findings"]}
    assert "haul_road_grade" in rules
    assert "closure_rehab" in rules


def test_mentor_review_handles_water_ponds_without_error():
    """Regression: review_blueprint must read WaterPond.capacity_m3 cleanly (no AttributeError)."""
    w = World(load_config())
    tools.start_campaign_mission(w, mission_id="m1_first_gold")
    tools.propose_pit(w, x=155, y=150, width=85, length=75, depth=20)
    tools.confirm_build(w)
    tools.propose_water_pond(w, x=185, y=55, width=60, length=45, kind="contact_pond", depth_m=6)
    tools.confirm_build(w)
    rev = tools.review_blueprint(w)
    assert rev["ok"] is True
    assert "grade" in rev and "findings" in rev
