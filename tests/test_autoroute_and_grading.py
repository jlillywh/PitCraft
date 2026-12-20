"""Tests for 3D terrain-aware haul road auto-routing and non-flat cut/fill pad & road grading."""
from __future__ import annotations

import numpy as np
import pytest

from mine import commands, tools
from mine.config import load_config, merged
from mine.world import World


def _build(w: World, fn, **kwargs) -> dict:
    r1 = fn(w, **kwargs)
    assert r1["ok"], f"Propose failed: {r1}"
    r2 = tools.confirm_build(w)
    assert r2["ok"], f"Confirm failed: {r2}"
    return r2


def test_auto_route_connects_entire_mine_avoiding_obstacles_on_flat_ground():
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    _build(w, tools.propose_pit, x=155, y=150, width=90, length=80, depth=20)
    _build(w, tools.propose_topsoil_stockpile, x=50, y=155, width=70, length=60, lift_height=5)
    _build(w, tools.propose_dump, x=330, y=260, width=100, length=90, lift_height=10)
    _build(w, tools.propose_stockpile, x=330, y=140, width=80, length=80, lift_height=10)
    _build(w, tools.propose_paf_dump, x=330, y=30, width=80, length=75, lift_height=10)
    _build(w, tools.propose_plant, x=200, y=290, width=70, length=45, route="cil")
    _build(w, tools.propose_tsf, x=45, y=265, width=115, length=95, dam_height_m=15)
    # Place a Contact Water Pond directly between Pit and PAF Dump to verify obstacle avoidance!
    _build(w, tools.propose_water_pond, x=260, y=60, width=45, length=45, kind="contact_pond", depth_m=4.0)

    # Zero manual roads -> auto-route the entire mine network in 1 call!
    rp = tools.propose_auto_roads(w)
    assert rp["ok"] is True
    assert rp["proposal"]["type"] == "auto_roads"
    assert rp["proposal"]["count"] == 4
    assert rp["proposal"]["max_grade_pct"] == pytest.approx(0.0, abs=0.1)

    # Confirm builds all 4 haul roads cleanly
    rc = tools.confirm_build(w)
    assert rc["ok"] is True
    assert len(rc["ids"]) == 4

    # Verify every destination is now road-connected to Pit 1
    for did in (1, 2, 3, 4):
        assert w.layout.route_between(1, did) is not None, f"Pit 1 not connected to Dump {did}"

    # Verify no auto-routed road crosses the Water Pond, Plant, or TSF footprint
    obstacles = [w.layout.plants[1].rect, w.layout.tsfs[1].rect, w.layout.water_ponds[1].rect]
    for road in rp["proposal"]["roads"]:
        pts = road["points"]
        for a, b in zip(pts[:-1], pts[1:]):
            for rx, ry, rw, rl in obstacles:
                # Sample points along segment
                for u in np.linspace(0.0, 1.0, 11):
                    px = a[0] + u * (b[0] - a[0])
                    py = a[1] + u * (b[1] - a[1])
                    assert not (rx + 0.5 < px < rx + rw - 0.5 and ry + 0.5 < py < ry + rl - 0.5), (
                        f"Auto-routed road {road['label']} clipped obstacle ({rx},{ry},{rw},{rl}) at ({px},{py})"
                    )

    # Full mine assignment, topsoil stripping & overburden work cleanly on the auto-routed network!
    assert tools.assign_excavator(w, pit_id=1, dump_id=2, stockpile_id=3, paf_dump_id=4)["ok"]
    assert tools.strip_topsoil(w, pit_id=1)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(6 * 3600)
    assert w.sim.dug_t > 2000
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-6)
    assert w.sim.mass_balance()["topsoil_balance_error_t"] == pytest.approx(0.0, abs=1e-6)


def test_non_flat_valley_dem_grades_level_work_pads_and_terrain_aware_roads():
    w = World(merged(load_config(), {"scenario": {"start": "bare"}, "terrain": {"dem_path": "sample"}}))
    assert w.sim.terrain.original.max() - w.sim.terrain.original.min() > 25.0

    # Build Pit and sloped work pads on the 40 m relief Valley DEM
    _build(w, tools.propose_pit, x=155, y=150, width=80, length=70, depth=20)
    r_ts = _build(w, tools.propose_topsoil_stockpile, x=55, y=155, width=60, length=55, lift_height=5)
    r_wd = _build(w, tools.propose_dump, x=320, y=240, width=90, length=80, lift_height=10)
    r_pl = _build(w, tools.propose_plant, x=190, y=280, width=60, length=40, route="cil")

    # Non-flat terrain work pads must be graded dead-level with tracked earthworks CAPEX!
    assert r_ts["grading"]["graded"] is True
    assert r_wd["grading"]["graded"] is True
    assert r_pl["grading"]["graded"] is True
    assert w.sim.earthworks_cut_m3 > 0
    assert w.sim.earthworks_fill_m3 > 0
    assert w.sim.earthworks_capex_usd > 0

    for did in (1, 2):
        cells = w.layout.dumps[did].cells
        zs = w.sim.terrain.flat[cells]
        assert float(zs.max() - zs.min()) < 1e-4, f"Dump {did} work pad not leveled on Valley DEM!"

    # Auto-route haul roads via typed command across the Valley DEM
    msg = commands.run_command(w, "auto roads")
    assert "proposed 2 terrain-aware haul road" in msg.lower()
    rc = tools.confirm_build(w)
    assert rc["ok"] is True
    assert rc["earthworks_m3"] > 0

    # Assign, strip topsoil, strip OB, mine & verify exact mass/volume/topsoil balance on graded DEM!
    assert tools.assign_excavator(w, pit_id=1, dump_id=2)["ok"]
    assert tools.strip_topsoil(w, pit_id=1)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(6 * 3600)
    mb = w.sim.mass_balance()
    assert mb["error_t"] == pytest.approx(0.0, abs=1e-6)
    assert mb["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-6)
    assert mb["topsoil_balance_error_t"] == pytest.approx(0.0, abs=1e-6)
    # Dump terrain volume change must match loose volume identically on the graded pad!
    d2 = w.layout.dumps[2]
    assert w.sim.terrain.volume_change(d2.cells) == pytest.approx(d2.placed_loose_m3, abs=0.2)
