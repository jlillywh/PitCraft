"""Stage V32 Verification: DEM-Aware Pit Shell Optimizer, Lane Cutoff Curve & Blueprint Mentor In-Place Rock Integrity.

Verifies:
1. ``surface_k_grid(bm, terrain)`` is 100% element-for-element equivalent to
   ``subsurface.in_place_block_mask(bm, terrain)`` across flat ground, hilly DEMs, and excavated pits.
2. On a sloped/valley DEM (``sample_valley.asc``), ``optimize_pit_shell`` & ``_evaluate_pit_shell``
   mine ZERO air blocks (down from 49.8% empty sky), match an independent in-place bench loop to
   < $1, remain 100% invariant to anomalies in eroded sky blocks, and stay bit-for-bit identical on
   flat terrain.
3. ``optimize_cutoff_grade`` on a Valley DEM preserves strict ore/grade monotonicity, optimal NPV
   selection, and exact sky-block invariance.
4. ``mentor._rect_ore_tonnes`` and ``review_mine_blueprint`` Rule 1 (``ore_sterilization``) ignore
   eroded air above a valley waste dump and accurately flag real 0-30 m subsurface ore beneath it.
"""
from __future__ import annotations

import math

import numpy as np
import pytest

from mine import tools
from mine.mentor import _rect_ore_tonnes, review_mine_blueprint
from mine.optimize import (
    _block_revenue_per_t,
    _economic_params,
    _evaluate_pit_shell,
    optimize_cutoff_grade,
    optimize_pit_shell,
    surface_k_grid,
)
from mine.subsurface import in_place_block_mask
from mine.world import World


def test_v32_surface_k_grid_exact_equivalence_to_in_place_block_mask():
    """kz >= surface_k_grid(bm, terrain) must match in_place_block_mask bit-for-bit on flat, DEM & excavated pits."""
    # Flat ground -> returns None (equivalent to k_surf == 0 everywhere, all blocks in place)
    w_flat = World()
    assert surface_k_grid(w_flat.sim.block_model, w_flat.sim.terrain) is None
    assert bool(in_place_block_mask(w_flat.sim.block_model, w_flat.sim.terrain).all())

    # Sloped Valley DEM -> non-zero k_surf matching in_place_block_mask everywhere
    w_dem = World()
    assert tools.load_dem(w_dem, "sample")["ok"]
    bm = w_dem.sim.block_model
    t = w_dem.sim.terrain
    k_surf = surface_k_grid(bm, t)
    assert k_surf is not None and int(k_surf.max()) >= 6
    in_place = in_place_block_mask(bm, t)
    kz_axis = np.arange(bm.nz, dtype=np.int64)[:, None, None]
    reconstructed = kz_axis >= k_surf[None, :, :]
    assert np.array_equal(reconstructed, in_place)

    # Excavated pit on flat ground -> lowers local surf_z and raises k_surf identically to in_place_block_mask
    w_flat.sim.terrain.heights[150:210, 150:210] -= 15.0
    k_pit = surface_k_grid(w_flat.sim.block_model, w_flat.sim.terrain)
    assert k_pit is not None and int(k_pit.max()) == 3
    in_place_pit = in_place_block_mask(w_flat.sim.block_model, w_flat.sim.terrain)
    kz_flat = np.arange(w_flat.sim.block_model.nz, dtype=np.int64)[:, None, None]
    assert np.array_equal(kz_flat >= k_pit[None, :, :], in_place_pit)


def test_v32_dem_pit_optimizer_excludes_air_blocks_and_matches_hand_calc():
    """DEM pit optimizer must count only in-place rock beneath local terrain, match hand calc, and ignore sky."""
    w = World()
    assert tools.load_dem(w, "sample")["ok"]
    bm = w.sim.block_model
    t = w.sim.terrain
    in_place = in_place_block_mask(bm, t)
    k_surf = surface_k_grid(bm, t)
    assert k_surf is not None

    res = tools.optimize_pit_and_cutoff(w, max_depth_m=40.0)
    assert res["ok"]
    ult = res["pit_optimization"]["ultimate_shell"]
    assert ult["ore_tonnes"] > 0.0 and ult["net_value_usd"] > 0.0

    # Independent hand calculation of the exact returned ultimate shell using only in-place blocks
    p = _economic_params(w.cfg, bm)
    bxy, bz = bm.block_xy, bm.block_z
    block_t = bxy * bxy * bz * p["density"]
    setback_cells = (p["bench_h"] / math.tan(math.radians(p["batter_deg"])) + p["berm_m"]) / bxy
    ix0 = int(round(ult["rect"][0] / bxy))
    iy0 = int(round(ult["rect"][1] / bxy))
    nx_w = int(round(ult["rect"][2] / bxy))
    ny_l = int(round(ult["rect"][3] / bxy))
    nz_d = int(round(ult["depth_m"] / bz))
    rev_grid = _block_revenue_per_t(bm, p, rf=1.0)
    co = float(w.sim.cutoff_grade_gt)

    hand_ore = 0.0
    hand_waste = 0.0
    hand_rev = 0.0
    hand_cost = 0.0
    for k_loc in range(nz_d):
        inset = int(round(k_loc * setback_cells))
        for jy in range(iy0 + inset, iy0 + ny_l - inset):
            for ix in range(ix0 + inset, ix0 + nx_w - inset):
                kz = int(k_surf[jy, ix]) + k_loc
                if kz >= bm.nz:
                    continue
                # Every single block counted MUST be real in-place rock (zero air blocks!)
                assert bool(in_place[kz, jy, ix]), f"Counted air block at ({kz}, {jy}, {ix})"
                g = float(bm.grades_gt[kz, jy, ix])
                r = float(rev_grid[kz, jy, ix])
                hand_cost += block_t * p["mine_cost_t"]
                if g >= co and r > p["proc_cost_t"]:
                    hand_ore += block_t
                    hand_rev += block_t * r
                    hand_cost += block_t * p["proc_cost_t"]
                else:
                    hand_waste += block_t

    assert ult["ore_tonnes"] == pytest.approx(hand_ore, abs=1.0)
    assert ult["waste_tonnes"] == pytest.approx(hand_waste, abs=1.0)
    assert ult["revenue_usd"] == pytest.approx(hand_rev, abs=1.0)
    assert ult["cost_usd"] == pytest.approx(hand_cost, abs=1.0)
    assert ult["net_value_usd"] == pytest.approx(hand_rev - hand_cost, abs=1.0)

    # Inject 99 g/t fake gold ONLY into eroded air blocks (~in_place): optimizer must be 100% invariant!
    sky_mask = ~in_place
    assert int(sky_mask.sum()) > 10_000
    bm.grades["Au"][sky_mask] = 99.0
    bm.grades_gt[sky_mask] = 99.0
    res_sky = tools.optimize_pit_and_cutoff(w, max_depth_m=40.0)
    assert res_sky["pit_optimization"]["ultimate_shell"] == ult
    assert res_sky["pit_optimization"]["starter_shell"] == res["pit_optimization"]["starter_shell"]

    # Flat-terrain bit-for-bit parity between terrain=None and terrain=t_flat
    w_flat = World()
    opt_none = optimize_pit_shell(w_flat.sim.block_model, w_flat.cfg, max_depth_m=35.0, terrain=None)
    opt_flat = optimize_pit_shell(w_flat.sim.block_model, w_flat.cfg, max_depth_m=35.0, terrain=w_flat.sim.terrain)
    assert opt_flat == opt_none


def test_v32_dem_cutoff_curve_monotonicity_and_sky_invariance():
    """Lane NPV cutoff curve on a Valley DEM must stay monotonic and invariant to eroded sky blocks."""
    w = World()
    assert tools.load_dem(w, "sample")["ok"]
    bm = w.sim.block_model
    t = w.sim.terrain
    in_place = in_place_block_mask(bm, t)

    co_before = optimize_cutoff_grade(bm, w.cfg, depth_m=35.0, terrain=t)
    curve = co_before["curve"]
    assert len(curve) == 8
    ores = [pt["ore_tonnes"] for pt in curve]
    grades = [pt["avg_grade"] for pt in curve if pt["ore_tonnes"] > 0.0]
    assert all(ores[i] >= ores[i + 1] for i in range(len(ores) - 1))
    assert all(grades[i] <= grades[i + 1] + 1e-6 for i in range(len(grades) - 1))
    assert co_before["optimal_npv_usd"] == max(pt["npv_usd"] for pt in curve)

    # Corrupt eroded sky blocks with 80 g/t gold -> cutoff curve must remain bit-for-bit identical
    bm.grades["Au"][~in_place] = 80.0
    bm.grades_gt[~in_place] = 80.0
    co_after = optimize_cutoff_grade(bm, w.cfg, depth_m=35.0, terrain=t)
    assert co_after == co_before


def test_v32_dem_mentor_ore_sterilization_ignores_sky_and_counts_subsurface_rock():
    """Mentor Rule 1 (ore_sterilization) on a DEM must ignore air above a valley dump and catch deep rock below it."""
    w = World()
    assert tools.load_dem(w, "sample")["ok"]
    bm = w.sim.block_model
    t = w.sim.terrain
    in_place = in_place_block_mask(bm, t)
    k_surf = surface_k_grid(bm, t)
    assert k_surf is not None

    # Find a deep valley location where at least 6 vertical blocks (30 m) above surface are eroded sky!
    jy_v, ix_v = np.unravel_index(int(np.argmax(k_surf[4:-6, 4:-6])), k_surf[4:-6, 4:-6].shape)
    jy_v += 4
    ix_v += 4
    assert int(k_surf[jy_v, ix_v]) >= 6, "Expected a valley location >= 30 m below max DEM elevation"
    dx0 = float(ix_v * bm.block_xy - 20.0)
    dy0 = float(jy_v * bm.block_xy - 20.0)
    rect = (max(20.0, dx0), max(20.0, dy0), 50.0, 50.0)
    assert tools.propose_dump(w, x=rect[0], y=rect[1], width=rect[2], length=rect[3])["ok"]
    assert tools.confirm_build(w)["ok"]
    # Stack a full lift of waste onto the dump to verify Mentor uses natural pad base (terrain.original), not rising dump crest!
    w.layout.dumps[1].place(15_000.0, tonnes=30_000.0)
    k_pad = surface_k_grid(bm, t, use_original=True)
    assert k_pad is not None
    kz_axis = np.arange(bm.nz, dtype=np.int64)[:, None, None]
    sky_above_pad = kz_axis < k_pad[None, :, :]

    # Case A: Barren in-place rock, but 10 g/t gold in eroded SKY blocks above the valley dump pad
    bm.grades_gt[:] = 0.05
    bm.grades["Au"][:] = 0.05
    bm.grades_gt[sky_above_pad] = 10.0
    bm.grades["Au"][sky_above_pad] = 10.0
    assert _rect_ore_tonnes(bm, w.sim.density, w.sim.cutoff_grade_gt, rect, terrain=t) == 0.0
    rev_a = review_mine_blueprint(w)
    assert not any(f["rule"] == "ore_sterilization" for f in rev_a["findings"])

    # Case B: Real 3.5 g/t gold in the 0-30 m subsurface rock horizon strictly BENEATH the valley dump
    # (which sits at kz = k_pad..k_pad+3, completely below the old flat [:6] slice!)
    ix0 = int(math.floor(rect[0] / bm.block_xy))
    iy0 = int(math.floor(rect[1] / bm.block_xy))
    ix1 = int(math.ceil((rect[0] + rect[2]) / bm.block_xy))
    iy1 = int(math.ceil((rect[1] + rect[3]) / bm.block_xy))
    expected_blocks = 0
    for jy in range(iy0, iy1):
        for ix in range(ix0, ix1):
            ks = int(k_pad[jy, ix])
            for kz in range(ks, min(bm.nz, ks + 4)):
                bm.grades_gt[kz, jy, ix] = 3.5
                bm.grades["Au"][kz, jy, ix] = 3.5
                expected_blocks += 1

    expected_t = expected_blocks * (bm.block_xy * bm.block_xy * bm.block_z * w.sim.density)
    got_t = _rect_ore_tonnes(bm, w.sim.density, w.sim.cutoff_grade_gt, rect, terrain=t)
    assert got_t == pytest.approx(expected_t, abs=1.0)
    assert got_t >= 20_000.0
    rev_b = review_mine_blueprint(w)
    assert any(f["rule"] == "ore_sterilization" for f in rev_b["findings"])
