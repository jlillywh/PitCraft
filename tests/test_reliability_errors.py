"""Automated reliability tests (Quality Gap #3 — WEB_APP_STANDARDS.md)."""
from __future__ import annotations

import json
import os
from pathlib import Path

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pitcraft.settings")
django.setup()

from django.test import Client

APP_JS = Path(__file__).resolve().parent.parent / "web" / "static" / "web" / "js" / "app.js"
PILLAR4 = Path(__file__).resolve().parent.parent / "scripts" / "pillar4_gui_audit.mjs"


def test_api_errors_never_leak_python_tracebacks():
    client = Client()
    for ep, body in (
        ("/api/tool", {"name": "nonexistent_tool_xyz", "args": {}}),
        ("/api/command", "not-json"),
        ("/api/tick", {"real_dt": "not-a-number"}),
        ("/api/load", {"name": "does_not_exist_12345"}),
    ):
        payload = body if isinstance(body, str) else json.dumps(body)
        resp = client.post(ep, data=payload, content_type="application/json")
        assert resp.status_code == 400
        text = resp.content.decode("utf-8", errors="ignore")
        assert "Traceback (most recent call last)" not in text
        assert len(text.strip()) > 0


def test_client_fetch_produces_human_errors_and_e2e_tracks_unhandled_rejections():
    src = APP_JS.read_text(encoding="utf-8")
    assert "Unable to reach PitCraft server" in src
    assert "Session/CSRF token expired" in src
    p4 = PILLAR4.read_text(encoding="utf-8")
    assert "unhandledrejection" in p4
