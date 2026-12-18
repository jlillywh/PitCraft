"""Tests for Phase 7 Task 2: browser voice input, terrain selector, DEM original_b64, and JS syntax."""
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


def test_index_has_voice_and_terrain_selector(bare_client):
    c, _ = bare_client
    html = c.get("/").content.decode("utf-8")
    assert 'id="btn-voice"' in html
    assert 'id="sel-terrain"' in html
    assert 'value="sample"' in html

    css = APP_CSS.read_text(encoding="utf-8")
    assert "#btn-voice.listening" in css

    js = APP_JS.read_text(encoding="utf-8")
    for token in ("SpeechRecognition", "original_b64", "intersectObject(S.terrain", "dem sample"):
        assert token in js


def test_phase7_app_js_passes_node_check():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    proc = subprocess.run([node, "--input-type=module", "--check"], stdin=APP_JS.open("rb"), capture_output=True)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")


def test_http_dem_switch_and_state(bare_client):
    c, _ = bare_client
    r = c.post("/api/command", json.dumps({"text": "dem sample"}), content_type="application/json").json()
    assert r["reset"] is True
    state = c.get("/api/state").json()
    assert state["terrain"]["dem_path"] == "sample"
    assert "original_b64" in state["terrain"]
