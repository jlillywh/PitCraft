"""Tests for Phase 2 Task 6: unified /api/say console endpoint and `dump here` command.

All tests use a fake agent or fake Anthropic client and never call the real API.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import django
import pytest

import mine.agent as ma
import mine.world as mw
from mine.commands import run_command
from mine.config import load_config, merged
from mine.world import World


@pytest.fixture
def bare_client(monkeypatch):
    django.setup()
    from django.test import Client

    bare_cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    world = World(bare_cfg)
    monkeypatch.setattr(mw, "_world", world)
    return Client(enforce_csrf_checks=False), world


def test_say_known_commands_never_reach_agent(bare_client, monkeypatch):
    c, world = bare_client

    def fail_if_called(w, text, client=None):
        pytest.fail(f"run_agent should not be called for known command: {text!r}")

    monkeypatch.setattr(ma, "run_agent", fail_if_called)

    r = c.post("/api/say", json.dumps({"text": "start"}), content_type="application/json")
    assert r.status_code == 200
    data = r.json()
    assert data == {"reply": "Running.", "source": "command", "reset": False, "sim_time_s": 0.0}
    assert world.running is True

    r = c.post("/api/say", json.dumps({"text": "pause"}), content_type="application/json")
    assert r.status_code == 200
    assert r.json()["source"] == "command"
    assert world.running is False

    r = c.post("/api/say", json.dumps({"text": "status"}), content_type="application/json").json()
    assert r["source"] == "command"
    assert "dug" in r["reply"]

    r = c.post("/api/say", json.dumps({"text": "speed fast"}), content_type="application/json").json()
    assert r["source"] == "command"
    assert "Bad arguments" in r["reply"]

    r = c.post("/api/say", json.dumps({"text": "   "}), content_type="application/json").json()
    assert r == {"reply": "", "source": "command", "reset": False, "sim_time_s": 0.0}

    r = c.post("/api/say", json.dumps({"text": "reset"}), content_type="application/json").json()
    assert r["source"] == "command"
    assert r["reset"] is True


def test_say_unknown_text_reaches_agent_with_usage(bare_client, monkeypatch):
    c, world = bare_client
    seen: list[tuple[World, str]] = []

    def fake_agent(w, text, client=None):
        seen.append((w, text))
        return {
            "reply": "Proposed a pit at P1. Confirm to build.",
            "tool_calls": [{"name": "propose_pit", "input": {"width": 100}, "result": {"ok": True}}],
            "usage": {"input_tokens": 210, "output_tokens": 45, "total_tokens": 255},
        }

    monkeypatch.setattr(ma, "run_agent", fake_agent)

    prompt = "build a pit here, 100 by 80 m, 20 m deep"
    r = c.post("/api/say", json.dumps({"text": prompt}), content_type="application/json")
    assert r.status_code == 200
    data = r.json()
    assert seen == [(world, prompt)]
    assert data["source"] == "agent"
    assert data["reply"] == "Proposed a pit at P1. Confirm to build."
    assert data["usage"] == {"input_tokens": 210, "output_tokens": 45, "total_tokens": 255}
    assert len(data["tool_calls"]) == 1
    assert data["reset"] is False


def test_say_natural_language_phrases_and_apostrophes_reach_agent(bare_client, monkeypatch):
    c, _world = bare_client
    received: list[str] = []

    def fake_agent(w, text, client=None):
        received.append(text)
        return {
            "reply": f"Agent handled: {text}",
            "tool_calls": [],
            "usage": {"input_tokens": 50, "output_tokens": 12, "total_tokens": 62},
        }

    monkeypatch.setattr(ma, "run_agent", fake_agent)

    phrases = [
        "let's build a pit here",
        "dump here",
        "dump here 120 by 100",
        "pit here 100 by 80",
        "road along these",
    ]
    for phrase in phrases:
        r = c.post("/api/say", json.dumps({"text": phrase}), content_type="application/json")
        assert r.status_code == 200
        assert r.json()["source"] == "agent"

    assert received == phrases


def test_typed_dump_here_command_and_via_say(bare_client, monkeypatch):
    c, world = bare_client

    def fail_if_called(w, text, client=None):
        pytest.fail(f"run_agent should not be called for typed command: {text!r}")

    monkeypatch.setattr(ma, "run_agent", fail_if_called)

    # Without clicks, dump here fails cleanly without calling the agent
    r = c.post("/api/say", json.dumps({"text": "dump here 120 100"}), content_type="application/json")
    assert r.status_code == 200
    assert r.json()["source"] == "command"
    assert "click" in r.json()["reply"].lower()

    # Click two points; dump here centres on the last clicked point (340, 200)
    world.add_click(100, 100)
    world.add_click(340, 200)
    r = c.post("/api/say", json.dumps({"text": "dump here 120 100"}), content_type="application/json")
    assert r.status_code == 200
    data = r.json()
    assert data["source"] == "command"
    assert "proposed dump" in data["reply"].lower()
    assert world.pending is not None
    assert world.pending["type"] == "dump"
    assert world.pending["rect"] == pytest.approx([280.0, 150.0, 120.0, 100.0])
    assert world.pending["lift_height"] == pytest.approx(world.cfg["dump"]["lift_height_m"])

    # Confirm builds dump 1
    r = c.post("/api/say", json.dumps({"text": "confirm"}), content_type="application/json").json()
    assert r["source"] == "command"
    assert "built dump 1" in r["reply"].lower()
    assert 1 in world.layout.dumps

    # Explicit lift height
    world.add_click(120, 200)
    r = c.post("/api/say", json.dumps({"text": "dump here 80 60 15"}), content_type="application/json").json()
    assert r["source"] == "command"
    assert "proposed dump" in r["reply"].lower()
    assert world.pending["rect"] == pytest.approx([80.0, 170.0, 80.0, 60.0])
    assert world.pending["lift_height"] == pytest.approx(15.0)


def test_say_end_to_end_with_fake_anthropic_client(bare_client, monkeypatch):
    c, world = bare_client
    world.cfg["agent"]["provider"] = "anthropic"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-test-key")

    responses = [
        SimpleNamespace(
            content=[
                SimpleNamespace(
                    type="tool_use",
                    id="tu_1",
                    name="propose_pit",
                    input={"cx": 120, "cy": 150, "width": 80, "length": 60, "depth": 15},
                )
            ],
            stop_reason="tool_use",
            usage=SimpleNamespace(input_tokens=180, output_tokens=40),
        ),
        SimpleNamespace(
            content=[SimpleNamespace(type="text", text="Proposed pit at P1. Confirm to build.")],
            stop_reason="end_turn",
            usage=SimpleNamespace(input_tokens=260, output_tokens=20),
        ),
    ]
    api_calls: list[dict] = []

    class FakeMessages:
        def create(self, **kwargs):
            api_calls.append(kwargs)
            return responses.pop(0)

    class FakeAnthropic:
        def __init__(self, api_key=None):
            self.api_key = api_key
            self.messages = FakeMessages()

    monkeypatch.setattr(ma.anthropic, "Anthropic", FakeAnthropic)

    # Click map point then ask in plain English via /api/say
    c.post("/api/click", json.dumps({"x": 120, "y": 150}), content_type="application/json")
    r = c.post(
        "/api/say",
        json.dumps({"text": "build a pit here, 80 by 60 m, 15 m deep"}),
        content_type="application/json",
    )
    assert r.status_code == 200
    data = r.json()
    assert data["source"] == "agent"
    assert "Confirm" in data["reply"]
    assert data["usage"] == {"input_tokens": 440, "output_tokens": 60, "total_tokens": 500}
    assert world.pending is not None
    assert world.pending["type"] == "pit"
    assert len(api_calls) == 2

    # Confirm via /api/say is handled by run_command and must not call the Anthropic client again
    r2 = c.post("/api/say", json.dumps({"text": "confirm"}), content_type="application/json").json()
    assert r2["source"] == "command"
    assert "built pit 1" in r2["reply"].lower()
    assert 1 in world.layout.pits
    assert len(api_calls) == 2


def test_say_rejects_bad_requests(bare_client):
    c, _world = bare_client
    assert c.get("/api/say").status_code == 405
    assert c.post("/api/say", "not json", content_type="application/json").status_code == 400
    assert c.post("/api/say", "[]", content_type="application/json").status_code == 400


def test_help_lists_dump_here_and_agent(bare_client):
    _c, world = bare_client
    help_text = run_command(world, "help")
    assert "dump here W L [LIFT]" in help_text
    assert "plain english" in help_text.lower() or "ai agent" in help_text.lower()
