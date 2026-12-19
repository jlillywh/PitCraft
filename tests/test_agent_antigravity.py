"""Tests for the Antigravity CLI tool-use agent adapter (mine/agent.py).

All tests use a fake subprocess runner so they run offline, deterministically,
and never spawn the real ``agy`` CLI during pytest.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import django
import pytest

import mine.agent as ma
import mine.world as mw
from mine import tools
from mine.agent import agent_status, run_agent
from mine.config import load_config, merged
from mine.world import World


def _fake_agy_proc(
    payload: dict | str,
    returncode: int = 0,
    stderr: str = "",
    input_tokens: int = 500,
    output_tokens: int = 40,
) -> SimpleNamespace:
    resp_str = json.dumps(payload) if isinstance(payload, dict) else str(payload)
    envelope = {
        "conversation_id": "test-conv",
        "status": "SUCCESS" if returncode == 0 else "ERROR",
        "response": resp_str,
        "usage": {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
        },
    }
    return SimpleNamespace(
        returncode=returncode,
        stdout=json.dumps(envelope) if returncode == 0 else "",
        stderr=stderr,
    )


class FakeAgyRunner:
    def __init__(self, procs: list[SimpleNamespace]):
        self._procs = list(procs)
        self.calls: list[list[str]] = []

    def __call__(self, cmd, **kwargs):
        self.calls.append(list(cmd))
        assert kwargs.get("cwd"), "Antigravity CLI should run outside repo in tempdir"
        if not self._procs:
            raise AssertionError("FakeAgyRunner ran out of scripted responses")
        return self._procs.pop(0)


@pytest.fixture
def bare_world() -> World:
    return World(merged(load_config(), {"scenario": {"start": "bare"}}))


def test_antigravity_is_default_provider_and_multi_turn_tool_loop(bare_world):
    bare_world.add_click(180.0, 140.0)
    runner = FakeAgyRunner(
        [
            _fake_agy_proc(
                {
                    "reply": "Proposing evaporation pond.",
                    "tool_calls": [
                        {
                            "name": "propose_water_pond",
                            "input": {
                                "cx": 180.0,
                                "cy": 140.0,
                                "width": 60.0,
                                "length": 40.0,
                                "kind": "evap_pond",
                            },
                        }
                    ],
                },
                input_tokens=400,
                output_tokens=50,
            ),
            _fake_agy_proc(
                {
                    "reply": "Proposed a 60 x 40 m Evaporation Pond at P1. Click Confirm to build.",
                    "tool_calls": [],
                },
                input_tokens=520,
                output_tokens=25,
            ),
        ]
    )

    res = run_agent(bare_world, "build a 60 by 40 evaporation pond here", client=runner)

    assert len(runner.calls) == 2
    assert "--output-format" in runner.calls[0]
    assert "--sandbox" in runner.calls[0]
    assert "--disable-slash-commands" in runner.calls[0]
    assert len(res["tool_calls"]) == 1
    assert res["tool_calls"][0]["name"] == "propose_water_pond"
    assert res["tool_calls"][0]["result"]["ok"] is True
    assert "Confirm" in res["reply"]
    assert res["usage"] == {"input_tokens": 920, "output_tokens": 75, "total_tokens": 995}
    assert bare_world.pending is not None
    assert bare_world.pending["type"] == "water_pond"
    assert bare_world.pending["kind"] == "evap_pond"


def test_antigravity_handles_fenced_json_and_error_recovery(bare_world):
    """If a tool returns an error (e.g., overlapping a road), the agent sees the
    tool result on turn 2 and can adjust coordinates cleanly."""
    assert tools.propose_haul_road(bare_world, [[200.0, 50.0], [200.0, 300.0]])["ok"]
    assert tools.confirm_build(bare_world)["ok"]

    fenced_turn1 = (
        "```json\n"
        + json.dumps(
            {
                "reply": "",
                "tool_calls": [
                    {
                        "name": "propose_water_pond",
                        "input": {"x": 180, "y": 150, "width": 40, "length": 40, "kind": "contact_pond"},
                    }
                ],
            }
        )
        + "\n```"
    )
    runner = FakeAgyRunner(
        [
            _fake_agy_proc(fenced_turn1),
            _fake_agy_proc(
                {
                    "reply": "",
                    "tool_calls": [
                        {
                            "name": "propose_water_pond",
                            "input": {"x": 120, "y": 150, "width": 40, "length": 40, "kind": "contact_pond"},
                        }
                    ],
                }
            ),
            _fake_agy_proc(
                {
                    "reply": "Shifted west of road 1 and proposed Contact Water Pond at (120, 150).",
                    "tool_calls": [],
                }
            ),
        ]
    )

    res = run_agent(bare_world, "put a contact pond near x=200, y=170", client=runner)

    assert len(res["tool_calls"]) == 2
    assert res["tool_calls"][0]["result"]["ok"] is False
    assert "haul road" in res["tool_calls"][0]["result"]["message"].lower()
    assert res["tool_calls"][1]["result"]["ok"] is True
    assert bare_world.pending["rect"] == [120.0, 150.0, 40.0, 40.0]


def test_antigravity_missing_binary_returns_friendly_message(bare_world, monkeypatch):
    monkeypatch.setattr(ma, "_find_antigravity_bin", lambda binary="agy": None)
    res = run_agent(bare_world, "build a pit", provider="antigravity")
    assert "not found" in res["reply"].lower()
    assert res["tool_calls"] == []


def test_describe_mine_includes_water_infra_and_climate(bare_world):
    assert tools.propose_pit(bare_world, cx=120.0, cy=120.0, width=70.0, length=70.0, depth=15.0)["ok"]
    assert tools.confirm_build(bare_world)["ok"]
    assert tools.propose_water_pond(bare_world, x=230.0, y=100.0, width=50.0, length=40.0, kind="contact_pond")["ok"]
    assert tools.confirm_build(bare_world)["ok"]
    assert tools.propose_channel(bare_world, [[300.0, 120.0], [280.0, 120.0]], kind="diversion")["ok"]
    assert tools.confirm_build(bare_world)["ok"]
    assert tools.propose_water_pipe(bare_world, [[155.0, 120.0], [230.0, 120.0]])["ok"]
    assert tools.confirm_build(bare_world)["ok"]
    assert tools.propose_pump(bare_world, x=156.0, y=120.0)["ok"]
    assert tools.confirm_build(bare_world)["ok"]

    desc = tools.describe_mine(bare_world)["message"]
    assert "Water Ponds:" in desc
    assert "Channels:" in desc
    assert "Water Pipes:" in desc
    assert "Pumps:" in desc
    assert "Water & Climate:" in desc
    assert "Finance:" in desc


def test_api_state_reports_agent_status_and_say_routes_to_antigravity(monkeypatch):
    django.setup()
    from django.test import Client

    world = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    monkeypatch.setattr(mw, "_world", world)
    monkeypatch.setattr(ma, "_find_antigravity_bin", lambda binary="agy": "/usr/local/bin/agy")

    st = agent_status(world)
    assert st["provider"] == "antigravity"
    assert st["ready"] is True

    runner = FakeAgyRunner(
        [
            _fake_agy_proc(
                {
                    "reply": "Set climate to monsoon.",
                    "tool_calls": [
                        {"name": "set_climate", "input": {"rainfall_mm_day": 12.0, "evaporation_mm_day": 3.5}}
                    ],
                }
            ),
            _fake_agy_proc({"reply": "Climate switched to Monsoon (12 mm/d rain, 3.5 mm/d evap).", "tool_calls": []}),
        ]
    )
    monkeypatch.setattr(ma.subprocess, "run", runner)

    c = Client(enforce_csrf_checks=False)
    s_resp = c.get("/api/state").json()
    assert s_resp["agent"]["provider"] == "antigravity"
    assert s_resp["agent"]["ready"] is True

    r = c.post(
        "/api/say",
        json.dumps({"text": "switch weather to monsoon with 12 mm/day rain and 3.5 mm/day evap"}),
        content_type="application/json",
    )
    assert r.status_code == 200
    data = r.json()
    assert data["source"] == "agent"
    assert world.sim.rainfall_mm_day == pytest.approx(12.0)
    assert world.sim.evaporation_mm_day == pytest.approx(3.5)
    assert len(data["tool_calls"]) == 1


def test_message_developer_tool_command_and_inbox_api(tmp_path, monkeypatch):
    """Embedded agent and `dev ...` command both relay structured messages with
    clicked points and live mine context to the local developer inbox."""
    from mine import inbox as inbox_mod
    from mine.commands import run_command

    inbox_file = tmp_path / "dev_inbox.jsonl"
    monkeypatch.setattr(inbox_mod, "INBOX_PATH", inbox_file)

    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    w.add_click(110.0, 220.0)

    # Via embedded agent tool call
    runner = FakeAgyRunner(
        [
            _fake_agy_proc(
                {
                    "reply": "Passing that along.",
                    "tool_calls": [
                        {
                            "name": "message_developer",
                            "input": {
                                "message": "Make the evaporation pond water brighter turquoise",
                                "category": "feature_request",
                            },
                        }
                    ],
                }
            ),
            _fake_agy_proc({"reply": "Sent your request (#1) to your developer agent.", "tool_calls": []}),
        ]
    )
    res = run_agent(w, "tell the developer to make the evaporation pond brighter", client=runner)
    assert res["tool_calls"][0]["name"] == "message_developer"
    assert res["tool_calls"][0]["result"]["ok"] is True

    # Via shorthand `dev ...` command
    reply = run_command(w, "dev add a rain gauge chart")
    assert "developer agent (#2" in reply.lower()

    unread = inbox_mod.list_messages(unread_only=True)
    assert len(unread) == 2
    assert unread[0]["category"] == "feature_request"
    assert unread[0]["clicks"] == [[110.0, 220.0]]
    assert "Map:" in unread[0]["mine_summary"]
    assert unread[1]["message"] == "add a rain gauge chart"

    # Via HTTP /api/inbox and /api/inbox/ack
    django.setup()
    from django.test import Client

    c = Client(enforce_csrf_checks=False)
    got = c.get("/api/inbox?unread=1").json()
    assert len(got["messages"]) == 2
    ack = c.post("/api/inbox/ack", json.dumps({"up_to_id": 2}), content_type="application/json").json()
    assert ack["marked_read"] == 2
    assert c.get("/api/inbox?unread=1").json()["messages"] == []


def test_set_display_tool_controls_drillhole_and_component_labels(bare_world):
    assert bare_world.display["show_drillholes"] is True
    assert bare_world.display["show_drillhole_labels"] is False
    assert bare_world.display["show_labels"] is False

    r1 = tools.set_display(bare_world, show_drillhole_labels=True, show_labels=True, subsurface_open=True, ground_opacity=0.25)
    assert r1["ok"] is True
    st = bare_world.state()["display"]
    assert st["show_drillhole_labels"] is True
    assert st["show_labels"] is True
    assert st["subsurface_open"] is True
    assert st["ground_opacity"] == pytest.approx(0.25)

    r2 = tools.set_display(bare_world, show_drillhole_labels=False, collapse_dashboard=True)
    assert r2["ok"] is True
    assert bare_world.state()["display"]["show_drillhole_labels"] is False
    assert bare_world.state()["display"]["collapse_dashboard"] is True

    # Camera focus & inspect queues one-shot UI action consumed on next state()
    assert tools.propose_water_pond(bare_world, x=120.0, y=120.0, width=50.0, length=40.0, kind="evap_pond")["ok"]
    assert tools.confirm_build(bare_world)["ok"]
    rc = tools.control_camera(bare_world, target="evap", zoom="close", inspect=True)
    assert rc["ok"] is True
    actions = bare_world.state()["ui_actions"]
    assert len(actions) == 1
    assert actions[0]["type"] == "camera"
    assert actions[0]["inspect"] == {"type": "water_pond", "id": 1}
    # Consumed after one state() read
    assert bare_world.state()["ui_actions"] == []


