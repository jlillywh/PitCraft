"""Tests for the Gemini tool-use agent adapter (mine/agent.py).

All tests use a scripted fake Gemini client and never call the real Gemini API
or require any API key.
"""
from __future__ import annotations

import copy
import json
import logging
from types import SimpleNamespace

import django
import pytest
from google.genai import errors as genai_errors
from google.genai import types as genai_types

import mine.agent as ma
import mine.world as mw
from mine.agent import (
    DEFAULT_GEMINI_MODEL,
    MAX_HISTORY_MESSAGES,
    run_agent,
    tool_specs_to_gemini_declarations,
)
from mine.config import load_config, merged
from mine.tools import TOOL_SPECS
from mine.world import World


def _fake_gemini_response(
    parts: list[genai_types.Part],
    prompt_tokens: int = 100,
    candidate_tokens: int = 25,
) -> SimpleNamespace:
    return SimpleNamespace(
        candidates=[
            SimpleNamespace(
                content=genai_types.Content(role="model", parts=parts),
            )
        ],
        usage_metadata=SimpleNamespace(
            prompt_token_count=prompt_tokens,
            candidates_token_count=candidate_tokens,
        ),
    )


def _fc_part(name: str, args: dict, call_id: str | None = None) -> genai_types.Part:
    kwargs: dict = {"name": name, "args": args}
    if call_id is not None:
        kwargs["id"] = call_id
    return genai_types.Part(function_call=genai_types.FunctionCall(**kwargs))


def _text_part(text: str, thought: bool = False) -> genai_types.Part:
    if thought:
        return genai_types.Part(text=text, thought=True)
    return genai_types.Part.from_text(text=text)


class FakeGeminiModelsAPI:
    def __init__(self, responses: list | None = None, repeat_response=None):
        self._responses = list(responses or [])
        self._repeat = repeat_response
        self.calls: list[dict] = []

    def generate_content(self, **kwargs):
        self.calls.append(copy.deepcopy(kwargs))
        if self._responses:
            nxt = self._responses.pop(0)
            if isinstance(nxt, BaseException):
                raise nxt
            return nxt
        if self._repeat is not None:
            return self._repeat() if callable(self._repeat) else self._repeat
        raise AssertionError("FakeGeminiModelsAPI ran out of scripted responses")


class FakeGeminiClient:
    def __init__(self, responses: list | None = None, repeat_response=None):
        self.models = FakeGeminiModelsAPI(responses=responses, repeat_response=repeat_response)


def _find_keys(obj, forbidden: set[str]) -> list[str]:
    found: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in forbidden:
                found.append(k)
            found.extend(_find_keys(v, forbidden))
    elif isinstance(obj, list):
        for item in obj:
            found.extend(_find_keys(item, forbidden))
    return found


@pytest.fixture
def bare_world():
    return World(merged(load_config(), {"scenario": {"start": "bare"}}))


def test_gemini_config_defaults_in_pitcraft_toml():
    cfg = load_config()
    assert cfg["agent"]["provider"] == "antigravity"
    assert cfg["agent"]["antigravity_bin"] == "agy"
    assert cfg["agent"]["gemini_model"] == DEFAULT_GEMINI_MODEL
    assert cfg["agent"]["model"] == "claude-sonnet-5-5"
    assert cfg["agent"]["max_turns"] == 8
    assert cfg["agent"]["max_tokens"] == 1024


def test_gemini_propose_pit_leaves_pit_pending_and_returns_reply(bare_world, caplog):
    bare_world.add_click(120, 150)
    client = FakeGeminiClient(
        responses=[
            _fake_gemini_response(
                [
                    _text_part("Internal reasoning about P1.", thought=True),
                    _fc_part(
                        "propose_pit",
                        {"cx": 120, "cy": 150, "width": 80, "length": 60, "depth": 15},
                        call_id="fc_1",
                    ),
                ],
                prompt_tokens=210,
                candidate_tokens=45,
            ),
            _fake_gemini_response(
                [
                    _text_part("Thinking done.", thought=True),
                    _text_part(
                        "Proposed an 80 x 60 m pit, 15 m deep centred at P1 (120, 150). Confirm to build."
                    ),
                ],
                prompt_tokens=320,
                candidate_tokens=30,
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

    # Reply excludes thought parts, tool_calls and summed usage match.
    assert "Confirm" in res["reply"]
    assert "Thinking done" not in res["reply"]
    assert len(res["tool_calls"]) == 1
    assert res["tool_calls"][0]["name"] == "propose_pit"
    assert res["tool_calls"][0]["result"]["ok"] is True
    assert res["usage"] == {"input_tokens": 530, "output_tokens": 75, "total_tokens": 605}
    assert any("provider=gemini" in rec.message and "input_tokens=530" in rec.message for rec in caplog.records)

    # Verify API request payloads.
    assert len(client.models.calls) == 2
    first_call = client.models.calls[0]
    assert first_call["model"] == DEFAULT_GEMINI_MODEL
    cfg = first_call["config"]
    assert cfg.max_output_tokens == 1024
    assert cfg.automatic_function_calling is not None
    assert cfg.automatic_function_calling.disable is True
    assert "PitCraft" in cfg.system_instruction
    assert "500 x 400 m" in cfg.system_instruction
    assert len(cfg.tools) == 1
    assert len(cfg.tools[0].function_declarations) == len(TOOL_SPECS)

    first_user_text = first_call["contents"][0].parts[0].text
    assert "P1 (120, 150)" in first_user_text
    assert "Pits: none" in first_user_text

    # Second call includes echoed model turn (including thought part) + user function_response turn.
    second_contents = client.models.calls[1]["contents"]
    assert len(second_contents) == 3
    assert second_contents[1].role == "model"
    assert second_contents[2].role == "user"
    fr = second_contents[2].parts[0].function_response
    assert fr is not None
    assert fr.name == "propose_pit"
    assert fr.id == "fc_1"
    assert fr.response["ok"] is True


def test_gemini_unknown_function_returns_error_result_without_crash(bare_world):
    client = FakeGeminiClient(
        responses=[
            _fake_gemini_response(
                [_fc_part("teleport_truck", {"x": 10, "y": 20})],
                prompt_tokens=120,
                candidate_tokens=20,
            ),
            _fake_gemini_response(
                [_text_part("I cannot teleport trucks; that tool is not available.")],
                prompt_tokens=180,
                candidate_tokens=15,
            ),
        ]
    )

    res = run_agent(bare_world, "teleport a truck", client=client)

    assert len(client.models.calls) == 2
    assert len(res["tool_calls"]) == 1
    assert res["tool_calls"][0]["name"] == "teleport_truck"
    assert res["tool_calls"][0]["result"]["ok"] is False
    assert "Unknown tool" in res["tool_calls"][0]["result"]["message"]

    fr = client.models.calls[1]["contents"][-1].parts[0].function_response
    assert fr is not None
    assert fr.name == "teleport_truck"
    assert fr.response["ok"] is False
    assert "Unknown tool" in fr.response["message"]
    assert "cannot teleport" in res["reply"]


def test_gemini_max_turns_stops_endless_loop():
    cfg = merged(
        load_config(),
        {"scenario": {"start": "bare"}, "agent": {"provider": "gemini", "max_turns": 3}},
    )
    world = World(cfg)

    client = FakeGeminiClient(
        repeat_response=lambda: _fake_gemini_response(
            [_fc_part("status", {})],
            prompt_tokens=50,
            candidate_tokens=10,
        )
    )

    res = run_agent(world, "check status forever", client=client)

    assert len(client.models.calls) == 3
    assert len(res["tool_calls"]) == 3
    assert "3" in res["reply"]
    assert "maximum" in res["reply"].lower()
    assert res["usage"] == {"input_tokens": 150, "output_tokens": 30, "total_tokens": 180}


def test_gemini_missing_api_key_returns_ai_studio_message(bare_world, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    res = run_agent(bare_world, "build a pit here", provider="gemini")

    assert "GEMINI_API_KEY" in res["reply"]
    assert "https://aistudio.google.com" in res["reply"]
    assert res["tool_calls"] == []
    assert res["usage"] == {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    assert bare_world.agent_history == []


def test_gemini_google_api_key_fallback_and_provider_override(bare_world, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("GOOGLE_API_KEY", "fake-google-key")

    seen_keys: list[str | None] = []

    class RecordingFakeGeminiClient(FakeGeminiClient):
        def __init__(self, api_key=None):
            seen_keys.append(api_key)
            super().__init__(responses=[_fake_gemini_response([_text_part("Ready.")])])

    monkeypatch.setattr(ma.genai, "Client", RecordingFakeGeminiClient)

    res = run_agent(bare_world, "hello", provider="gemini")
    assert seen_keys == ["fake-google-key"]
    assert res["reply"] == "Ready."


def test_gemini_schema_conversion_converts_all_tools_and_strips_additional_properties():
    declarations = tool_specs_to_gemini_declarations(TOOL_SPECS)

    assert len(declarations) == len(TOOL_SPECS)
    assert [d.name for d in declarations] == [s["name"] for s in TOOL_SPECS]

    forbidden = {"additionalProperties", "additional_properties", "$schema", "$id"}
    for decl in declarations:
        dumped_snake = decl.model_dump(exclude_none=True)
        dumped_camel = decl.model_dump(by_alias=True, exclude_none=True)
        assert _find_keys(dumped_snake, forbidden) == []
        assert _find_keys(dumped_camel, forbidden) == []
        # Ensure zero-argument tools omit empty OBJECT parameters.
        if decl.name in {
            "confirm_build", "cancel_build", "start", "pause", "status",
            "describe_mine", "exploration_summary", "economics_summary", "water_balance_summary",
            "closure_economics_summary", "blueprint_summary", "list_campaign_missions",
            "evaluate_campaign_mission", "review_blueprint", "compare_blueprint_plans",
            "restart_simulation", "reset_mine",
        }:
            assert decl.parameters is None
        else:
            assert decl.parameters is not None
            assert decl.parameters.properties

    # Also verify recursive stripping on synthetic schemas with top-level and nested additionalProperties.
    synthetic = [
        {
            "name": "nested_tool",
            "description": "Synthetic schema test.",
            "input_schema": {
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "box": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {"w": {"type": "number"}},
                    },
                    "items_list": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {"x": {"type": "number"}},
                        },
                    },
                },
                "required": ["box"],
            },
        }
    ]
    converted = tool_specs_to_gemini_declarations(synthetic)
    assert len(converted) == 1
    dumped_camel = converted[0].model_dump(by_alias=True, exclude_none=True)
    dumped_snake = converted[0].model_dump(exclude_none=True)
    assert _find_keys(dumped_camel, forbidden) == []
    assert _find_keys(dumped_snake, forbidden) == []
    assert "box" in dumped_camel["parameters"]["properties"]
    assert "items_list" in dumped_camel["parameters"]["properties"]


def test_gemini_history_persists_with_model_role_and_caps_at_10(bare_world):
    client = FakeGeminiClient(
        repeat_response=lambda: _fake_gemini_response([_text_part("Acknowledged.")])
    )

    for i in range(6):
        run_agent(bare_world, f"message {i + 1}", client=client)

    assert len(bare_world.agent_history) == MAX_HISTORY_MESSAGES == 10
    assert bare_world.agent_history[0] == {"role": "user", "content": "message 2"}
    assert bare_world.agent_history[-1] == {"role": "assistant", "content": "Acknowledged."}

    second_contents = client.models.calls[1]["contents"]
    assert len(second_contents) == 3
    assert second_contents[0].role == "user"
    assert second_contents[0].parts[0].text == "message 1"
    assert second_contents[1].role == "model"
    assert second_contents[1].parts[0].text == "Acknowledged."
    assert second_contents[2].role == "user"
    assert "message 2" in second_contents[2].parts[0].text


def test_gemini_api_error_is_handled_gracefully(bare_world):
    err = genai_errors.APIError(429, {"error": {"message": "Rate limit exceeded"}})
    client = FakeGeminiClient(responses=[err])

    res = run_agent(bare_world, "build a pit", client=client)

    assert "Gemini API error" in res["reply"]
    assert res["tool_calls"] == []
    assert res["usage"] == {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}


def test_say_end_to_end_uses_gemini_by_default(monkeypatch):
    django.setup()
    from django.test import Client

    world = World(merged(load_config(), {"scenario": {"start": "bare"}, "agent": {"provider": "gemini"}}))
    monkeypatch.setattr(mw, "_world", world)
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")

    responses = [
        _fake_gemini_response(
            [_fc_part("propose_pit", {"cx": 120, "cy": 150, "width": 80, "length": 60, "depth": 15})],
            prompt_tokens=180,
            candidate_tokens=40,
        ),
        _fake_gemini_response(
            [_text_part("Proposed pit at P1. Confirm to build.")],
            prompt_tokens=260,
            candidate_tokens=20,
        ),
    ]
    fake_client = FakeGeminiClient(responses=responses)
    monkeypatch.setattr(ma.genai, "Client", lambda api_key=None: fake_client)

    c = Client(enforce_csrf_checks=False)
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
    assert len(fake_client.models.calls) == 2
