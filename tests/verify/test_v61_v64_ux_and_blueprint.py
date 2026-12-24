"""Stages V61–V64: Blueprint Plan Compare (A vs B), Click-to-Focus Advisor Alerts,
Mobile Touch-Gesture Polish, and Road & Water-Pipe Reroute Inspector UI."""
from __future__ import annotations

from pathlib import Path

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.save import load_project, save_project
from mine.world import World

ROOT = Path(__file__).resolve().parents[2]


def _bare_world() -> World:
    return World(merged(load_config(), {"scenario": {"start": "bare"}}))


def test_v61_blueprint_side_by_side_plan_compare_and_save_roundtrip(tmp_path):
    w = _bare_world()
    tools.set_blueprint_mode(w, enabled=True)

    # Plan A: compact pit + dump + road
    assert tools.propose_pit(w, x=155, y=150, width=90, length=80, depth=20)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=320, y=150, width=85, length=80, lift_height=10)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, points=[[250, 190], [315, 190]])["ok"]
    assert tools.confirm_build(w)["ok"]

    # Before saving Plan A, compare reports has_plan_a=False
    c0 = tools.compare_blueprint_plans(w)
    assert c0["ok"] is True
    assert c0["has_plan_a"] is False
    assert c0["plan_b"]["total_capex_usd"] > 0

    # Snapshot Plan A
    snap_a = tools.snapshot_blueprint_plan(w, name="Starter Plan A")
    assert snap_a["ok"] is True
    pa = snap_a["plan_a"]
    assert pa["name"] == "Starter Plan A"
    assert pa["total_capex_usd"] > 0
    assert pa["remaining_hours"] > 0
    assert pa["est_strip_ratio"] is not None
    assert pa["mentor_grade"] in ("A+", "A", "B", "C", "D")

    # Modify draft -> Plan B (add ore stockpile, plant, TSF, water pond)
    assert tools.propose_stockpile(w, x=320, y=50, width=75, length=75, lift_height=10)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_plant(w, x=175, y=275, width=65, length=45, route="cil")["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_tsf(w, x=50, y=265, width=100, length=80, dam_height_m=14)["ok"]
    assert tools.confirm_build(w)["ok"]

    cmp_res = tools.compare_blueprint_plans(w)
    assert cmp_res["ok"] is True
    assert cmp_res["has_plan_a"] is True
    assert cmp_res["deltas"]["capex_delta_usd"] > 0
    assert cmp_res["deltas"]["hours_delta"] > 0
    assert cmp_res["deltas"]["tasks_delta"] >= 3
    assert isinstance(cmp_res["recommendation"], str) and len(cmp_res["recommendation"]) > 10

    # Plan A survives save/load round-trip
    save_project(w, "v61_plan_cmp", saves_dir=tmp_path)
    w2 = _bare_world()
    load_project(w2, "v61_plan_cmp", saves_dir=tmp_path)
    assert w2.sim.blueprint.saved_plan_a is not None
    assert w2.sim.blueprint.saved_plan_a["name"] == "Starter Plan A"
    assert w2.sim.blueprint.saved_plan_a["total_capex_usd"] == pytest.approx(pa["total_capex_usd"])


def test_v62_feedback_alerts_include_structured_focus_targets_and_ui_wiring():
    w = _bare_world()
    assert tools.propose_pit(w, x=155, y=150, width=90, length=80, depth=20)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=320, y=150, width=65, length=65, lift_height=8)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, points=[[250, 190], [315, 190]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=1)["ok"]
    # Fill dump past 85% to trigger high-capacity alert with structured focus target
    d1 = w.layout.dumps[1]
    d1.place(d1.design_capacity_m3 * 0.90, tonnes=d1.design_capacity_m3 * 0.90 * 2.0)

    alerts = w.sim.feedback_alerts()
    dump_alerts = [a for a in alerts if a["id"] == "dump_high_1"]
    assert len(dump_alerts) == 1
    assert dump_alerts[0]["focus"] == {"type": "dump", "id": 1}

    # Verify click-to-focus & keyboard accessibility wiring in app.js
    js = (ROOT / "web" / "static" / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert "function focusFeedbackAlert(" in js
    assert 'data-alert-idx="${idx}"' in js
    assert "glideCameraTo(" in js
    assert "focusAlert(idx = 0)" in js


def test_v63_mobile_touch_gestures_and_accidental_tap_guard():
    js = (ROOT / "web" / "static" / "web" / "js" / "app.js").read_text(encoding="utf-8")
    css = (ROOT / "web" / "static" / "web" / "css" / "app.css").read_text(encoding="utf-8")
    assert "THREE.TOUCH.DOLLY_PAN" in js
    assert "touchAction = 'none'" in js
    assert "touch-action: none" in css
    assert "_multiTouchActive" in js
    assert "_longPressTimer" in js
    assert "pointercancel" in js


def test_v64_road_and_water_pipe_reroute_inspector_contract_and_layout_ids():
    w = _bare_world()
    assert tools.propose_pit(w, x=155, y=150, width=90, length=80, depth=20)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=320, y=150, width=85, length=80, lift_height=10)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, points=[[250, 190], [315, 190]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_water_pond(w, x=155, y=50, width=60, length=45, kind="contact_pond", depth_m=5)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_water_pipe(w, points=[[200, 150], [185, 95]], capacity_m3_day=3000)["ok"]
    assert tools.confirm_build(w)["ok"]

    snap = w.sim.snapshot()
    road_items = snap["layout"]["road_items"]
    assert len(road_items) == 1
    assert road_items[0]["id"] == 1
    assert road_items[0]["length_m"] == pytest.approx(65.0, abs=0.5)
    assert len(road_items[0]["points"]) == 2

    # Stage 5 reroute via tools works cleanly for both haul road and water pipe
    rr = tools.reroute_haul_road(w, road_id=1, points=[[250, 190], [282, 205], [315, 190]], staged_blueprint=True)
    assert rr["ok"] is True and rr["staged"] is True
    rp = tools.reroute_water_pipe(w, pipe_id=1, points=[[200, 150], [210, 122], [185, 95]], staged_blueprint=True)
    assert rp["ok"] is True and rp["staged"] is True

    # Verify Inspector UI wiring in app.js & index.html
    js = (ROOT / "web" / "static" / "web" / "js" / "app.js").read_text(encoding="utf-8")
    html = (ROOT / "web" / "templates" / "web" / "index.html").read_text(encoding="utf-8")
    assert "btn-ed-road-reroute" in js
    assert "btn-ed-pipe-reroute" in js
    assert "'reroute_road'" in js and "'reroute_water_pipe'" in js
    assert "layout.road_items" in js
    assert 'id="btn-bp-compare"' in html
    assert 'id="bp-compare-panel"' in html
