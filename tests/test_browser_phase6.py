"""Tests for Phase 6 Task 2: browser TSF 3D/HUD elements and HTTP water/tailings flow."""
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


def test_index_has_tsf_toolbar_and_water_hud(bare_client):
    c, _ = bare_client
    html = c.get("/").content.decode("utf-8")
    assert 'data-tool="tsf"' in html
    assert 'id="chk-dewater"' in html
    for elem in ("s-tsf-solids", "s-tsf-pond", "s-tsf-fb", "s-reclaim", "s-makeup", "s-pit-water", "s-river", "s-w-err"):
        assert f'id="{elem}"' in html


def test_phase6_app_js_passes_node_check():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    proc = subprocess.run([node, "--input-type=module", "--check"], stdin=APP_JS.open("rb"), capture_output=True)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")


def test_http_tsf_build_and_water_balance_state(bare_client):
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
    assert len(full["layout"]["tsfs"]) == 1
    tsf = full["layout"]["tsfs"][0]
    assert tsf["solids_t"] > 0.0
    assert tsf["pond_volume_m3"] > 0.0
    assert tsf["freeboard_m"] > 0.0
    assert abs(full["stats"]["water_balance_error_m3"]) < 1e-6
    assert abs(full["stats"]["solids_balance_error_t"]) < 1e-6
