"""Tests for Phase 5 Task 2: browser processing plant 3D/HUD elements and HTTP economics flow."""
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


def test_index_has_plant_toolbar_and_economics_hud(bare_client):
    c, _ = bare_client
    html = c.get("/").content.decode("utf-8")
    assert 'data-tool="plant"' in html
    for elem in ("s-plant-state", "s-milled", "s-poured-oz", "s-revenue", "s-opex", "s-cashflow", "s-cpo"):
        assert f'id="{elem}"' in html


def test_phase5_app_js_passes_node_check():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    proc = subprocess.run([node, "--input-type=module", "--check"], stdin=APP_JS.open("rb"), capture_output=True)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")


def test_http_plant_build_and_live_economics(bare_client):
    c, _ = bare_client
    for name, args in [
        ("propose_pit", {"cx": 180, "cy": 180, "width": 90, "length": 90, "depth": 25}),
        ("confirm_build", {}),
        ("propose_dump", {"x": 360, "y": 250, "width": 100, "length": 100}),
        ("confirm_build", {}),
        ("propose_stockpile", {"x": 360, "y": 70, "width": 80, "length": 80}),
        ("confirm_build", {}),
        ("propose_plant", {"x": 250, "y": 310, "width": 60, "length": 40}),
        ("confirm_build", {}),
        ("propose_tsf", {"x": 20, "y": 270, "width": 100, "length": 80, "dam_height_m": 15}),
        ("confirm_build", {}),
        ("propose_conveyor", {}),
        ("confirm_build", {}),
        ("propose_pipeline", {}),
        ("confirm_build", {}),
        ("propose_haul_road", {"points": [[230, 180], [300, 180], [355, 300]]}),
        ("confirm_build", {}),
        ("propose_haul_road", {"points": [[300, 180], [355, 110]]}),
        ("confirm_build", {}),
        ("assign_excavator", {"pit_id": 1, "dump_id": 1, "stockpile_id": 2}),
    ]:
        r = c.post("/api/tool", json.dumps({"name": name, "args": args}), content_type="application/json").json()
        assert r["ok"] is True, r

    c.post("/api/command", json.dumps({"text": "advance 48 h"}), content_type="application/json")
    full = c.get("/api/state").json()
    assert len(full["layout"]["plants"]) == 1
    assert full["stats"]["ore_processed_t"] > 0.0
    assert full["stats"]["gold_recovered_oz"] > 0.0
    assert full["stats"]["revenue_usd"] > 0.0
    assert full["stats"]["total_cost_usd"] > 0.0
    assert abs(full["stats"]["gold_balance_error_g"]) < 1e-6
