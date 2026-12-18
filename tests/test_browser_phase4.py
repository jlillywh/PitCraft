"""Tests for Phase 4 Task 4: browser drillhole/stockpile/geology UI controls and HTTP state."""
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
APP_CSS = ROOT / "web" / "static" / "web" / "css" / "app.css"


@pytest.fixture
def bare_client(monkeypatch):
    django.setup()
    from django.test import Client

    world = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    monkeypatch.setattr(mw, "_world", world)
    return Client(enforce_csrf_checks=False), world


def test_index_has_phase4_controls_and_geology_stats(bare_client):
    c, _ = bare_client
    resp = c.get("/")
    assert resp.status_code == 200
    html = resp.content.decode("utf-8")

    assert 'id="btn-drill"' in html
    assert 'id="chk-drillholes"' in html
    for elem_id in (
        "s-cutoff",
        "s-ore-dumped",
        "s-waste-dumped",
        "s-strip",
        "s-ore-grade",
        "s-gold-oz",
        "s-gold-err",
    ):
        assert f'id="{elem_id}"' in html


def test_css_and_js_cover_phase4_drillholes_stockpile_and_ore():
    css = APP_CSS.read_text(encoding="utf-8")
    for cls in (".st-ore", ".label-dh", ".label-ore", "#btn-drill"):
        assert cls in css

    js = APP_JS.read_text(encoding="utf-8")
    for token in ("drillholes", "Ore stockpile", "ORE_PILE", "ORE_LOAD", "btn-drill", "s-gold-oz", "stockpile"):
        assert token in js


def test_app_js_passes_node_module_syntax_check_phase4():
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


def test_http_drill_stockpile_and_ore_routing_state(bare_client):
    c, world = bare_client
    z1 = world.sim.block_model.zones[0]
    cx = min(max(round(z1.cx), 80.0), 220.0)
    cy = min(max(round(z1.cy), 80.0), 320.0)

    # Drill at the ore zone centre (as the Drill button does)
    c.post("/api/click", json.dumps({"x": cx, "y": cy}), content_type="application/json")
    r_drill = c.post("/api/command", json.dumps({"text": "drill"}), content_type="application/json").json()
    assert "DH1" in r_drill["reply"]

    # Build pit over Zone 1, waste dump 1, ore stockpile 2, and connecting roads
    c.post("/api/command", json.dumps({"text": "pit here 80 80 25"}), content_type="application/json")
    c.post("/api/command", json.dumps({"text": "confirm"}), content_type="application/json")

    c.post("/api/click", json.dumps({"x": 400, "y": 290}), content_type="application/json")
    c.post("/api/command", json.dumps({"text": "dump here 100 100"}), content_type="application/json")
    c.post("/api/command", json.dumps({"text": "confirm"}), content_type="application/json")

    c.post("/api/click", json.dumps({"x": 390, "y": 100}), content_type="application/json")
    r_sp = c.post("/api/command", json.dumps({"text": "stockpile here 80 80"}), content_type="application/json").json()
    assert "proposed ore stockpile" in r_sp["reply"].lower()
    tick_pending = c.post("/api/tick", json.dumps({"real_dt": 0.0}), content_type="application/json").json()
    assert tick_pending["pending"]["type"] == "stockpile"
    c.post("/api/command", json.dumps({"text": "confirm"}), content_type="application/json")

    rim_x = cx + 45.0
    branch_x = max(rim_x + 40.0, 290.0)
    c.post("/api/clicks/clear", json.dumps({}), content_type="application/json")
    for x, y in [(rim_x, cy), (branch_x, cy), (345.0, 290.0)]:
        c.post("/api/click", json.dumps({"x": x, "y": y}), content_type="application/json")
    c.post("/api/command", json.dumps({"text": "road"}), content_type="application/json")
    c.post("/api/command", json.dumps({"text": "confirm"}), content_type="application/json")

    c.post("/api/clicks/clear", json.dumps({}), content_type="application/json")
    for x, y in [(branch_x, cy), (345.0, 100.0)]:
        c.post("/api/click", json.dumps({"x": x, "y": y}), content_type="application/json")
    c.post("/api/command", json.dumps({"text": "road"}), content_type="application/json")
    c.post("/api/command", json.dumps({"text": "confirm"}), content_type="application/json")

    r_assign = c.post("/api/command", json.dumps({"text": "assign 1 1 2"}), content_type="application/json").json()
    assert "ore stockpile 2" in r_assign["reply"].lower()

    # Advance through several benches so both ore and waste are mined
    c.post("/api/command", json.dumps({"text": "advance 48 h"}), content_type="application/json")
    full = c.get("/api/state").json()

    assert len(full["layout"]["drillholes"]) == 1
    dumps_by_id = {d["id"]: d for d in full["layout"]["dumps"]}
    assert dumps_by_id[1]["kind"] == "waste"
    assert dumps_by_id[2]["kind"] == "ore"
    assert dumps_by_id[2]["tonnes"] > 0.0
    assert dumps_by_id[2]["grade_gt"] >= full["stats"]["cutoff_grade_gt"]

    stats = full["stats"]
    assert stats["ore_dumped_t"] > 0.0
    assert stats["ore_gold_oz"] > 0.0
    assert abs(stats["gold_balance_error_g"]) < 1e-6
    assert abs(stats["mass_balance_error_t"]) < 1e-6
    for tr in full["trucks"]:
        assert tr["material"] in ("ore", "waste")
