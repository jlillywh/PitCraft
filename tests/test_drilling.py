"""Tests for Phase 4 Task 2: exploration drilling tools, commands, layout serialization, and secrecy."""
import json

import django
import pytest

import mine.world as mw
from mine import tools
from mine.commands import run_command
from mine.config import load_config, merged
from mine.world import World


@pytest.fixture
def bare_world():
    return World(merged(load_config(), {"scenario": {"start": "bare"}}))


@pytest.fixture
def bare_client(monkeypatch):
    django.setup()
    from django.test import Client

    world = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    monkeypatch.setattr(mw, "_world", world)
    return Client(enforce_csrf_checks=False), world


def test_drill_tool_records_assays_and_validates(bare_world):
    z = bare_world.sim.block_model.zones[0]
    res = tools.drill(bare_world, x=z.cx, y=z.cy, depth_m=45.0)
    assert res["ok"] is True
    dh = res["drillhole"]
    assert dh["id"] == 1
    assert dh["depth_m"] == 45.0
    assert dh["max_grade_gt"] > 2.5
    assert dh["ore_metres"] > 0.0
    assert len(dh["intervals"]) == 9  # 45 m / 5 m

    # Intervals match BlockModel directly
    for iv in dh["intervals"]:
        expected = round(bare_world.sim.block_model.grade_at(z.cx, z.cy, iv["z_mid"]), 3)
        assert iv["grade_gt"] == pytest.approx(expected)

    # Validation errors
    assert tools.drill(bare_world, x=-10, y=50)["ok"] is False
    assert tools.drill(bare_world, x=100, y=100, depth_m=0)["ok"] is False
    assert tools.drill(bare_world, x=100, y=100, depth_m=200)["ok"] is False


def test_drill_grid_count_cap_and_hits(bare_world):
    z = bare_world.sim.block_model.zones[0]
    x0 = max(10.0, z.cx - 40.0)
    y0 = max(10.0, z.cy - 40.0)
    res = tools.drill_grid(bare_world, x=x0, y=y0, width=80.0, length=80.0, spacing_m=40.0, depth_m=50.0)
    assert res["ok"] is True
    assert res["count"] == 9  # 3 x 3
    assert res["hits"] >= 1
    assert len(bare_world.layout.drillholes) == 9

    # Exceeding max_grid_holes (25) is rejected without drilling any holes
    before = len(bare_world.layout.drillholes)
    too_many = tools.drill_grid(bare_world, x=0.0, y=0.0, width=400.0, length=300.0, spacing_m=20.0)
    assert too_many["ok"] is False
    assert "max" in too_many["message"].lower()
    assert len(bare_world.layout.drillholes) == before


def test_typed_drill_commands_and_exploration_summary(bare_world):
    assert "no clicked point" in run_command(bare_world, "drill").lower()
    assert "need at least two" in run_command(bare_world, "drill grid").lower()

    z = bare_world.sim.block_model.zones[0]
    bare_world.add_click(z.cx, z.cy)
    reply = run_command(bare_world, "drill 40")
    assert "DH1" in reply
    assert "ore" in reply.lower()
    assert len(bare_world.layout.drillholes) == 1

    # drill all across 2 clicks
    bare_world.clear_clicks()
    bare_world.add_click(20.0, 20.0)
    bare_world.add_click(480.0, 380.0)
    all_reply = run_command(bare_world, "drill all 30")
    assert "DH2" in all_reply and "DH3" in all_reply
    assert len(bare_world.layout.drillholes) == 3

    # drill grid between last two clicks
    bare_world.clear_clicks()
    bare_world.add_click(100.0, 100.0)
    bare_world.add_click(180.0, 180.0)
    grid_reply = run_command(bare_world, "drill grid 40 50")
    assert "drilled 9 holes" in grid_reply.lower()
    assert len(bare_world.layout.drillholes) == 12

    summary = tools.exploration_summary(bare_world)
    assert summary["ok"] is True
    assert summary["count"] == 12
    assert summary["hits"] >= 1


def test_hidden_block_model_not_leaked_before_drilling(bare_client):
    c, world = bare_client

    # Before drilling: /api/state and describe_mine contain no un-drilled block grades or zone centres
    state = c.get("/api/state").json()
    assert state["layout"]["drillholes"] == []
    assert "block_model" not in state
    assert "zones" not in state
    assert "grades_gt" not in state

    desc = tools.describe_mine(world)["message"]
    assert "Drillholes: none" in desc
    assert "Main zone" not in desc

    # After drilling via HTTP command, only the drilled hole appears in layout.drillholes
    z = world.sim.block_model.zones[0]
    c.post("/api/click", json.dumps({"x": z.cx, "y": z.cy}), content_type="application/json")
    r = c.post("/api/command", json.dumps({"text": "drill 50"}), content_type="application/json").json()
    assert "DH1" in r["reply"]

    tick = c.post("/api/tick", json.dumps({"real_dt": 0.0}), content_type="application/json").json()
    assert len(tick["layout"]["drillholes"]) == 1
    assert tick["layout"]["drillholes"][0]["id"] == 1
    assert tick["stats"]["drillholes"] == 1


def test_drilling_tools_registered_in_specs():
    spec_names = {s["name"] for s in tools.TOOL_SPECS}
    for name in ("drill", "drill_grid", "exploration_summary"):
        assert name in tools.TOOLS
        assert name in spec_names
