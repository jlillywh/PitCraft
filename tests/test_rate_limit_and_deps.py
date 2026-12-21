"""Automated rate-limiting & dependency/secret hygiene tests (Quality Gap #5 — WEB_APP_STANDARDS.md)."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pitcraft.settings")
django.setup()

from django.test import Client

from web.middleware import reset_rate_limits

ROOT = Path(__file__).resolve().parent.parent


def test_rate_limiting_blocks_flood_with_429_and_retry_after(monkeypatch):
    reset_rate_limits()
    monkeypatch.setenv("PITCRAFT_RL_CMD_PER_MIN", "3")
    monkeypatch.setenv("PITCRAFT_RL_TOOL_PER_MIN", "2")
    monkeypatch.setenv("PITCRAFT_RL_SAY_PER_MIN", "2")

    client = Client()
    try:
        # /api/command allows 3 requests, 4th returns HTTP 429 with Retry-After & human JSON
        for i in range(3):
            r = client.post("/api/command", data=json.dumps({"text": "status"}), content_type="application/json")
            assert r.status_code == 200, f"req {i+1} unexpectedly failed: {r.status_code}"
        r4 = client.post("/api/command", data=json.dumps({"text": "status"}), content_type="application/json")
        assert r4.status_code == 429
        assert "Retry-After" in r4
        body = r4.json()
        assert body["ok"] is False
        assert "Rate limit exceeded" in body["error"]

        # /api/tool allows 2 requests, 3rd returns HTTP 429
        for _ in range(2):
            r = client.post("/api/tool", data=json.dumps({"name": "status", "args": {}}), content_type="application/json")
            assert r.status_code == 200
        r3 = client.post("/api/tool", data=json.dumps({"name": "status", "args": {}}), content_type="application/json")
        assert r3.status_code == 429

        # /api/say allows 2 requests, 3rd returns HTTP 429
        for _ in range(2):
            r = client.post("/api/say", data=json.dumps({"text": "status"}), content_type="application/json")
            assert r.status_code == 200
        r3s = client.post("/api/say", data=json.dumps({"text": "status"}), content_type="application/json")
        assert r3s.status_code == 429

        # GET /api/state is never blocked by POST rate limits
        assert client.get("/api/state").status_code == 200
    finally:
        reset_rate_limits()


def test_release_security_audit_script_passes():
    r = subprocess.run(
        [str(ROOT / ".venv" / "bin" / "python"), str(ROOT / "scripts" / "release_security_audit.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr + r.stdout
    assert "Zero .env files tracked" in r.stdout
