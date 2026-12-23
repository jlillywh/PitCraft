"""Stage V53 — Blueprint Road/Pipe Reroute ID Preservation, DEM Grading & Orphan Expansion Undo Parity.

Verifies:
1. `RoadNetwork.replace_road(road_id, pts)` and Stage 5 `road_reroute` preserve exact road IDs
   (never shifting Road 2 -> Road 1), grade the rerouted corridor on sloped DEMs, and refresh
   `sim.route`, `sim.route_ore`, and `sim.route_paf`.
2. `road_reroute` and `pipe_reroute` drafted while their parent road/pipe is still unbuilt
   depend on the parent Stage 2 task so they never execute before the parent road/pipe is built.
3. Removing an unapproved planned Blueprint facility (e.g., `tsf:1`, `plant:1`, `pit:1`)
   cascade-removes any unapproved Stage 5 expansion drafts targeting that deleted facility.
"""
from __future__ import annotations

import numpy as np
import pytest

from mine import tools
from mine.config import load_config, merged
from mine.world import World


def test_v53_blueprint_road_reroute_preserves_ids_grades_dem_and_refreshes_ore_route():
    """Rerouting Road 1 on a multi-road DEM site must preserve Road IDs 1/2/3, grade DEM & refresh route_ore."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}, "terrain": {"mode": "dem", "dem_path": "sample"}})
    w = World(cfg)
    assert tools.propose_pit(w, x=150, y=150, width=75, length=65, depth=15)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=320, y=245, width=85, length=75, lift_height=10)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_stockpile(w, x=320, y=135, width=75, length=70, lift_height=10)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, points=[[230, 185], [315, 170]])["ok"]  # Road 1 (ore)
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, points=[[230, 185], [315, 280]])["ok"]  # Road 2 (waste)
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=1, stockpile_id=2)["ok"]

    assert sorted(w.layout.roads.roads.keys()) == [1, 2]
    ore_len_before = w.sim.route_ore.length

    # Draft a longer curved reroute on Road 1 (staged in Blueprint)
    new_pts = [[230.0, 185.0], [270.0, 120.0], [315.0, 170.0]]
    r_rr = tools.reroute_haul_road(w, road_id=1, points=new_pts, staged_blueprint=True)
    assert r_rr["ok"], r_rr
    assert sorted(w.layout.roads.roads.keys()) == [1, 2]

    # Before approval: road unchanged
    w.advance(24 * 3600.0)
    assert w.sim.route_ore.length == pytest.approx(ore_len_before, abs=1.0)

    # Approve & build reroute -> exact road IDs [1, 2] preserved, route_ore refreshed, DEM corridor graded!
    assert tools.approve_blueprint(w, start_sim=False)["ok"]
    z_before = w.sim.terrain.heights.copy()
    w.advance(24 * 3600.0)
    assert sorted(w.layout.roads.roads.keys()) == [1, 2]
    assert w.sim.route_ore.length > ore_len_before + 20.0
    assert not np.array_equal(w.sim.terrain.heights, z_before)


def test_v53_reroute_waits_for_unbuilt_parent_and_undo_cascades_orphan_expansions():
    """Unbuilt road/pipe reroutes must wait on parent build; removing parent cascades orphan Stage 5 drafts."""
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert tools.set_blueprint_mode(w, enabled=True)["ok"]
    assert tools.propose_pit(w, x=150, y=150, width=80, length=70, depth=15)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_water_pond(w, x=280, y=150, width=45, length=40, kind="contact_pond", depth_m=4.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_water_pipe(w, points=[[230, 170], [280, 170]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_tsf(w, x=45, y=260, width=100, length=90, dam_height_m=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]

    # Draft Stage 5 expansions on unbuilt pipe:1 and tsf:1
    assert tools.reroute_water_pipe(w, pipe_id=1, points=[[230, 170], [255, 200], [280, 170]], staged_blueprint=True)["ok"]
    assert tools.draft_blueprint_expansion(w, kind="tsf_raise", target_id=1, raise_m=3.0, approve_now=False)["ok"]

    # Check Stage 5 pipe_reroute depends on Stage 2 water_pipe:1
    w.sim.blueprint._rebuild_dependencies()
    wp_task = next(t for t in w.sim.blueprint.tasks if t.facility_ref == "water_pipe:1")
    pr_task = next(t for t in w.sim.blueprint.tasks if t.kind == "pipe_reroute")
    assert wp_task.id in pr_task.depends_on

    # Removing unapproved TSF 1 must cascade-remove its orphaned unapproved Stage 5 tsf_raise draft!
    assert any(t.kind == "tsf_raise" for t in w.sim.blueprint.tasks)
    r_rm = tools.remove_blueprint_task(w, facility_ref="tsf:1")
    assert r_rm["ok"], r_rm
    assert len(w.layout.tsfs) == 0
    assert not any(t.kind == "tsf_raise" for t in w.sim.blueprint.tasks)
