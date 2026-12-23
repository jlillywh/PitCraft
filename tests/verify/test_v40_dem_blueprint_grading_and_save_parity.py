"""Stage V40 — Valley DEM Blueprint Pre-Approval Integrity, Deferred Grading & Save/Load Parity."""
from __future__ import annotations

import numpy as np
import pytest

from mine import save, tools
from mine.config import load_config, merged
from mine.world import World


def _stage(w: World, tool_name: str, **kwargs) -> dict:
    r1 = tools.TOOLS[tool_name](w, **kwargs)
    assert r1["ok"], f"{tool_name} propose failed: {r1}"
    r2 = tools.confirm_build(w)
    assert r2["ok"] and r2.get("planned") is True, f"{tool_name} confirm failed: {r2}"
    return r2


def test_v40_dem_blueprint_defers_grading_and_earthworks_capex_until_construction(tmp_path):
    """On a sloped Valley DEM, 2D Blueprint Mode must NOT grade terrain or charge earthworks CAPEX
    until after approval and staged construction; Undo & pre-approval Save/Load stay 100% lossless."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}, "terrain": {"mode": "dem", "dem_path": "sample"}})
    w = World(cfg)
    orig_heights = w.sim.terrain.heights.copy()
    assert tools.set_blueprint_mode(w, enabled=True)["ok"]

    # Stage Pit, Dump, Stockpile, Auto-Roads, Plant, TSF, Pond in Blueprint Mode on sloped Valley DEM
    _stage(w, "propose_pit", x=155, y=150, width=80, length=70, depth=20)
    _stage(w, "propose_dump", x=320, y=240, width=85, length=75, lift_height=10)
    _stage(w, "propose_stockpile", x=320, y=135, width=75, length=70, lift_height=10)
    _stage(w, "propose_auto_roads")
    _stage(w, "propose_plant", x=190, y=285, width=65, length=45, route="cil", throughput_tpd=4000)
    _stage(w, "propose_tsf", x=45, y=260, width=105, length=85, dam_height_m=15)
    _stage(w, "propose_water_pond", x=215, y=40, width=55, length=45, kind="contact_pond", depth_m=4.5)

    # STRICT PRE-APPROVAL GATE ON DEM:
    # 1. Zero terrain cells modified!
    assert np.array_equal(w.sim.terrain.heights, orig_heights), "DEM terrain was graded before Blueprint approval!"
    # 2. Zero earthworks or build CAPEX charged!
    assert w.sim.earthworks_capex_usd == pytest.approx(0.0, abs=1e-6)
    assert w.sim.economics()["capex_usd"] == pytest.approx(0.0, abs=1e-6)

    # Undo the temporary pond -> DEM stays untouched and pond vanishes cleanly
    r_undo = tools.remove_blueprint_task(w)
    assert r_undo["ok"] is True and r_undo["removed_task"]["kind"] == "water_pond"
    assert len(w.layout.water_ponds) == 0
    assert np.array_equal(w.sim.terrain.heights, orig_heights)

    # Save & Load BEFORE approving -> preserves Blueprint Mode, $0 CAPEX, untouched DEM
    save.save_project(w, "v40_dem_bp_preapprove", tmp_path)
    w2 = World(cfg)
    save.load_project(w2, "v40_dem_bp_preapprove", tmp_path)
    assert w2.sim.blueprint.mode is True
    assert w2.sim.blueprint.snapshot()["built_tasks"] == 0
    assert w2.sim.blueprint.snapshot()["unapproved_tasks"] == w.sim.blueprint.snapshot()["unapproved_tasks"]
    assert w2.sim.economics()["capex_usd"] == pytest.approx(0.0, abs=1e-6)
    assert np.array_equal(w2.sim.terrain.heights, orig_heights)

    # Advancing 48 h before approval STILL grades nothing and spends $0!
    w2.advance(48 * 3600)
    assert np.array_equal(w2.sim.terrain.heights, orig_heights)
    assert w2.sim.economics()["capex_usd"] == pytest.approx(0.0, abs=1e-6)

    # Now Approve & Build -> staged construction physically grades valley pads & roads!
    assert tools.assign_excavator(w2, pit_id=1, dump_id=1, stockpile_id=2)["ok"]
    assert tools.set_fleet(w2, count=3)["ok"]
    w2.sim.auto_blast = True
    assert tools.approve_blueprint(w2, start_sim=False)["ok"]
    w2.advance(10 * 24 * 3600)

    bp_done = w2.sim.blueprint.snapshot()
    assert bp_done["built_tasks"] == bp_done["total_tasks"]
    assert not np.array_equal(w2.sim.terrain.heights, orig_heights), "Expected DEM pads/roads graded during construction"
    assert w2.sim.earthworks_cut_m3 > 0.0 and w2.sim.earthworks_capex_usd > 0.0
    assert w2.sim.dug_t > 10000.0
    assert w2.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-4)
    assert w2.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-3)
