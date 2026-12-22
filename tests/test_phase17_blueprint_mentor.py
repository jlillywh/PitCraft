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


def _bare_blueprint_world(seed_code: str = "AU-EASY-101") -> World:
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.set_geology_seed(w, seed_code=seed_code)["ok"]
    assert tools.set_blueprint_mode(w, enabled=True)["ok"]
    return w


def test_mentor_rule1_ore_sterilization_positive_and_negative():
    # Positive: waste dump directly on top of the high-grade orebody -> flagged
    w_pos = _bare_blueprint_world()
    z0 = w_pos.sim.block_model.zones[0]
    assert tools.propose_dump(w_pos, x=z0.cx - 40.0, y=z0.cy - 35.0, width=80.0, length=70.0, lift_height=10.0)["ok"]
    assert tools.confirm_build(w_pos)["ok"]
    rules_pos = {f["rule"] for f in tools.review_blueprint(w_pos)["findings"]}
    assert "ore_sterilization" in rules_pos

    # Negative: waste dump sited cleanly away from the compact orebody -> NOT flagged
    w_neg = _bare_blueprint_world()
    assert tools.propose_dump(w_neg, x=380.0, y=280.0, width=80.0, length=70.0, lift_height=10.0)["ok"]
    assert tools.confirm_build(w_neg)["ok"]
    rules_neg = {f["rule"] for f in tools.review_blueprint(w_neg)["findings"]}
    assert "ore_sterilization" not in rules_neg


def test_mentor_rule2_tsf_year3_sizing_positive_and_negative():
    # Positive A: slurry CIL plant with NO TSF -> crit tsf_sizing
    w_missing = _bare_blueprint_world()
    assert tools.propose_plant(w_missing, x=360.0, y=280.0, width=65.0, length=45.0, route="cil", throughput_tpd=4000.0)["ok"]
    assert tools.confirm_build(w_missing)["ok"]
    f_missing = [f for f in tools.review_blueprint(w_missing)["findings"] if f["rule"] == "tsf_sizing"]
    assert len(f_missing) == 1 and f_missing[0]["severity"] == "crit"

    # Positive B: slurry plant with TSF too small for Year-3 tailings tonnage -> warn tsf_sizing
    # 500 t/d * 365 * 3 = 547,500 t (~391,071 m³ @ 1.4 t/m³); TSF 80x70x10m (8m usable) = 44,800 m³ << Year-3
    w_small = _bare_blueprint_world()
    assert tools.propose_plant(w_small, x=360.0, y=280.0, width=65.0, length=45.0, route="cil", throughput_tpd=500.0)["ok"]
    assert tools.confirm_build(w_small)["ok"]
    assert tools.propose_tsf(w_small, x=45.0, y=260.0, width=80.0, length=70.0, dam_height_m=10.0)["ok"]
    assert tools.confirm_build(w_small)["ok"]
    f_small = [f for f in tools.review_blueprint(w_small)["findings"] if f["rule"] == "tsf_sizing"]
    assert len(f_small) == 1 and f_small[0]["severity"] == "warn"
    assert "Year-3" in f_small[0]["title"]
    # In Blueprint Mode, the fix action stages without auto-approving
    assert f_small[0]["fix_action"]["args"]["approve_now"] is False

    # Negative A: TSF sized >= Year-3 tonnage (300 t/d -> 234,643 m³ Year-3; TSF 140x110x20m = 277,200 m³) -> clear!
    w_ok = _bare_blueprint_world()
    assert tools.propose_plant(w_ok, x=360.0, y=280.0, width=65.0, length=45.0, route="cil", throughput_tpd=300.0)["ok"]
    assert tools.confirm_build(w_ok)["ok"]
    assert tools.propose_tsf(w_ok, x=45.0, y=240.0, width=140.0, length=110.0, dam_height_m=20.0)["ok"]
    assert tools.confirm_build(w_ok)["ok"]
    assert "tsf_sizing" not in {f["rule"] for f in tools.review_blueprint(w_ok)["findings"]}

    # Negative B: dry heap_leach route does not require a slurry TSF -> clear!
    w_hl = _bare_blueprint_world()
    assert tools.propose_plant(w_hl, x=360.0, y=280.0, width=65.0, length=45.0, route="heap_leach", throughput_tpd=4000.0)["ok"]
    assert tools.confirm_build(w_hl)["ok"]
    assert "tsf_sizing" not in {f["rule"] for f in tools.review_blueprint(w_hl)["findings"]}


def test_mentor_rule3_haul_road_grade_positive_and_negative():
    # Positive: steep > 10% haul road triggers haul_road_grade
    w_pos = _bare_blueprint_world()
    assert tools.propose_pit(w_pos, x=150.0, y=150.0, width=70.0, length=60.0, depth=15.0)["ok"]
    assert tools.confirm_build(w_pos)["ok"]
    assert tools.propose_dump(w_pos, x=330.0, y=220.0, width=80.0, length=70.0, lift_height=10.0)["ok"]
    assert tools.confirm_build(w_pos)["ok"]
    assert tools.propose_haul_road(w_pos, points=[[225.0, 180.0], [325.0, 250.0]])["ok"]
    assert tools.confirm_build(w_pos)["ok"]
    assert tools.assign_excavator(w_pos, pit_id=1, dump_id=1)["ok"]
    w_pos.sim.terrain.heights[:, 270:] += 18.0
    assert "haul_road_grade" in {f["rule"] for f in tools.review_blueprint(w_pos)["findings"]}

    # Negative: flat 0% haul road -> NOT flagged
    w_neg = _bare_blueprint_world()
    assert tools.propose_pit(w_neg, x=150.0, y=150.0, width=70.0, length=60.0, depth=15.0)["ok"]
    assert tools.confirm_build(w_neg)["ok"]
    assert tools.propose_dump(w_neg, x=330.0, y=220.0, width=80.0, length=70.0, lift_height=10.0)["ok"]
    assert tools.confirm_build(w_neg)["ok"]
    assert tools.propose_haul_road(w_neg, points=[[225.0, 180.0], [325.0, 250.0]])["ok"]
    assert tools.confirm_build(w_neg)["ok"]
    assert tools.assign_excavator(w_neg, pit_id=1, dump_id=1)["ok"]
    assert "haul_road_grade" not in {f["rule"] for f in tools.review_blueprint(w_neg)["findings"]}


def test_mentor_rule4_storm_hydrology_positive_and_negative():
    # Positive: disturbed pit + dump with no water pond -> flagged
    w_pos = _bare_blueprint_world()
    assert tools.propose_pit(w_pos, x=155.0, y=150.0, width=80.0, length=70.0, depth=15.0)["ok"]
    assert tools.confirm_build(w_pos)["ok"]
    assert "storm_hydrology" in {f["rule"] for f in tools.review_blueprint(w_pos)["findings"]}

    # Negative: contact pond sized well above 100-yr runoff -> NOT flagged
    assert tools.propose_water_pond(w_pos, x=340.0, y=40.0, width=60.0, length=50.0, kind="contact_pond", depth_m=5.0)["ok"]
    assert tools.confirm_build(w_pos)["ok"]
    assert "storm_hydrology" not in {f["rule"] for f in tools.review_blueprint(w_pos)["findings"]}


def test_mentor_rule5_geotech_fos_positive_and_negative():
    # Positive: overly steep deep wall without dewatering -> FoS < 1.30 -> crit geotech_fos
    w_pos = _bare_blueprint_world()
    assert tools.propose_pit(
        w_pos, x=155.0, y=150.0, width=80.0, length=70.0, depth=40.0, batter_angle_deg=82.0, berm_width_m=1.0
    )["ok"]
    assert tools.confirm_build(w_pos)["ok"]
    assert tools.set_dewatering(w_pos, on=False)["ok"]
    f_geo = [f for f in tools.review_blueprint(w_pos)["findings"] if f["rule"] == "geotech_fos"]
    assert len(f_geo) == 1 and f_geo[0]["severity"] == "crit"

    # Negative: safe 60° batter / 5 m berm -> NOT flagged
    w_neg = _bare_blueprint_world()
    assert tools.propose_pit(
        w_neg, x=155.0, y=150.0, width=80.0, length=70.0, depth=20.0, batter_angle_deg=60.0, berm_width_m=5.0
    )["ok"]
    assert tools.confirm_build(w_neg)["ok"]
    assert "geotech_fos" not in {f["rule"] for f in tools.review_blueprint(w_neg)["findings"]}


def test_mentor_rule6_closure_rehab_positive_and_negative_and_clean_grade_a_plus():
    # Positive: pit with no topsoil pile -> info closure_rehab
    w = _bare_blueprint_world()
    assert tools.propose_pit(w, x=155.0, y=150.0, width=80.0, length=70.0, depth=20.0, batter_angle_deg=62.0, berm_width_m=5.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_water_pond(w, x=340.0, y=40.0, width=60.0, length=50.0, kind="contact_pond", depth_m=5.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert "closure_rehab" in {f["rule"] for f in tools.review_blueprint(w)["findings"]}

    # Negative + Clean A+ check: add off-ore topsoil pile -> ALL 6 rules pass (Grade A+, 100/100)
    assert tools.propose_topsoil_stockpile(w, x=35.0, y=35.0, width=65.0, length=55.0, lift_height=5.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    rev = tools.review_blueprint(w)
    assert rev["findings"] == []
    assert rev["score"] == 100
    assert rev["grade"] == "A+"
