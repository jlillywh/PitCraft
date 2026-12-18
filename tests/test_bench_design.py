"""Tests for Phase 3 Task 1: Bench design (stepped walls)."""
from __future__ import annotations

import math

import numpy as np
import pytest

from mine import tools
from mine.config import load_config
from mine.haulage import MineSim
from mine.terrain import Pit, Terrain, bench_setback
from mine.world import World

TOL = 1e-6


def test_config_pit_design_and_demo_pit_defaults():
    cfg = load_config()
    pd = cfg["pit_design"]
    assert pd["bench_height_m"] == pytest.approx(5.0)
    assert pd["batter_angle_deg"] == pytest.approx(70.0)
    assert pd["berm_width_m"] == pytest.approx(4.0)
    assert pd["ramp"] is True

    demo = cfg["pit"]
    assert demo["batter_angle_deg"] == pytest.approx(90.0)
    assert demo["berm_width_m"] == pytest.approx(0.0)
    assert demo["ramp"] is False


def test_bench_setback_formula_and_validation():
    assert bench_setback(5.0, 90.0, 0.0) == 0.0
    assert bench_setback(5.0, 90.0, 6.0) == pytest.approx(6.0)
    assert bench_setback(5.0, 45.0, 1.0) == pytest.approx(6.0)
    assert bench_setback(5.0, 70.0, 4.0) == pytest.approx(5.0 / math.tan(math.radians(70.0)) + 4.0)

    with pytest.raises(ValueError):
        bench_setback(5.0, 0.0, 4.0)
    with pytest.raises(ValueError):
        bench_setback(5.0, 95.0, 4.0)
    with pytest.raises(ValueError):
        bench_setback(5.0, 70.0, -1.0)


def test_stepped_pit_100x80x15_design_volume_within_one_ring():
    """100 x 80 x 15 m pit (5 m benches, s = 6 m) has continuous stepped volume
    (100*80 + 88*68 + 76*56) * 5 = 91,200 m3.

    Tolerance explanation: each bench is discretized on a 1 m grid using cell
    centres at (i + 0.5, j + 0.5). Depending on whether the inset distance k * s
    falls on a cell edge or cell centre, each inset bench (k >= 1) can gain or
    lose at most one perimeter ring of cells relative to the continuous inset
    rectangle (W - 2*k*s) x (L - 2*k*s). For a bench of sides w_k x l_k on a
    1 m grid, one perimeter ring is 2 * (w_k + l_k) cells (<= 2*(88+68) = 312
    cells on bench 1 and <= 2*(76+56) = 264 cells on bench 2, i.e. 2,880 m3
    across the inset benches).
    """
    expected = (100 * 80 + 88 * 68 + 76 * 56) * 5.0
    one_ring_tol_m3 = (2 * (88 + 68) + 2 * (76 + 56)) * 5.0

    # Grid-aligned origin (x=20, y=20) with batter=45 deg, berm=1 m => s = 5/tan(45) + 1 = 6 m.
    terrain = Terrain(200, 160, 1.0, 100.0)
    pit = Pit(
        terrain, 20, 20, 100, 80, depth=15, bench_height=5,
        start_xy=(125, 60), batter_angle_deg=45.0, berm_width_m=1.0,
    )
    assert pit.setback == pytest.approx(6.0)
    assert pit.n_benches == 3
    assert abs(pit.design_volume_m3 - expected) <= one_ring_tol_m3
    # On integer-aligned 1 m cells with integer s = 6 m, it matches exact 91,200 m3.
    assert pit.design_volume_m3 == pytest.approx(expected, abs=TOL)

    # Half-cell shifted origin (x=20.5, y=20.5): still within one ring of cells.
    terrain_shifted = Terrain(200, 160, 1.0, 100.0)
    pit_shifted = Pit(
        terrain_shifted, 20.5, 20.5, 100, 80, depth=15, bench_height=5,
        start_xy=(125.5, 60.5), batter_angle_deg=45.0, berm_width_m=1.0,
    )
    assert abs(pit_shifted.design_volume_m3 - expected) <= one_ring_tol_m3


def test_mining_out_stepped_pit_leaves_stepped_cross_section_and_exact_volume():
    terrain = Terrain(200, 160, 1.0, 100.0)
    x0, y0, w, l = 20, 20, 100, 80
    pit = Pit(
        terrain, x0, y0, w, l, depth=15, bench_height=5,
        start_xy=(x0 + w + 5, y0 + l / 2),
        batter_angle_deg=45.0, berm_width_m=1.0,  # s = 6 m
    )
    design = pit.design_volume_m3
    dug = 0.0
    while not pit.complete:
        dug += pit.dig(413.0)

    assert dug == pytest.approx(design, abs=TOL)
    assert pit.removed_bank_m3 == pytest.approx(design, abs=TOL)
    assert -terrain.volume_change(pit.cells) == pytest.approx(design, abs=TOL)
    assert -terrain.volume_change() == pytest.approx(design, abs=TOL)
    assert pit.dig(100.0) == 0.0

    # East-west cross-section through the middle of the pit (j = y0 + l // 2 = 60).
    mid_j = y0 + l // 2
    ew = terrain.heights[mid_j, :]
    assert np.allclose(ew[:x0], 100.0)
    assert np.allclose(ew[x0 : x0 + 6], 95.0)
    assert np.allclose(ew[x0 + 6 : x0 + 12], 90.0)
    assert np.allclose(ew[x0 + 12 : x0 + w - 12], 85.0)
    assert np.allclose(ew[x0 + w - 12 : x0 + w - 6], 90.0)
    assert np.allclose(ew[x0 + w - 6 : x0 + w], 95.0)
    assert np.allclose(ew[x0 + w :], 100.0)

    # North-south cross-section through the middle of the pit (i = x0 + w // 2 = 70).
    mid_i = x0 + w // 2
    ns = terrain.heights[:, mid_i]
    assert np.allclose(ns[:y0], 100.0)
    assert np.allclose(ns[y0 : y0 + 6], 95.0)
    assert np.allclose(ns[y0 + 6 : y0 + 12], 90.0)
    assert np.allclose(ns[y0 + 12 : y0 + l - 12], 85.0)
    assert np.allclose(ns[y0 + l - 12 : y0 + l - 6], 90.0)
    assert np.allclose(ns[y0 + l - 6 : y0 + l], 95.0)
    assert np.allclose(ns[y0 + l :], 100.0)


def test_narrow_pit_ends_early_when_bench_has_no_cells():
    terrain = Terrain(100, 100, 1.0, 100.0)
    # 20 x 20 pit, depth 25 m, bench 5 m, s = 6 m:
    # bench 0: 20x20 (400 cells); bench 1: 8x8 (64 cells); bench 2 (inset 12): 0 cells -> stops at 2 benches.
    pit = Pit(
        terrain, 10, 10, 20, 20, depth=25, bench_height=5,
        start_xy=(35, 20), batter_angle_deg=45.0, berm_width_m=1.0,
    )
    assert pit.n_benches == 2
    expected = (20 * 20 + 8 * 8) * 5.0
    assert pit.design_volume_m3 == pytest.approx(expected, abs=TOL)

    dug = 0.0
    while not pit.complete:
        dug += pit.dig(250.0)
    assert dug == pytest.approx(expected, abs=TOL)
    assert -terrain.volume_change() == pytest.approx(expected, abs=TOL)
    assert pit.floor_elevation() == pytest.approx(90.0, abs=TOL)
    assert terrain.heights.min() == pytest.approx(90.0, abs=TOL)


def test_non_multiple_depth_and_set_start_on_stepped_pit():
    terrain = Terrain(200, 160, 1.0, 100.0)
    # 100 x 80 x 12 m with bench_height=5, s=6 -> bench thicknesses 5, 5, 2.
    pit = Pit(
        terrain, 20, 20, 100, 80, depth=12, bench_height=5,
        start_xy=(70, 60), batter_angle_deg=45.0, berm_width_m=1.0,
    )
    expected = (100 * 80 * 5) + (88 * 68 * 5) + (76 * 56 * 2)
    assert pit.design_volume_m3 == pytest.approx(expected, abs=TOL)

    # Re-order from east loading point before digging starts.
    pit.set_start((125, 60))
    assert pit.design_volume_m3 == pytest.approx(expected, abs=TOL)
    first_x, _ = terrain.cell_center(pit.current_cell())
    assert first_x > 118.0  # starts at east edge

    dug = 0.0
    while not pit.complete:
        dug += pit.dig(1000.0)
    assert dug == pytest.approx(expected, abs=TOL)
    assert terrain.heights.min() == pytest.approx(88.0, abs=TOL)


def test_demo_pit_volume_and_vertical_walls_unchanged():
    sim = MineSim(load_config())
    assert sim.pit.batter_angle_deg == pytest.approx(90.0)
    assert sim.pit.berm_width_m == pytest.approx(0.0)
    assert sim.pit.ramp is False
    assert sim.pit.setback == 0.0
    assert sim.pit.n_benches == 3
    assert sim.pit.design_volume_m3 == pytest.approx(72_000.0, abs=TOL)


def test_propose_pit_uses_pit_design_defaults_and_optional_batter_berm():
    world = World(load_config())

    # Default [pit_design]: bench_height=5, batter=70 deg, berm=4 m, ramp=True.
    r = tools.propose_pit(world, x=50, y=50, width=100, length=80, depth=15)
    assert r["ok"]
    p = r["proposal"]
    assert p["batter_angle_deg"] == pytest.approx(70.0)
    assert p["berm_width_m"] == pytest.approx(4.0)
    assert p["bench_height"] == pytest.approx(5.0)
    assert p["ramp"] is True
    # Stepped volume must be strictly less than rectangular box 100*80*15 = 120,000 m3.
    assert p["design_volume_m3"] < 100 * 80 * 15
    assert p["design_tonnes"] == pytest.approx(p["design_volume_m3"] * world.sim.density)
    assert f"{p['design_tonnes']:,.0f} t" in r["message"]

    # Confirm builds the pit with matching stepped design_volume_m3.
    res = tools.confirm_build(world)
    assert res["ok"]
    built = world.layout.pits[res["id"]]
    assert built.batter_angle_deg == pytest.approx(70.0)
    assert built.berm_width_m == pytest.approx(4.0)
    assert built.ramp is True
    assert built.design_volume_m3 == pytest.approx(p["design_volume_m3"], abs=TOL)
    lay_pit = world.sim.layout()["pits"][0]
    assert lay_pit["batter_angle_deg"] == pytest.approx(70.0)
    assert lay_pit["berm_width_m"] == pytest.approx(4.0)

    # Explicit batter_angle_deg & berm_width_m override (s = 6 m => 91,200 m3, 246,240 t).
    r2 = tools.propose_pit(
        world, x=200, y=50, width=100, length=80, depth=15,
        batter_angle_deg=45.0, berm_width_m=1.0,
    )
    assert r2["ok"]
    assert r2["proposal"]["design_volume_m3"] == pytest.approx(91_200.0, abs=TOL)
    assert r2["proposal"]["design_tonnes"] == pytest.approx(91_200.0 * world.sim.density, abs=TOL)
    assert "246,240 t" in r2["message"]

    # Invalid batter / berm rejected without clobbering existing pending proposal.
    assert not tools.propose_pit(world, x=350, y=50, width=40, length=40, depth=10, batter_angle_deg=0)["ok"]
    assert not tools.propose_pit(world, x=350, y=50, width=40, length=40, depth=10, batter_angle_deg=95)["ok"]
    assert not tools.propose_pit(world, x=350, y=50, width=40, length=40, depth=10, berm_width_m=-2)["ok"]
    assert world.pending == r2["proposal"]


def test_stepped_pit_full_haulage_cycle_closes_mass_and_volume_balance():
    world = World(load_config())
    # Small 30 x 30 x 10 m stepped pit with s = 6 m (bench 0: 30x30, bench 1: 18x18).
    assert tools.propose_pit(
        world, x=50, y=150, width=30, length=30, depth=10,
        bench_height=5, batter_angle_deg=45.0, berm_width_m=1.0,
    )["ok"]
    assert tools.confirm_build(world)["ok"]

    assert tools.propose_dump(world, x=200, y=130, width=80, length=80, lift_height=10)["ok"]
    assert tools.confirm_build(world)["ok"]

    assert tools.propose_haul_road(world, [[85, 165], [195, 165]])["ok"]
    assert tools.confirm_build(world)["ok"]

    assert tools.assign_excavator(world, 1, 1)["ok"]
    world.advance(24 * 3600)

    sim = world.sim
    pit = world.layout.pits[1]
    dump = world.layout.dumps[1]
    expected_bank_m3 = (30 * 30 + 18 * 18) * 5.0
    expected_t = expected_bank_m3 * sim.density

    assert pit.complete
    assert pit.design_volume_m3 == pytest.approx(expected_bank_m3, abs=TOL)
    assert sim.dug_t == pytest.approx(expected_t, abs=1e-4)
    assert sim.dumped_t == pytest.approx(expected_t, abs=1e-4)
    assert abs(sim.mass_balance()["error_t"]) < TOL
    assert -sim.terrain.volume_change(pit.cells) == pytest.approx(expected_bank_m3, abs=1e-4)
    assert sim.terrain.volume_change(dump.cells) == pytest.approx(expected_bank_m3 * sim.swell, abs=1e-4)

    # Cross-section across middle of pit confirms stepped profile (100 -> 95 -> 90 -> 95 -> 100).
    row = sim.terrain.heights[165, :]
    assert np.allclose(row[48:50], 100.0)
    assert np.allclose(row[50:56], 95.0)
    assert np.allclose(row[56:74], 90.0)
    assert np.allclose(row[74:80], 95.0)
    assert np.allclose(row[80:82], 100.0)
