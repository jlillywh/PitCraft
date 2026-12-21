"""Regression test for dev_inbox #7: HUD Day counter must update immediately on fast-forward."""
from __future__ import annotations

import json
import os
from pathlib import Path

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pitcraft.settings")
django.setup()

from django.test import Client

APP_JS = Path(__file__).resolve().parent.parent / "web" / "static" / "web" / "js" / "app.js"


def test_fast_forward_api_returns_updated_sim_time_s_immediately():
    client = Client()
    r0 = client.post("/api/command", data=json.dumps({"text": "reset"}), content_type="application/json")
    assert r0.status_code == 200
    assert r0.json()["sim_time_s"] == 0.0

    # Advance 30 days via /api/command (same path as Skip -> +30d)
    r1 = client.post("/api/command", data=json.dumps({"text": "advance 30 d"}), content_type="application/json")
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["sim_time_s"] >= 30 * 86400.0, f"Expected >= 30 days, got {d1}"

    # Advance another 2 days via /api/say
    r2 = client.post("/api/say", data=json.dumps({"text": "advance 2 d"}), content_type="application/json")
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["sim_time_s"] >= 32 * 86400.0, f"Expected >= 32 days, got {d2}"

    # Tick confirms consistent time
    rt = client.post("/api/tick", data=json.dumps({"real_dt": 0.0}), content_type="application/json")
    assert rt.status_code == 200
    assert rt.json()["time"] >= 32 * 86400.0


def test_app_js_syncs_clock_immediately_from_command_say_and_tool_responses():
    src = APP_JS.read_text(encoding="utf-8")
    assert "function syncClockFromResponse(r)" in src
    assert src.count("syncClockFromResponse(r);") >= 3
