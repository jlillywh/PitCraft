"""Stage V51 — AI Co-Pilot Blueprint, Campaign Mission & Pond-Overflow Context Parity.

Verifies:
1. `describe_mine(world)` includes Blueprint Mode / Staged Construction summary, Active
   Campaign Mission star status, and Water Pond overflow telemetry when present, while
   never leaking hidden undrilled orebody coordinates or grades.
2. `mine/agent_prompt.md` documents Blueprint Mode, `review_blueprint`, `approve_blueprint`,
   `remove_blueprint_task`, `draft_blueprint_expansion`, Campaign Missions, and pond-overflow
   tutoring alongside the hidden-orebody and explicit-confirmation rules.
3. A scripted `run_agent()` turn (fake client, zero API calls) receives the Blueprint &
   Campaign context in its user prompt and executes `review_blueprint` cleanly.
"""
from __future__ import annotations

from types import SimpleNamespace

from mine import tools
from mine.agent import PROMPT_PATH, run_agent
from mine.config import load_config, merged
from mine.world import World


class _FakeMessages:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._responses.pop(0)


class _FakeClient:
    def __init__(self, responses):
        self.messages = _FakeMessages(responses)


def test_v51_describe_mine_includes_blueprint_mission_and_pond_overflow_without_leaking_ore():
    """describe_mine() must surface Blueprint, Mission, and Pond Overflow without revealing undrilled ore."""
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert tools.start_campaign_mission(w, mission_id="m1_first_gold")["ok"]
    assert tools.propose_pit(w, x=155, y=150, width=80, length=70, depth=15)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_water_pond(w, x=280, y=140, width=25, length=20, kind="contact_pond", depth_m=2.5)["ok"]
    assert tools.confirm_build(w)["ok"]

    # Simulate an existing pond overflow state directly for formatting verification
    w.layout.water_ponds[1].overflow_m3 = 420.0
    w.layout.water_ponds[1].last_overflow_m3_day = 185.0

    summary = tools.describe_mine(w)["message"]
    assert "Blueprint: mode=ON" in summary
    assert "unapproved" in summary
    assert "Campaign Mission: M1 (First Gold Pour Under Budget)" in summary
    assert "IN PROGRESS (0/3 stars" in summary
    assert "OVERFLOW 420 m3 (+185 m3/d)" in summary
    assert "Drillholes: none" in summary
    # Zero hidden orebody spoiler leakage when no drillholes exist
    z0 = w.sim.block_model.zones[0]
    assert f"({z0.cx:g}, {z0.cy:g})" not in summary


def test_v51_agent_prompt_and_scripted_blueprint_review_turn():
    """Agent system prompt must cover Blueprint/Mentor/Campaign tools and scripted review_blueprint turn works."""
    prompt = PROMPT_PATH.read_text(encoding="utf-8")
    for token in (
        "set_blueprint_mode",
        "review_blueprint",
        "approve_blueprint",
        "remove_blueprint_task",
        "draft_blueprint_expansion",
        "plant_expansion",
        "start_campaign_mission",
        "evaluate_campaign_mission",
        'topic="overflow"',
        "hidden until drilled",
    ):
        assert token in prompt

    w = World(merged(load_config(), {"scenario": {"start": "bare"}, "agent": {"provider": "anthropic"}}))
    assert tools.start_campaign_mission(w, mission_id="m1_first_gold")["ok"]
    assert tools.propose_plant(w, x=350, y=280, width=65, length=45, route="cil", throughput_tpd=3000)["ok"]
    assert tools.confirm_build(w)["ok"]

    client = _FakeClient([
        SimpleNamespace(
            content=[SimpleNamespace(type="tool_use", id="tu_bp1", name="review_blueprint", input={})],
            stop_reason="tool_use",
            usage=SimpleNamespace(input_tokens=150, output_tokens=20),
        ),
        SimpleNamespace(
            content=[SimpleNamespace(type="text", text="Your Blueprint is missing a TSF for your CIL slurry plant.")],
            stop_reason="end_turn",
            usage=SimpleNamespace(input_tokens=220, output_tokens=25),
        ),
    ])

    res = run_agent(w, "Please review my blueprint before I approve it.", client=client)
    assert len(res["tool_calls"]) == 1
    assert res["tool_calls"][0]["name"] == "review_blueprint"
    assert res["tool_calls"][0]["result"]["ok"] is True
    assert any(f["rule"] == "tsf_sizing" for f in res["tool_calls"][0]["result"]["findings"])
    first_user_msg = client.messages.calls[0]["messages"][0]["content"]
    assert "Blueprint: mode=ON" in first_user_msg
    assert "Campaign Mission: M1" in first_user_msg
