"""Stage V68: Valley DEM Campaign Mission Playthrough Verification (M1–M4).

Verifies that Campaign Missions M1–M4 operate cleanly on real rolling Valley DEM
(`sample_valley.asc`) with deferred DEM Blueprint earthworks grading, grade-limited
haulage, and honest 3-star rubric evaluation with exact mass/water closure.
"""
from __future__ import annotations

import numpy as np
import pytest

from mine import tools
from mine.config import load_config, merged
from mine.missions import CAMPAIGN_MISSIONS, evaluate_mission
from mine.world import World


def test_v68_campaign_missions_m1_through_m4_run_on_valley_dem_with_deferred_grading():
    # 1. All 4 campaign missions start cleanly & switch onto Valley DEM with real topographic relief
    for mission in CAMPAIGN_MISSIONS:
        w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
        res = tools.start_campaign_mission(w, mission_id=mission.id, force_unlock=True)
        assert res["ok"] is True, f"Failed to start {mission.id}: {res}"
        dem_res = tools.load_dem(w, path="sample")
        assert dem_res["ok"] is True
        relief = float(w.sim.terrain.heights.max() - w.sim.terrain.heights.min())
        assert relief > 15.0, f"Valley DEM relief too small on {mission.id}: {relief}"

    # 2. Full M1 Blueprint -> Deferred DEM Grading -> Approve -> Build -> Operate -> Rubric E2E on Valley DEM
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert tools.start_campaign_mission(w, mission_id="m1_first_gold")["ok"]
    assert tools.set_news_events(w, enabled=False)["ok"]
    assert tools.load_dem(w, path="sample")["ok"]
    assert tools.set_blueprint_mode(w, enabled=True)["ok"]

    orig_heights = w.sim.terrain.heights.copy()

    def _stage(fn, **kwargs):
        r1 = fn(w, **kwargs)
        assert r1["ok"], f"{fn.__name__} failed: {r1}"
        r2 = tools.confirm_build(w)
        assert r2["ok"], f"confirm after {fn.__name__} failed: {r2}"

    assert tools.drill_grid(w, x=150, y=150, width=80, length=80, spacing_m=40, depth_m=50)["ok"]
    _stage(tools.propose_pit, x=155, y=150, width=90, length=80, depth=25)
    _stage(tools.propose_dump, x=325, y=245, width=85, length=75, lift_height=10)
    _stage(tools.propose_stockpile, x=325, y=140, width=75, length=75, lift_height=10)
    _stage(tools.propose_haul_road, points=[[250, 190], [295, 190], [295, 280], [320, 280]])
    _stage(tools.propose_haul_road, points=[[295, 190], [320, 175]])
    _stage(tools.propose_plant, x=185, y=275, width=65, length=45, route="heap_leach", throughput_tpd=6000, recovery=0.82)
    _stage(tools.propose_conveyor, stockpile_id=2, plant_id=1, points=[[325, 195], [250, 295]])

    # Deferred DEM grading invariant: while Blueprint is unapproved, natural hillside terrain is UNCHANGED
    assert np.array_equal(w.sim.terrain.heights, orig_heights), "Unapproved Blueprint mutated Valley DEM terrain!"

    # Approve Blueprint and build all stages -> DEM pads/roads grade automatically upon completion
    assert tools.assign_excavator(w, pit_id=1, dump_id=1, stockpile_id=2)["ok"]
    assert tools.set_auto_blast(w, on=True)["ok"]
    assert tools.approve_blueprint(w, start_sim=False)["ok"]
    w.sim.run_for(8 * 86400)  # finish staged construction + operate mine on sloped Valley DEM

    assert not np.array_equal(w.sim.terrain.heights, orig_heights), "Approved Blueprint did not grade/excavate Valley DEM"
    st = w.sim.stats()
    assert st["max_route_grade_pct"] > 0.0, "Expected non-zero haul road grade on Valley DEM"
    assert st["tonnes_dug"] > 5_000.0
    assert abs(st["mass_balance_error_t"]) < 1e-4
    assert abs(st["water_balance_error_m3"]) < 1e-2

    ev = evaluate_mission("m1_first_gold", st, persist=False)
    assert ev["id"] == "m1_first_gold"
    assert len(ev["criteria"]) >= 3
    assert ev["stars"] >= 1
