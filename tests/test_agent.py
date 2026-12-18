"""Tests for the Anthropic tool-use agent (mine/agent.py).

All tests use a scripted fake client and never call the real Anthropic API.
"""
from __future__ import annotations

import copy
import json
import logging
from types import SimpleNamespace

import pytest

from mine.agent import MAX_HISTORY_MESSAGES, PROMPT_PATH, run_agent
from mine.config import load_config, merged
from mine.tools import TOOL_SPECS, describe_mine
from mine.world import World


def _text_block(text: str):
    return SimpleNamespace(type="text", text=text)


def _tool_use_block(block_id: str, name: str, tool_input: dict):
    return SimpleNamespace(type="tool_use", id=block_id, name=name, input=tool_input)


def _fake_response(content: list, input_tokens: int = 100, output_tokens: int = 25, stop_reason: str = "end_turn"):
    return SimpleNamespace(
        content=content,
        stop_reason=stop_reason,
        usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens),
    )


class FakeMessagesAPI:
    def __init__(self, responses: list | None = None, repeat_response=None):
        self._responses = list(responses or [])
        self._repeat = repeat_response
        self.calls: list[dict] = []

    def create(self, **kwargs):
        # Deep-copy messages so later mutations don't alter captured history.
        self.calls.append(copy.deepcopy(kwargs))
        if self._responses:
            return self._responses.pop(0)
        if self._repeat is not None:
            return self._repeat() if callable(self._repeat) else self._repeat
        raise AssertionError("FakeMessagesAPI ran out of scripted responses")


class FakeAnthropicClient:
    def __init__(self, responses: list | None = None, repeat_response=None):
        self.messages = FakeMessagesAPI(responses=responses, repeat_response=repeat_response)


@pytest.fixture
def bare_world():
    return World(
        merged(
            load_config(),
            {"scenario": {"start": "bare"}, "agent": {"provider": "anthropic"}},
        )
    )


def test_agent_config_in_pitcraft_toml():
    cfg = load_config()
    assert cfg["agent"]["model"] == "claude-sonnet-5-5"
    assert cfg["agent"]["max_turns"] == 8
    assert cfg["agent"]["max_tokens"] == 1024


def test_propose_pit_tool_call_leaves_pit_pending(bare_world, caplog):
    bare_world.add_click(120, 150)
    client = FakeAnthropicClient(
        responses=[
            _fake_response(
                [_tool_use_block("tu_1", "propose_pit", {"cx": 120, "cy": 150, "width": 80, "length": 60, "depth": 15})],
                input_tokens=210,
                output_tokens=45,
                stop_reason="tool_use",
            ),
            _fake_response(
                [_text_block("Proposed an 80 x 60 m pit, 15 m deep centred at P1 (120, 150). Confirm to build.")],
                input_tokens=320,
                output_tokens=30,
                stop_reason="end_turn",
            ),
        ]
    )

    with caplog.at_level(logging.INFO, logger="mine.agent"):
        res = run_agent(bare_world, "build a pit here, 80 by 60 m, 15 m deep", client=client)

    # Proposal is pending and NOT built yet.
    assert bare_world.pending is not None
    assert bare_world.pending["type"] == "pit"
    assert bare_world.pending["rect"] == [80.0, 120.0, 80.0, 60.0]
    assert bare_world.pending["depth"] == 15.0
    assert bare_world.layout.pits == {}

    # Reply, tool calls, and summed token usage.
    assert "Confirm" in res["reply"]
    assert len(res["tool_calls"]) == 1
    assert res["tool_calls"][0]["name"] == "propose_pit"
    assert res["tool_calls"][0]["result"]["ok"] is True
    assert res["usage"] == {"input_tokens": 530, "output_tokens": 75, "total_tokens": 605}
    assert any("input_tokens=530" in rec.message and "output_tokens=75" in rec.message for rec in caplog.records)

    # Verify API request payloads.
    assert len(client.messages.calls) == 2
    first_call = client.messages.calls[0]
    assert first_call["model"] == "claude-sonnet-5-5"
    assert first_call["max_tokens"] == 1024
    assert first_call["tools"] == TOOL_SPECS
    assert "PitCraft" in first_call["system"]
    assert "500 x 400 m" in first_call["system"]
    assert "P1 (120, 150)" in first_call["messages"][0]["content"]
    assert "Pits: none" in first_call["messages"][0]["content"]

    # Second call receives assistant tool_use + user tool_result.
    second_call = client.messages.calls[1]
    assert second_call["messages"][1]["role"] == "assistant"
    assert second_call["messages"][2]["role"] == "user"
    tool_result_block = second_call["messages"][2]["content"][0]
    assert tool_result_block["type"] == "tool_result"
    assert tool_result_block["tool_use_id"] == "tu_1"
    assert "is_error" not in tool_result_block
    parsed_result = json.loads(tool_result_block["content"])
    assert parsed_result["ok"] is True


def test_unknown_tool_returns_tool_result_error_without_crash(bare_world):
    client = FakeAnthropicClient(
        responses=[
            _fake_response(
                [_tool_use_block("tu_bad", "teleport_truck", {"x": 10, "y": 20})],
                stop_reason="tool_use",
            ),
            _fake_response(
                [_text_block("I cannot teleport trucks; that tool does not exist.")],
                stop_reason="end_turn",
            ),
        ]
    )

    res = run_agent(bare_world, "teleport a truck", client=client)

    assert len(client.messages.calls) == 2
    assert len(res["tool_calls"]) == 1
    assert res["tool_calls"][0]["name"] == "teleport_truck"
    assert res["tool_calls"][0]["result"]["ok"] is False
    assert "Unknown tool" in res["tool_calls"][0]["result"]["message"]

    tool_result_block = client.messages.calls[1]["messages"][-1]["content"][0]
    assert tool_result_block["type"] == "tool_result"
    assert tool_result_block["tool_use_id"] == "tu_bad"
    assert tool_result_block["is_error"] is True
    assert json.loads(tool_result_block["content"])["ok"] is False
    assert "cannot teleport" in res["reply"]


def test_invalid_tool_arguments_returns_tool_result_error(bare_world):
    client = FakeAnthropicClient(
        responses=[
            _fake_response(
                [_tool_use_block("tu_args", "propose_pit", {"width": 50, "not_a_param": 99})],
                stop_reason="tool_use",
            ),
            _fake_response([_text_block("Those arguments were invalid.")]),
        ]
    )

    res = run_agent(bare_world, "bad pit", client=client)

    assert res["tool_calls"][0]["result"]["ok"] is False
    assert "Invalid arguments" in res["tool_calls"][0]["result"]["message"]
    tool_result_block = client.messages.calls[1]["messages"][-1]["content"][0]
    assert tool_result_block["is_error"] is True


def test_max_turns_stops_endless_tool_loop():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}, "agent": {"max_turns": 3}})
    world = World(cfg)

    counter = {"n": 0}

    def endless_tool_use():
        counter["n"] += 1
        return _fake_response(
            [_tool_use_block(f"tu_{counter['n']}", "status", {})],
            input_tokens=50,
            output_tokens=10,
            stop_reason="tool_use",
        )

    client = FakeAnthropicClient(repeat_response=endless_tool_use)
    res = run_agent(world, "check status forever", client=client)

    assert len(client.messages.calls) == 3
    assert len(res["tool_calls"]) == 3
    assert "3" in res["reply"]
    assert "maximum" in res["reply"].lower()
    assert res["usage"] == {"input_tokens": 150, "output_tokens": 30, "total_tokens": 180}


def test_missing_api_key_returns_helpful_message(bare_world, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    res = run_agent(bare_world, "build a pit here")

    assert "ANTHROPIC_API_KEY" in res["reply"]
    assert res["tool_calls"] == []
    assert res["usage"] == {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    assert bare_world.agent_history == []


def test_agent_history_persists_and_caps_at_10_messages(bare_world):
    client = FakeAnthropicClient(
        repeat_response=lambda: _fake_response([_text_block("Acknowledged.")])
    )

    for i in range(6):
        run_agent(bare_world, f"message {i + 1}", client=client)

    assert len(bare_world.agent_history) == MAX_HISTORY_MESSAGES == 10
    assert bare_world.agent_history[0] == {"role": "user", "content": "message 2"}
    assert bare_world.agent_history[-1] == {"role": "assistant", "content": "Acknowledged."}

    # The 2nd call should have received turn 1's history plus the 2nd user message.
    second_msgs = client.messages.calls[1]["messages"]
    assert len(second_msgs) == 3
    assert second_msgs[0] == {"role": "user", "content": "message 1"}
    assert second_msgs[1] == {"role": "assistant", "content": "Acknowledged."}
    assert "message 2" in second_msgs[2]["content"]

    bare_world.reset()
    assert bare_world.agent_history == []


def test_request_includes_describe_mine_clicks_and_prompt_rules(bare_world):
    bare_world.add_click(100, 120)
    bare_world.add_click(220, 260)
    expected_summary = describe_mine(bare_world)["message"]

    client = FakeAnthropicClient(responses=[_fake_response([_text_block("OK.")])])
    run_agent(bare_world, "road along these", client=client)

    prompt_text = PROMPT_PATH.read_text(encoding="utf-8")
    assert "confirm_build" in prompt_text
    assert "south-west" in prompt_text.lower() or "sw" in prompt_text.lower()

    sent = client.messages.calls[0]
    assert prompt_text.strip() in sent["system"]
    user_content = sent["messages"][-1]["content"]
    assert expected_summary in user_content
    assert "P1 (100, 120), P2 (220, 260)" in user_content
    assert "road along these" in user_content
