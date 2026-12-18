"""Tests for Phase 3 Task 4: browser UI controls, blasting diffs, ramp/blasting HUD states, and stepped walls."""
import base64
import json
import shutil
import subprocess
from pathlib import Path

import django
import numpy as np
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

    bare_cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    world = World(bare_cfg)
    monkeypatch.setattr(mw, "_world", world)
    return Client(enforce_csrf_checks=False), world


def _build_assigned_pit(client):
    """Build a stepped pit, waste dump, and road via HTTP and assign the excavator."""
    client.post("/api/click", json.dumps({"x": 120, "y": 200}), content_type="application/json")
    client.post("/api/command", json.dumps({"text": "pit here 100 80 15"}), content_type="application/json")
    client.post("/api/command", json.dumps({"text": "confirm"}), content_type="application/json")

    client.post("/api/click", json.dumps({"x": 380, "y": 200}), content_type="application/json")
    client.post("/api/command", json.dumps({"text": "dump here 120 100"}), content_type="application/json")
    client.post("/api/command", json.dumps({"text": "confirm"}), content_type="application/json")

    client.post("/api/clicks/clear", json.dumps({}), content_type="application/json")
    for x, y in [(175, 200), (245, 250), (315, 200)]:
        client.post("/api/click", json.dumps({"x": x, "y": y}), content_type="application/json")
    client.post("/api/command", json.dumps({"text": "road"}), content_type="application/json")
    client.post("/api/command", json.dumps({"text": "confirm"}), content_type="application/json")

    r = client.post("/api/command", json.dumps({"text": "assign 1 1"}), content_type="application/json")
    assert r.status_code == 200
    assert "assigned" in r.json()["reply"].lower()


def test_index_has_phase3_controls_and_stats(bare_client):
    c, _ = bare_client
    resp = c.get("/")
    assert resp.status_code == 200
    html = resp.content.decode("utf-8")

    # Top bar: Blast button and Auto-blast checkbox
    assert 'id="btn-blast"' in html
    assert 'id="chk-autoblast"' in html
    assert "Auto-blast" in html

    # Stats panel: blasted bank/loose inventory and explosives
    assert 'id="s-blasted-bank"' in html
    assert 'id="s-blasted-loose"' in html
    assert 'id="s-explosives"' in html


def test_css_and_js_cover_phase3_states_and_rubble():
    css = APP_CSS.read_text(encoding="utf-8")
    for cls in (".st-ramp_down", ".st-ramp_up", ".st-waiting_for_blast"):
        assert cls in css

    js = APP_JS.read_text(encoding="utf-8")
    assert "BLASTED" in js
    assert "terrain_diff" in js
    assert "diff.blasted" in js
    assert "diff.unblasted" in js
    assert "batter_angle_deg" in js
    assert "berm_width_m" in js
    assert "btn-blast" in js
    assert "chk-autoblast" in js
    assert "autoblast on" in js and "autoblast off" in js


def test_app_js_passes_node_module_syntax_check():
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


def test_http_blast_autoblast_diffs_and_pit_metadata(bare_client):
    c, _ = bare_client
    _build_assigned_pit(c)

    # Full state exposes batter/berm for pit labels and empty blasted list initially.
    full = c.get("/api/state").json()
    pit = full["layout"]["pits"][0]
    assert pit["batter_angle_deg"] == pytest.approx(70.0)
    assert pit["berm_width_m"] == pytest.approx(4.0)
    assert pit["ramp"] is True
    assert full["terrain"]["blasted"] == []
    assert full["stats"]["auto_blast"] is True

    # Toggle autoblast off via command (as the checkbox does).
    r_off = c.post("/api/command", json.dumps({"text": "autoblast off"}), content_type="application/json").json()
    assert "disabled" in r_off["reply"].lower()
    tick0 = c.post("/api/tick", json.dumps({"real_dt": 0.0}), content_type="application/json").json()
    assert tick0["stats"]["auto_blast"] is False

    # Start and advance slightly: excavator enters waiting_for_blast, trucks drive ramp_down / queue.
    c.post("/api/command", json.dumps({"text": "advance 30 s"}), content_type="application/json")
    tick_wait = c.post("/api/tick", json.dumps({"real_dt": 0.0}), content_type="application/json").json()
    assert tick_wait["excavator"]["state"] == "waiting_for_blast"
    assert tick_wait["stats"]["blasted_in_place_m3"] == 0.0
    assert tick_wait["stats"]["explosives_kg"] == 0.0

    # Click Blast button (runs `blast`): terrain_diff reports blasted cells even with no height change.
    r_blast = c.post("/api/command", json.dumps({"text": "blast"}), content_type="application/json").json()
    assert "blasted" in r_blast["reply"].lower()
    tick_blasted = c.post("/api/tick", json.dumps({"real_dt": 0.0}), content_type="application/json").json()
    assert tick_blasted["terrain_diff"]["idx"] == []
    assert len(tick_blasted["terrain_diff"]["blasted"]) > 0
    assert tick_blasted["stats"]["blasted_in_place_m3"] > 0.0
    assert tick_blasted["stats"]["blasted_in_place_loose_m3"] == pytest.approx(
        tick_blasted["stats"]["blasted_in_place_m3"] * 1.30, rel=1e-3
    )
    assert tick_blasted["stats"]["explosives_kg"] > 0.0

    # Full state reload also includes currently blasted cells.
    reloaded = c.get("/api/state").json()
    assert len(reloaded["terrain"]["blasted"]) == len(tick_blasted["terrain_diff"]["blasted"])

    # Toggle autoblast back on and advance; blasted cells get dug and unblasted.
    r_on = c.post("/api/command", json.dumps({"text": "autoblast on"}), content_type="application/json").json()
    assert "enabled" in r_on["reply"].lower()
    c.post("/api/command", json.dumps({"text": "advance 10 min"}), content_type="application/json")
    tick_dug = c.post("/api/tick", json.dumps({"real_dt": 0.0}), content_type="application/json").json()
    assert len(tick_dug["terrain_diff"]["idx"]) > 0
    assert len(tick_dug["terrain_diff"]["unblasted"]) > 0
    assert tick_dug["stats"]["auto_blast"] is True


def test_stepped_walls_visible_in_full_state_after_two_benches(bare_client):
    c, world = bare_client
    _build_assigned_pit(c)

    # Advance long enough to mine through benches 0 and 1 (bench 0 ~40k m3, bench 1 ~30k m3 -> ~190k t ~100+ h).
    c.post("/api/command", json.dumps({"text": "advance 140 h"}), content_type="application/json")

    full = c.get("/api/state").json()
    t = full["terrain"]
    heights = np.frombuffer(base64.b64decode(t["heights_b64"]), dtype="<f4").reshape(t["ny"], t["nx"])

    # Pit rect is [70, 160, 100, 80] (x in 70..170, y in 160..240), ground z = 100, bench = 5 m, setback ~5.82 m.
    # Cross-section along y = 200 (row j = 200):
    # outside (x=65) -> 100 m; bench 0 berm (x=72) -> 95 m; bench 1 berm (x=78) -> 90 m; bench 2 floor (x=120) <= 90 m.
    row = heights[200, :]
    assert float(row[65]) == pytest.approx(100.0)
    assert float(row[72]) == pytest.approx(95.0)
    assert float(row[78]) == pytest.approx(90.0)
    assert float(row[120]) <= 90.0
    assert world.sim.pit.bench >= 2 or world.sim.pit.complete


def test_ramp_states_appear_in_tick_fleet(bare_client):
    c, world = bare_client
    _build_assigned_pit(c)

    # Advance into bench 1 so ramp legs are long enough to observe both ramp_down and ramp_up.
    c.post("/api/command", json.dumps({"text": "advance 60 h"}), content_type="application/json")
    seen_states = set()
    for _ in range(120):
        world.advance(5.0)
        tick = c.post("/api/tick", json.dumps({"real_dt": 0.0}), content_type="application/json").json()
        for tr in tick["trucks"]:
            seen_states.add(tr["state"])
        if {"ramp_down", "ramp_up"}.issubset(seen_states):
            break

    assert "ramp_down" in seen_states
    assert "ramp_up" in seen_states
