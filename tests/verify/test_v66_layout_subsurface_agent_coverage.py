"""Stage V66 (Fallback Pool #1): Deep coverage push batch 3 — layout.py, subsurface.py & agent.py edge cases."""
from __future__ import annotations

import pytest

from mine import agent, subsurface, tools
from mine.config import load_config, merged
from mine.layout import MineLayout
from mine.terrain import Dump, Pit, Terrain
from mine.world import World


def _bare_world() -> World:
    return World(merged(load_config(), {"scenario": {"start": "bare"}}))


def test_v66_layout_multi_link_connections_and_disconnection_resilience():
    t = Terrain(500.0, 400.0, 1.0, 100.0)
    layout = MineLayout()
    pit = Pit(t, 60.0, 150.0, 80.0, 80.0, 20.0, 5.0, (145.0, 190.0))
    dump = Dump(t, 340.0, 220.0, 80.0, 80.0, 10.0, (335.0, 260.0))
    sp = Dump(t, 340.0, 80.0, 70.0, 70.0, 10.0, (335.0, 115.0), kind="ore")
    pid = layout.add_pit(pit, (145.0, 190.0))
    did = layout.add_dump(dump, (335.0, 260.0))
    spid = layout.add_dump(sp, (335.0, 115.0))

    # Disconnected -> route_between returns None
    assert layout.route_between(pid, did) is None
    assert layout.route_between(pid, spid) is None

    # Connect pit -> dump and branch to stockpile
    r1 = layout.roads.add_road([(145.0, 190.0), (240.0, 190.0), (335.0, 260.0)])
    r2 = layout.roads.add_road([(240.0, 190.0), (335.0, 115.0)])
    assert layout.route_between(pid, did) is not None
    assert layout.route_between(pid, spid) is not None

    # Remove branch road -> stockpile route cleanly becomes None while dump route survives
    assert layout.roads.remove_road(r2) is True
    assert layout.route_between(pid, spid) is None
    assert layout.route_between(pid, did) is not None
    assert layout.roads.remove_road(r1) is True
    assert layout.route_between(pid, did) is None


def test_v66_subsurface_sparse_drillholes_and_payload_contract():
    w = _bare_world()
    # Zero drillholes -> payload still succeeds cleanly with unlocked=False / insufficient holes
    p0 = subsurface.build_orebody_payload(w.sim, cutoff=0.8)
    assert isinstance(p0, dict)
    assert p0["drillhole_count"] == 0

    # Drill 4 holes -> unlocks interpolated 3D IDW orebody
    for x, y in ((150, 150), (210, 150), (150, 210), (210, 210)):
        assert tools.drill(w, x=x, y=y, depth_m=50.0)["ok"]
    p4 = subsurface.build_orebody_payload(w.sim, cutoff=0.8)
    assert p4["drillhole_count"] == 4
    assert p4["source"] == "drilled"
    assert p4["deposit"] == "gold"


def test_v66_agent_malformed_tool_and_json_extraction_recovery():
    w = _bare_world()
    # Unknown tool name returns (result, is_error=True) without crashing
    res, is_err = agent._execute_tool(w, "nonexistent_tool_xyz", {"foo": 1})
    assert res["ok"] is False
    assert is_err is True

    # Malformed non-dict input returns (result, is_error=True) without raising TypeError
    res2, is_err2 = agent._execute_tool(w, "propose_pit", "not-a-dict")
    assert res2["ok"] is False
    assert is_err2 is True

    # JSON extraction handles fenced markdown, leading prose, and malformed input gracefully
    assert agent._extract_json_object('Here you go:\n```json\n{"tool": "status", "args": {}}\n```') == {
        "tool": "status", "args": {}
    }
    assert agent._extract_json_object("no json here at all") is None
    assert agent._extract_json_object("{broken json") is None
