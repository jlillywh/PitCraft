"""Stage V18 — Typed Command Parser, AI Agent Tool-Use Harness & Web API Security Verification.

Verifies:
1. Typed command parser (`mine/commands.py`) end-to-end lifecycle and malformed-input fuzzing
   (zero unhandled exceptions on bad quotes, NaN, out-of-range numbers, or unknown commands).
2. AI Agent tool-use loop (`mine/agent.py`): deterministic multi-turn execution, invalid tool
   error recovery, `max_turns` infinite-loop guard, and zero ground-truth orebody spoiler leakage.
3. Web API security & robustness (`web/views.py`): strict CSP/security headers, CSRF enforcement,
   HTTP 400 (zero HTTP 500s) on non-dict JSON bodies (`[]`, `123`, `null`), `NaN`/`Infinity`
   numeric guards, and DEM upload magic-byte/extension rejection.
"""
from __future__ import annotations

import json
import os
from types import SimpleNamespace

import django
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pitcraft.settings")
if not django.apps.apps.ready:
    django.setup()

from mine import agent, tools
from mine.commands import run_command
from mine.config import load_config, merged
from mine.world import World


def test_v18_typed_command_parser_lifecycle_and_malformed_safety():
    """Core typed commands work cleanly and malformed inputs never raise unhandled exceptions."""
    w = World(merged(load_config(), {"scenario": {"start": "demo"}}))

    assert "Commands:" in run_command(w, "help")
    assert "Running" in run_command(w, "start") and w.running is True
    assert "Paused" in run_command(w, "pause") and w.running is False
    assert "60x" in run_command(w, "speed 60")
    assert run_command(w, "status")
    assert run_command(w, "advance 1 h")
    assert w.sim.env.now >= 3600.0 - 1e-6
    assert "0.9" in run_command(w, "cutoff 0.9")
    assert w.sim.cutoff_grade_gt == pytest.approx(0.9, abs=1e-6)
    run_command(w, "autoblast off")
    assert w.sim.auto_blast is False
    run_command(w, "autoblast on")
    assert w.sim.auto_blast is True
    run_command(w, "dewater off")
    assert w.sim.dewatering_on is False
    run_command(w, "dewater on")
    assert w.sim.dewatering_on is True
    assert run_command(w, "water")
    assert run_command(w, "economics")

    # Malformed / adversarial inputs must return clean strings (zero exceptions)
    bad_inputs = [
        "",
        "   ",
        "speed abc",
        "trucks -5",
        "trucks 999",
        "advance -10",
        "cutoff nan",
        "cutoff -3",
        "pit 1 2",
        "depth 999",
        "unknown_cmd_xyz",
        '"unclosed quote here',
        "climate abc def",
    ]
    for raw in bad_inputs:
        out = run_command(w, raw)
        assert isinstance(out, str)


def test_v18_agent_tool_loop_max_turns_and_zero_geology_spoiler_leakage():
    """Agent loop executes tools, handles bad tool names, respects max_turns, and hides un-drilled ore."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}, "agent": {"provider": "anthropic", "max_turns": 2}})
    w = World(cfg)
    assert tools.set_geology_seed(w, seed_code="AU-EASY-101")["ok"]

    # 1. Zero spoiler leakage: describe_mine & formatted agent prompt must NOT reveal hidden zone names/coords
    z0 = w.sim.block_model.zones[0]
    mine_desc = tools.describe_mine(w)["message"]
    prompt_msg = agent._format_user_message(w, "Where is the orebody?")
    assert z0.name not in mine_desc
    assert z0.name not in prompt_msg
    assert f"{z0.peak_grade_gt:.2f}" not in prompt_msg

    # 2. Deterministic multi-turn tool execution (bad tool + real propose_pit -> text reply)
    responses = [
        SimpleNamespace(
            stop_reason="tool_use",
            usage=SimpleNamespace(input_tokens=100, output_tokens=30),
            content=[
                SimpleNamespace(type="tool_use", id="t1", name="nonexistent_tool", input={}),
                SimpleNamespace(
                    type="tool_use",
                    id="t2",
                    name="propose_pit",
                    input={"x": 140.0, "y": 140.0, "width": 80.0, "length": 70.0, "depth": 20.0},
                ),
            ],
        ),
        SimpleNamespace(
            stop_reason="end_turn",
            usage=SimpleNamespace(input_tokens=120, output_tokens=20),
            content=[SimpleNamespace(type="text", text="Proposed Pit 1 at (140, 140).")],
        ),
    ]

    class _FakeClient:
        def __init__(self, seq):
            self._seq = list(seq)
            self.messages = self

        def create(self, **_kwargs):
            return self._seq.pop(0)

    res = agent.run_agent(w, "Propose a pit", client=_FakeClient(responses), provider="anthropic")
    assert "Proposed Pit 1" in res["reply"]
    assert len(res["tool_calls"]) == 2
    assert res["tool_calls"][0]["result"]["ok"] is False
    assert res["tool_calls"][1]["result"]["ok"] is True

    # 3. Infinite tool-call loop must stop cleanly at max_turns=2
    loop_resp = SimpleNamespace(
        stop_reason="tool_use",
        usage=SimpleNamespace(input_tokens=50, output_tokens=10),
        content=[SimpleNamespace(type="tool_use", id="loop", name="status", input={})],
    )
    res_loop = agent.run_agent(w, "Keep checking status", client=_FakeClient([loop_resp, loop_resp, loop_resp]), provider="anthropic")
    assert len(res_loop["tool_calls"]) == 2
    assert isinstance(res_loop["reply"], str) and res_loop["reply"]


def test_v18_web_api_security_headers_non_dict_json_nan_and_csrf_guards():
    """Verify strict CSP headers, CSRF 403, HTTP 400 (zero 500s) on bad JSON/NaN, and DEM magic checks."""
    client = Client()

    # 1. Security headers on main page and API
    r_home = client.get("/")
    assert r_home.status_code == 200
    csp = r_home.headers.get("Content-Security-Policy", "")
    assert "default-src 'self'" in csp
    assert r_home.headers.get("X-Content-Type-Options", "").lower() == "nosniff"
    assert r_home.headers.get("Referrer-Policy") == "same-origin"
    assert r_home.headers.get("Cross-Origin-Opener-Policy") == "same-origin"

    # 2. Non-dict valid JSON & malformed JSON must return HTTP 400 (never HTTP 500!) on all POST endpoints
    endpoints = ("/api/tick", "/api/command", "/api/say", "/api/tool", "/api/click", "/api/save", "/api/load")
    bad_bodies = (b"[]", b"123", b"null", b'"string"', b"{not-json")
    for ep in endpoints:
        for payload in bad_bodies:
            resp = client.post(ep, data=payload, content_type="application/json")
            assert resp.status_code == 400, f"{ep} with {payload!r} returned {resp.status_code} (expected 400)"

    # 3. NaN / Infinity / bool numeric guards must return HTTP 400
    assert client.post("/api/tick", data=json.dumps({"real_dt": "nan"}), content_type="application/json").status_code == 400
    assert client.post("/api/tick", data=json.dumps({"real_dt": "inf"}), content_type="application/json").status_code == 400
    assert client.post("/api/tick", data=json.dumps({"real_dt": True}), content_type="application/json").status_code == 400
    assert client.post("/api/click", data=json.dumps({"x": "nan", "y": 50}), content_type="application/json").status_code == 400
    assert client.get("/api/orebody?cutoff=nan").status_code == 400
    assert client.get("/api/orebody?cutoff=inf").status_code == 400

    # 4. Spoofed / forbidden DEM uploads must return HTTP 400
    fake_npy = SimpleUploadedFile("spoof.npy", b"NOT_A_NUMPY_HEADER_AT_ALL")
    assert client.post("/api/dem/upload", {"file": fake_npy}).status_code == 400
    bad_ext = SimpleUploadedFile("evil.exe", b"MZ\x90\x00")
    assert client.post("/api/dem/upload", {"file": bad_ext}).status_code == 400

    # 5. CSRF enforcement blocks unauthenticated POSTs with HTTP 403
    csrf_client = Client(enforce_csrf_checks=True)
    r_csrf = csrf_client.post("/api/command", data=json.dumps({"text": "status"}), content_type="application/json")
    assert r_csrf.status_code == 403
