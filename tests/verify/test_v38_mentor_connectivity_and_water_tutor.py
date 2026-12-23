"""Stage V38 — Blueprint Mentor Flow-Connectivity Rule 7 & Cause-and-Effect Water Overflow Tutor."""
from __future__ import annotations

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.world import World


def _stage(w: World, tool_name: str, **kwargs) -> dict:
    r1 = tools.TOOLS[tool_name](w, **kwargs)
    assert r1["ok"], f"{tool_name} propose failed: {r1}"
    r2 = tools.confirm_build(w)
    assert r2["ok"], f"{tool_name} confirm failed: {r2}"
    return r2


def test_v38_mentor_rule7_flow_connectivity_positive_and_negative_with_one_tap_fixes():
    """Mentor Rule 7 detects missing haul roads, ore conveyor, and slurry pipeline in Blueprint Mode
    and provides executable one-tap fixes that clear each finding."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.set_geology_seed(w, seed_code="AU-EASY-101")["ok"]
    assert tools.set_blueprint_mode(w, enabled=True)["ok"]

    # Stage Pit + Waste Dump + Ore Stockpile + CIL Plant + TSF WITHOUT roads, conveyor, or pipeline
    _stage(w, "propose_pit", x=155, y=150, width=80, length=70, depth=20)
    _stage(w, "propose_dump", x=335, y=245, width=80, length=70, lift_height=10)
    _stage(w, "propose_stockpile", x=335, y=135, width=75, length=70, lift_height=10)
    _stage(w, "propose_plant", x=190, y=285, width=65, length=45, route="cil", throughput_tpd=4000)
    _stage(w, "propose_tsf", x=45, y=260, width=105, length=85, dam_height_m=15)

    rev1 = tools.review_blueprint(w)
    fc1 = [f for f in rev1["findings"] if f["rule"] == "flow_connectivity"]
    ids1 = {f["id"] for f in fc1}
    assert "missing_haul_roads" in ids1
    assert "missing_conveyor_1" in ids1
    assert "missing_pipeline_1" in ids1

    # Execute ALL 3 one-tap flow_connectivity fixes in Blueprint Mode!
    for fid in ("missing_haul_roads", "missing_conveyor_1", "missing_pipeline_1"):
        finding = next(f for f in fc1 if f["id"] == fid)
        fn = tools.TOOLS[finding["fix_action"]["tool"]]
        r_prop = fn(w, **finding["fix_action"]["args"])
        assert r_prop["ok"], f"One-tap fix {fid} propose failed: {r_prop}"
        r_conf = tools.confirm_build(w)
        assert r_conf["ok"] and r_conf.get("planned") is True, f"One-tap fix {fid} confirm failed: {r_conf}"

    # Re-check Mentor -> ALL flow_connectivity warnings are gone, and still $0 CAPEX before approval!
    rev2 = tools.review_blueprint(w)
    fc2 = [f for f in rev2["findings"] if f["rule"] == "flow_connectivity"]
    assert fc2 == [], f"Expected zero flow_connectivity warnings after fixes, got {fc2}"
    assert w.sim.economics()["capex_usd"] == pytest.approx(0.0, abs=1e-6)


def test_v38_water_tutor_diagnoses_pond_overflow_with_real_fluxes_and_fixes():
    """Asking the Engineering Tutor about pond overflow/water quotes real rainfall/runoff vs evap & fixes."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    _stage(w, "propose_pit", x=155, y=150, width=90, length=80, depth=20)
    _stage(w, "propose_dump", x=320, y=240, width=95, length=85, lift_height=10)
    # Small contact pond that will fill and overflow during a heavy monsoon storm
    _stage(w, "propose_water_pond", x=210, y=45, width=20, length=20, kind="contact_pond", depth_m=1.5)

    # Dry baseline -> healthy water balance message (no overflow diagnosis)
    res_dry = tools.engineering_tutor(w, topic="water")
    assert res_dry["ok"] is True
    assert "Pond Overflow" not in res_dry["message"]
    assert "Water balance error: 0.000 m³" in res_dry["message"]

    # Switch to monsoon climate + trigger 240 mm storm + advance 5 days -> pond fills & overflows!
    assert tools.set_climate(w, zero_discharge=False)["ok"]
    assert tools.set_climate_profile(w, profile="monsoon_tropical")["ok"]
    assert tools.trigger_storm_event(w, depth_mm=240.0, duration_hours=24.0)["ok"]
    w.advance(5 * 24 * 3600)

    wb = w.sim.water_balance()
    wp = w.layout.water_ponds[1]
    assert wp.fill_pct >= 85.0 or wb["river_discharge_m3"] > 0.1

    res_ov = tools.engineering_tutor(w, topic="overflow")
    assert res_ov["ok"] is True
    msg = res_ov["message"]
    assert "Overflow" in msg
    assert "Why it happened:" in msg
    assert "Diversion Channel" in msg
    assert "Evaporation Pond" in msg
    assert "Water balance error: 0.000 m³" in msg
    assert w.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)
