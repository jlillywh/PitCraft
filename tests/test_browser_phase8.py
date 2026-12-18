"""Tests for Phase 8 Task 5: browser deposit presets, plant route selector, PAF dump UI, and ARD HUD."""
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


def test_index_has_phase8_deposit_route_and_paf_ard_controls(bare_client):
    c, _ = bare_client
    html = c.get("/").content.decode("utf-8")
    for elem in (
        "sel-deposit",
        "opt-plant-route",
        "sel-assign-paf",
        "s-cu-rec",
        "s-fe-rec",
        "s-ard-cost",
        "s-naf-waste",
        "s-paf-seg",
        "s-paf-unseg",
        "s-ard-acid",
        "s-lime",
        "s-ard-untreat",
        "chk-ard-treat",
    ):
        assert f'id="{elem}"' in html
    assert 'data-tool="paf_dump"' in html

    css = APP_CSS.read_text(encoding="utf-8")
    assert ".st-paf" in css


def test_phase8_app_js_passes_node_check():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    proc = subprocess.run([node, "--input-type=module", "--check"], stdin=APP_JS.open("rb"), capture_output=True)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")


def test_http_deposit_route_and_paf_dump_flow(bare_client):
    c, _ = bare_client
    r_dep = c.post("/api/command", json.dumps({"text": "deposit gold_copper"}), content_type="application/json").json()
    assert r_dep["reset"] is True
    assert "gold-copper" in r_dep["reply"].lower()

    for name, args in [
        ("propose_pit", {"cx": 180, "cy": 180, "width": 80, "length": 80, "depth": 35}),
        ("confirm_build", {}),
        ("propose_dump", {"x": 360, "y": 280, "width": 90, "length": 80}),
        ("confirm_build", {}),
        ("propose_stockpile", {"x": 360, "y": 60, "width": 80, "length": 80}),
        ("confirm_build", {}),
        ("propose_paf_dump", {"x": 360, "y": 165, "width": 80, "length": 80}),
        ("confirm_build", {}),
        ("propose_plant", {"x": 240, "y": 310, "width": 60, "length": 40, "route": "flotation"}),
        ("confirm_build", {}),
        ("propose_haul_road", {"points": [[225, 180], [300, 180], [355, 310]]}),
        ("confirm_build", {}),
        ("propose_haul_road", {"points": [[300, 180], [355, 100]]}),
        ("confirm_build", {}),
        ("propose_haul_road", {"points": [[300, 180], [355, 200]]}),
        ("confirm_build", {}),
        ("assign_excavator", {"pit_id": 1, "dump_id": 1, "stockpile_id": 2, "paf_dump_id": 3}),
    ]:
        r = c.post("/api/tool", json.dumps({"name": name, "args": args}), content_type="application/json").json()
        assert r["ok"] is True, r

    c.post("/api/command", json.dumps({"text": "advance 48 h"}), content_type="application/json")
    full = c.get("/api/state").json()
    assert full["stats"]["deposit"] == "gold_copper"
    assert full["layout"]["plants"][0]["route"] == "flotation"
    dumps_by_id = {d["id"]: d for d in full["layout"]["dumps"]}
    assert dumps_by_id[3]["waste_class"] == "paf"
    assert abs(full["stats"]["waste_split_error_t"]) < 1e-6
    assert abs(full["stats"]["acidity_balance_error_kg"]) < 1e-6
