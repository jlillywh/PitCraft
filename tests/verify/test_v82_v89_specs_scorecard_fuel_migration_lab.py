"""Stages V82, V83, V85, V88 & V89:
- V82: Oversized-file refactor Pass 2 (TOOL_SPECS extracted into mine/tool_specs.py, -1,150 lines)
- V83: Interactive 3-Commodity Scenario Scorecard Modal UI wiring
- V85: Live per-truck diesel burn (L/h) & Scope 1 CO2e rate (kg/h) telemetry
- V88: Automated Save-Migration Compatibility Gate (legacy minimal v1 JSON -> latest engine)
- V89: Student Lab Worksheet Markdown Exporter (/api/export/student_lab.md)
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from django.test import Client

from mine import report, tools
from mine.config import load_config, merged
from mine.save import load_project, save_project
from mine.scenarios import load_starter_scenario
from mine.world import World

ROOT = Path(__file__).resolve().parents[2]


def test_v82_tool_specs_extracted_cleanly_and_reexported():
    from mine.tool_specs import TOOL_SPECS as direct_specs

    assert tools.TOOL_SPECS is direct_specs
    assert len(tools.TOOL_SPECS) >= 30
    tools_lines = len((ROOT / "mine" / "tools.py").read_text(encoding="utf-8").splitlines())
    assert tools_lines < 4950, f"Expected mine/tools.py < 4950 lines after V82 extraction, got {tools_lines}"


def test_v83_scenario_scorecard_modal_ui_and_tool_wiring():
    html = (ROOT / "web" / "templates" / "web" / "index.html").read_text(encoding="utf-8")
    js = (ROOT / "web" / "static" / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert 'id="menu-compare-scenarios"' in html
    assert 'id="scorecard-panel"' in html
    assert 'role="dialog"' in html
    assert "function openScenarioScorecard(" in js
    assert "callTool('compare_scenarios'" in js
    assert "compare_scenarios" in tools.TOOLS


def test_v85_live_truck_fuel_and_co2e_telemetry_scales_by_state():
    w = World(load_config())
    load_starter_scenario(w, "gold_heap_leach")
    w.sim.events.enabled = False
    w.sim.run_for(3600)
    poses = w.sim.truck_poses()
    assert len(poses) >= 3
    for p in poses:
        assert "fuel_l_h" in p and "co2_kg_h" in p
        assert p["fuel_l_h"] >= 0.0
        assert p["co2_kg_h"] == pytest.approx(round(p["fuel_l_h"] * 2.68, 1), abs=0.2)

    # Verify ramp_up burns strictly more diesel than queue or parked
    t0, t1, t2 = w.sim.trucks[0], w.sim.trucks[1], w.sim.trucks[2]
    t0.state = "ramp_up"
    t1.state = "queue"
    t2.state = "parked"
    by_id = {p["id"]: p for p in w.sim.truck_poses()}
    assert by_id[t0.id]["fuel_l_h"] > by_id[t1.id]["fuel_l_h"] > by_id[t2.id]["fuel_l_h"] == 0.0

    js = (ROOT / "web" / "static" / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert "Fuel / CO₂e" in js


def test_v88_legacy_save_migration_compatibility_gate(tmp_path):
    """Strip newer Phase 10-18A optional keys from a save file (simulating a legacy v1 save)
    and verify load_project restores cleanly with exact mass & water closure."""
    w = World(load_config())
    load_starter_scenario(w, "gold_heap_leach")
    w.sim.events.enabled = False
    w.sim.run_for(6 * 3600)
    save_project(w, "legacy_v1", saves_dir=tmp_path)

    save_path = tmp_path / "legacy_v1.json"
    raw = json.loads(save_path.read_text(encoding="utf-8"))
    # Strip newer optional keys to emulate older PitCraft save format
    sim_d = raw.get("sim", {})
    for key in (
        "blueprint",
        "events",
        "dispatch_mode",
        "optimal_pit_shell",
        "active_mission_id",
        "unlocked_missions",
        "mission_best_stars",
        "climate_profile",
        "active_storm",
        "availability_factor",
        "rehab_cost_usd",
        "topsoil_rehab_t",
    ):
        sim_d.pop(key, None)
    for d in raw.get("layout", {}).get("dumps", []):
        for k in ("rehab_frac", "rehab_area_m2", "rehab_topsoil_t", "lift_berm_m", "extension_rects"):
            d.pop(k, None)
    save_path.write_text(json.dumps(raw), encoding="utf-8")

    # Restore into a fresh world and advance 6 more hours -> zero errors, exact conservation!
    w2 = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    res = load_project(w2, "legacy_v1", saves_dir=tmp_path)
    assert res["name"] == "legacy_v1"
    w2.sim.events.enabled = False
    w2.sim.run_for(6 * 3600)

    mb = w2.sim.mass_balance()
    wb = w2.sim.water_balance()
    assert mb["dug_t"] > 5_000.0
    assert abs(mb["error_t"]) < 1e-4
    assert abs(wb["water_balance_error_m3"]) < 1e-2


def test_v89_student_lab_worksheet_markdown_and_http_endpoint():
    w = World(load_config())
    load_starter_scenario(w, "gold_heap_leach")
    w.sim.events.enabled = False
    w.sim.run_for(12 * 3600)

    md = report.build_student_lab_worksheet_md(w)
    assert "# PitCraft Mining Engineering Student Lab Worksheet" in md
    assert "AI Blueprint Mentor Grade" in md
    assert "Lab Reflection Prompts" in md
    assert "PASS" in md

    client = Client()
    resp = client.get("/api/export/student_lab.md")
    assert resp.status_code == 200
    assert "text/markdown" in resp["Content-Type"]
    assert "pitcraft_student_lab.md" in resp["Content-Disposition"]
    assert b"# PitCraft Mining Engineering Student Lab Worksheet" in resp.content

    html = (ROOT / "web" / "templates" / "web" / "index.html").read_text(encoding="utf-8")
    assert 'href="/api/export/student_lab.md"' in html
