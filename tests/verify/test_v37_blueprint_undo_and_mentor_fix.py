"""Stage V37 — Blueprint Undo/Remove & Interactive Mentor Ore-Sterilization Fix Loop."""
from __future__ import annotations

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.world import World


def _stage(w: World, tool_name: str, **kwargs) -> dict:
    r1 = tools.TOOLS[tool_name](w, **kwargs)
    assert r1["ok"], f"{tool_name} propose failed: {r1}"
    r2 = tools.confirm_build(w)
    assert r2["ok"] and r2.get("planned") is True, f"{tool_name} confirm failed: {r2}"
    return r2


def test_v37_blueprint_undo_and_road_network_cleanup():
    """Undoing planned Blueprint items removes them cleanly (LIFO), frees footprints, and rebuilds roads."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.set_blueprint_mode(w, enabled=True)["ok"]

    _stage(w, "propose_pit", x=155, y=150, width=80, length=70, depth=20)
    _stage(w, "propose_dump", x=320, y=240, width=80, length=70, lift_height=10)
    _stage(w, "propose_haul_road", points=[[240, 185], [315, 275]])
    _stage(w, "propose_haul_road", points=[[275, 225], [315, 160]])
    _stage(w, "propose_plant", x=190, y=285, width=65, length=45, route="cil", throughput_tpd=4000)
    assert w.sim.blueprint.snapshot()["unapproved_tasks"] == 5
    assert len(w.layout.roads.roads) == 2

    # 1. Undo last planned item -> removes Plant 1 and drops estimated CAPEX cleanly
    r_u1 = tools.remove_blueprint_task(w)
    assert r_u1["ok"] is True
    assert r_u1["removed_task"]["kind"] == "plant"
    assert len(w.layout.plants) == 0
    assert w.sim.blueprint.snapshot()["unapproved_tasks"] == 4

    # 2. Undo road 2 -> remaining road 1 stays intact and routable with zero orphan nodes
    r_u2 = tools.remove_blueprint_task(w)
    assert r_u2["ok"] is True
    assert r_u2["removed_task"]["kind"] == "road"
    assert len(w.layout.roads.roads) == 1
    assert w.layout.roads.shortest_path((240, 185), (315, 275)) is not None

    # 3. Footprint of removed Plant 1 is now completely free to re-place a different route!
    _stage(w, "propose_plant", x=190, y=285, width=65, length=45, route="heap_leach", throughput_tpd=4000)
    assert len(w.layout.plants) == 1
    assert next(iter(w.layout.plants.values())).route == "heap_leach"
    assert w.sim.economics()["capex_usd"] == pytest.approx(0.0, abs=1e-6)


def test_v37_mentor_one_tap_removes_planned_dump_sterilizing_orebody():
    """In 2D Blueprint Mode, Mentor Rule 1 offers a one-tap remove_blueprint_task fix that clears the warning."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.set_geology_seed(w, seed_code="AU-EASY-101")["ok"]
    assert tools.set_blueprint_mode(w, enabled=True)["ok"]
    z0 = w.sim.block_model.zones[0]

    # Accidentally place Waste Dump 1 directly over the compact easy orebody
    _stage(w, "propose_dump", x=z0.cx - 40.0, y=z0.cy - 35.0, width=80.0, length=70.0, lift_height=10.0)
    rev1 = tools.review_blueprint(w)
    f_ore = [f for f in rev1["findings"] if f["rule"] == "ore_sterilization"]
    assert len(f_ore) == 1
    assert f_ore[0]["fix_action"]["tool"] == "remove_blueprint_task"
    assert f_ore[0]["fix_action"]["args"]["facility_ref"] == "dump:1"

    # Execute the one-tap Mentor fix -> removes planned Dump 1 cleanly
    fix_res = tools.TOOLS[f_ore[0]["fix_action"]["tool"]](w, **f_ore[0]["fix_action"]["args"])
    assert fix_res["ok"] is True
    assert len(w.layout.dumps) == 0
    assert w.sim.blueprint.snapshot()["unapproved_tasks"] == 0

    # Re-check Mentor -> ore_sterilization finding is completely gone!
    rev2 = tools.review_blueprint(w)
    assert "ore_sterilization" not in {f["rule"] for f in rev2["findings"]}
    assert rev2["score"] > rev1["score"]

    # Now place Pit 1 over the freed orebody + Waste Dump off-orebody, approve & build cleanly
    _stage(w, "propose_pit", x=z0.cx - 40.0, y=z0.cy - 35.0, width=80.0, length=70.0, depth=15.0)
    _stage(w, "propose_dump", x=360.0, y=260.0, width=80.0, length=70.0, lift_height=10.0)
    assert tools.approve_blueprint(w, start_sim=False)["ok"]
    w.advance(5 * 24 * 3600)
    assert w.sim.blueprint.snapshot()["core_ready"] is True
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)


def test_v37_cannot_remove_approved_or_built_tasks_but_can_cancel_unapproved_expansion():
    """Built or approved works must never be deleted by remove_blueprint_task; unapproved Stage 5 drafts can."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="gold_heap_leach")["ok"]

    # Draft an unapproved Pit 1 pushback
    r_draft = tools.draft_blueprint_expansion(w, kind="pit_pushback", target_id=1, direction="north", expand_m=20.0)
    assert r_draft["ok"] is True
    tid = r_draft["task"]["id"]
    assert w.sim.blueprint.snapshot()["unapproved_tasks"] == 1

    # Cancel the unapproved expansion draft cleanly
    r_cancel = tools.remove_blueprint_task(w, task_id=tid)
    assert r_cancel["ok"] is True
    assert w.sim.blueprint.snapshot()["unapproved_tasks"] == 0
    assert w.layout.pits[1].pushback_count == 0

    # Draft again and APPROVE it -> now remove_blueprint_task must FAIL CLOSED!
    r_draft2 = tools.draft_blueprint_expansion(w, kind="pit_pushback", target_id=1, direction="north", expand_m=20.0)
    tid2 = r_draft2["task"]["id"]
    assert tools.approve_blueprint(w, start_sim=False)["ok"]
    r_blocked = tools.remove_blueprint_task(w, task_id=tid2)
    assert r_blocked["ok"] is False
    # Calling undo with no args also fails closed when no unapproved tasks exist
    assert tools.remove_blueprint_task(w)["ok"] is False
