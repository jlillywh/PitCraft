"""Tests for Phase 4b: structured /api/tool endpoint and graphical map toolbar."""
import json
import shutil
import subprocess
from pathlib import Path

import django
import pytest

import mine.world as mw
from mine.config import load_config, merged
from mine.world import World

ROOT = Path(__file__).resolve().parent.parent
APP_JS = ROOT / "web" / "static" / "web" / "js" / "app.js"


@pytest.fixture
def bare_client(monkeypatch):
    django.setup()
    from django.test import Client

    world = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    monkeypatch.setattr(mw, "_world", world)
    return Client(enforce_csrf_checks=False), world


def test_api_tool_rejects_bad_requests(bare_client):
    c, _ = bare_client
    assert c.get("/api/tool").status_code == 405
    for payload in [
        "not json",
        "[]",
        json.dumps({"name": "no_such_tool", "args": {}}),
        json.dumps({"name": "drill", "args": [10, 20]}),
        json.dumps({"name": "drill", "args": {"unexpected": 1}}),
    ]:
        r = c.post("/api/tool", payload, content_type="application/json")
        assert r.status_code == 400


def test_api_tool_executes_build_drill_blast_and_assign_without_touching_clicks(bare_client):
    c, world = bare_client
    world.add_click(10.0, 10.0)

    # Drill via /api/tool
    r = c.post(
        "/api/tool",
        json.dumps({"name": "drill", "args": {"x": 180, "y": 180, "depth_m": 50}}),
        content_type="application/json",
    )
    assert r.status_code == 200
    data = r.json()
    assert data["ok"] is True
    assert "DH1" in data["reply"]
    assert world.clicks == [[10.0, 10.0]]  # clicks untouched

    # Drill grid via /api/tool
    r = c.post(
        "/api/tool",
        json.dumps({"name": "drill_grid", "args": {"x": 140, "y": 140, "width": 80, "length": 80, "spacing_m": 40}}),
        content_type="application/json",
    ).json()
    assert r["ok"] is True
    assert r["result"]["count"] == 9

    # Propose and confirm pit, waste dump, ore stockpile, and roads via /api/tool
    for name, args in [
        ("propose_pit", {"x": 135, "y": 135, "width": 90, "length": 90, "depth": 20}),
        ("confirm_build", {}),
        ("propose_dump", {"x": 360, "y": 240, "width": 100, "length": 100}),
        ("confirm_build", {}),
        ("propose_stockpile", {"x": 360, "y": 60, "width": 80, "length": 80}),
        ("confirm_build", {}),
        ("propose_haul_road", {"points": [[230, 180], [300, 180], [355, 290]]}),
        ("confirm_build", {}),
        ("propose_haul_road", {"points": [[300, 180], [355, 100]]}),
        ("confirm_build", {}),
    ]:
        resp = c.post("/api/tool", json.dumps({"name": name, "args": args}), content_type="application/json").json()
        assert resp["ok"] is True, resp

    # Blast strip via /api/tool
    rb = c.post(
        "/api/tool",
        json.dumps({"name": "blast_strip", "args": {"pit_id": 1, "x": 140, "y": 140, "width": 40, "length": 40}}),
        content_type="application/json",
    ).json()
    assert rb["ok"] is True
    assert rb["result"]["blasted_bank_m3"] > 0

    # Set cutoff and assign excavator with ore stockpile via /api/tool
    rc = c.post("/api/tool", json.dumps({"name": "set_cutoff", "args": {"grade_gt": 1.0}}), content_type="application/json").json()
    assert rc["ok"] is True
    assert world.sim.cutoff_grade_gt == pytest.approx(1.0)

    ra = c.post(
        "/api/tool",
        json.dumps({"name": "assign_excavator", "args": {"pit_id": 1, "dump_id": 1, "stockpile_id": 2}}),
        content_type="application/json",
    ).json()
    assert ra["ok"] is True
    assert world.sim.active_stockpile_id == 2
    assert world.clicks == [[10.0, 10.0]]


def test_index_renders_graphical_toolbar_and_options(bare_client):
    c, _ = bare_client
    html = c.get("/").content.decode("utf-8")
    assert 'id="toolbar"' in html
    assert 'id="tool-options"' in html
    for tool in ("orbit", "drill", "drill_grid", "pit", "dump", "stockpile", "road", "blast_strip", "assign"):
        assert f'data-tool="{tool}"' in html
    for elem in ("sel-assign-pit", "sel-assign-dump", "sel-assign-stockpile", "btn-assign-go", "btn-cutoff-set"):
        assert f'id="{elem}"' in html
    for panel in ("toolbar", "tool-options", "stats", "console", "corelog-panel", "subsurface-panel"):
        assert f'data-collapse="{panel}"' in html
    assert 'class="stats-sec"' in html

    # Standard top menu bar, quick-action bar, and strict separation of drawing vs operations
    assert 'role="menubar"' in html
    for menu_id in ("menu-file", "menu-view", "menu-explore", "menu-ops", "menu-sim"):
        assert f'id="{menu_id}"' in html
    assert 'class="actionbar"' in html
    assert 'id="active-mode"' in html

    # Drawing toolbar (#toolbar) contains physical components + Orbit only (no Drill/Blast/Assign actions)
    tb_start = html.index('<aside id="toolbar"')
    tb_end = html.index('</aside>', tb_start)
    tb_html = html[tb_start:tb_end]
    for draw_tool in ("orbit", "pit", "topsoil", "dump", "paf_dump", "stockpile", "plant", "tsf", "road", "conveyor", "pipeline", "water_pond"):
        assert f'data-tool="{draw_tool}"' in tb_html
    for action_tool in ("drill", "drill_grid", "blast_strip", "assign"):
        assert f'data-tool="{action_tool}"' not in tb_html


def test_toolbar_app_js_passes_node_syntax_check():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    proc = subprocess.run(
        [node, "--input-type=module", "--check"],
        stdin=APP_JS.open("rb"),
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
