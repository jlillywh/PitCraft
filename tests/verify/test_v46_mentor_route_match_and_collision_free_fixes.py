"""Stage V46 — Blueprint Mentor Freeboard-Honest Storm Sizing, Collision-Free Fixes & Rule 8 (Plant Route Match).

Verifies:
1. Rule 4 (`storm_hydrology`) uses engineered `usable_capacity_m3` (below `min_freeboard_m`)
   rather than gross `capacity_m3`, flagging ponds whose freeboard-limited storage is below
   80% of the 1-in-100-yr storm runoff even when gross volume exceeds it.
2. Mentor's one-tap `"Draft Starter TSF"` and `"Propose Topsoil Stockpile"` fixes dynamically
   pick collision-free, off-ore coordinates when the default spots `(45, 265)` / `(50, 155)`
   are already occupied by student facilities.
3. Rule 8 (`plant_route_match`) flags incompatible flowsheets (Copper+CIL, Iron+HeapLeach,
   Gold+Beneficiation) with executable one-tap fixes (removing unapproved Blueprint plant or
   proposing a compatible route) and stays silent on valid flowsheets.
"""
from __future__ import annotations

from mine import tools
from mine.config import load_config, merged
from mine.world import World


def test_v46_mentor_rule4_uses_freeboard_honest_usable_capacity():
    """Pond whose gross capacity > 80% storm runoff but usable_capacity < 80% must be flagged."""
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert tools.set_blueprint_mode(w, enabled=True)["ok"]
    # Pit 100 x 100 = 10,000 m2 -> 100-yr runoff = 10,000 * 0.12 * 0.45 = 540 m3 (80% threshold = 432 m3)
    assert tools.propose_pit(w, x=150.0, y=150.0, width=100.0, length=100.0, depth=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    # Pond 20 x 12 = 240 m2, depth 2.1 m, contact_pond min_freeboard = 0.8 m:
    # gross capacity = 504 m3 (> 432 m3!), usable capacity = 240 * 1.3 = 312 m3 (< 432 m3!)
    assert tools.propose_water_pond(
        w, x=340.0, y=40.0, width=20.0, length=12.0, kind="contact_pond", depth_m=2.1,
    )["ok"]
    assert tools.confirm_build(w)["ok"]
    wp = w.layout.water_ponds[1]
    assert wp.capacity_m3 > 432.0
    assert wp.usable_capacity_m3 < 432.0

    rules = {f["rule"] for f in tools.review_blueprint(w)["findings"]}
    assert "storm_hydrology" in rules


def test_v46_mentor_one_tap_tsf_and_topsoil_fixes_avoid_occupied_default_spots():
    """Occupying default (45, 265) and (50, 155) must not break Mentor's one-tap TSF or Topsoil fixes."""
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert tools.set_geology_seed(w, seed_code="AU-EASY-101")["ok"]
    assert tools.set_blueprint_mode(w, enabled=True)["ok"]

    # Occupy BOTH default Mentor coordinates with student facilities!
    assert tools.propose_dump(w, x=45.0, y=265.0, width=80.0, length=70.0, lift_height=10.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_pit(w, x=50.0, y=155.0, width=70.0, length=60.0, depth=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_plant(w, x=360.0, y=280.0, width=65.0, length=45.0, route="cil", throughput_tpd=3000.0)["ok"]
    assert tools.confirm_build(w)["ok"]

    rev = tools.review_blueprint(w)
    tsf_f = next(f for f in rev["findings"] if f["id"] == "tsf_missing")
    ts_f = next(f for f in rev["findings"] if f["id"] == "missing_topsoil_pile")

    # Execute both one-tap fixes and confirm zero overlap & clean confirm_build!
    r_tsf = tools.TOOLS[tsf_f["fix_action"]["tool"]](w, **tsf_f["fix_action"]["args"])
    assert r_tsf["ok"], r_tsf
    assert tools.confirm_build(w)["ok"]

    r_ts = tools.TOOLS[ts_f["fix_action"]["tool"]](w, **ts_f["fix_action"]["args"])
    assert r_ts["ok"], r_ts
    assert tools.confirm_build(w)["ok"]


def test_v46_mentor_rule8_plant_route_match_positive_negative_and_blueprint_fix():
    """Rule 8 must flag incompatible deposit/route pairs and offer executable Blueprint removal."""
    # Positive 1: Copper deposit with Gold CIL plant in Blueprint Mode -> crit + remove_blueprint_task fix
    w_cu = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert tools.set_geology_seed(w_cu, seed_code="CU-EASY-42")["ok"]
    assert tools.set_blueprint_mode(w_cu, enabled=True)["ok"]
    assert tools.propose_plant(w_cu, x=350.0, y=280.0, width=65.0, length=45.0, route="cil", throughput_tpd=3000.0)["ok"]
    assert tools.confirm_build(w_cu)["ok"]

    rev_cu = tools.review_blueprint(w_cu)
    r8 = [f for f in rev_cu["findings"] if f["rule"] == "plant_route_match"]
    assert len(r8) == 1
    assert r8[0]["severity"] == "crit"
    assert r8[0]["fix_action"]["tool"] == "remove_blueprint_task"

    # Execute one-tap Blueprint removal fix -> plant removed & finding cleared!
    r_rm = tools.TOOLS[r8[0]["fix_action"]["tool"]](w_cu, **r8[0]["fix_action"]["args"])
    assert r_rm["ok"], r_rm
    assert len(w_cu.layout.plants) == 0
    assert "plant_route_match" not in {f["rule"] for f in tools.review_blueprint(w_cu)["findings"]}

    # Positive 2: Iron deposit with Heap Leach -> flagged
    w_fe = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert tools.set_geology_seed(w_fe, seed_code="FE-EASY-42")["ok"]
    assert tools.propose_plant(w_fe, x=350.0, y=280.0, width=65.0, length=45.0, route="heap_leach", throughput_tpd=4000.0)["ok"]
    assert tools.confirm_build(w_fe)["ok"]
    f_fe = [f for f in tools.review_blueprint(w_fe)["findings"] if f["rule"] == "plant_route_match"]
    assert len(f_fe) == 1
    assert f_fe[0]["fix_action"]["tool"] == "propose_plant"
    assert f_fe[0]["fix_action"]["args"]["route"] == "beneficiation"

    # Negative: Compatible routes across Gold/Copper/Iron -> zero plant_route_match findings
    for scode, route in (("AU-EASY-42", "cil"), ("CU-EASY-42", "flotation"), ("FE-EASY-42", "beneficiation")):
        w_ok = World(merged(load_config(), {"scenario": {"start": "bare"}}))
        assert tools.set_geology_seed(w_ok, seed_code=scode)["ok"]
        assert tools.propose_plant(w_ok, x=350.0, y=280.0, width=65.0, length=45.0, route=route, throughput_tpd=3000.0)["ok"]
        assert tools.confirm_build(w_ok)["ok"]
        assert "plant_route_match" not in {f["rule"] for f in tools.review_blueprint(w_ok)["findings"]}
