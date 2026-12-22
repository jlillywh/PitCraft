"""Stage V30 Verification: DEM Drillhole & 3D IDW Elevation Alignment, Topsoil Stripping & Blasting Lifecycle.

Verifies:
1. Drillholes on sloped/valley DEMs sample actual rock at ``collar_z - d_mid`` (never mid-air above
   the collar at ``ground_elevation_m - d_mid``) and match ``BlockModel.grade_at/domain_at`` exactly.
2. 3D IDW resource estimation on a real DEM maps every drill sample via ``z_mid`` into the
   block-model elevation frame so valley holes support in-place subsurface blocks and infill
   drilling strictly reduces RMSE.
3. Mixing ``Pit.strip_topsoil_step``, ``strip_topsoil_lane_band``, and ``strip_topsoil`` never
   double-strips cells; live progressive topsoil stripping + mid-strip flush conserves 100% of
   topsoil mass and pit bank volume.
4. Free-dig overburden (zero ANFO) + ``blast_strip`` + ``blast_pit`` at varying powder factors
   reconcile exactly against independent hand calculations for ``explosives_kg``, explosives cost,
   ANFO Scope 1 CO2e, and pit bank-volume conservation.
"""
from __future__ import annotations

import numpy as np
import pytest

from mine import tools
from mine.config import load_config
from mine.subsurface import build_orebody_payload, in_place_block_mask, interpolate_drillholes_idw
from mine.terrain import Pit, Terrain
from mine.world import World


def test_v30_dem_drillhole_samples_actual_collar_elevation_not_sky():
    """On a hilly/valley DEM, every drillhole interval must assay rock below collar_z, never mid-air."""
    w = World()
    res = tools.load_dem(w, "sample")
    assert res["ok"]

    t = w.sim.terrain
    bm = w.sim.block_model
    assert t.heights.max() - t.heights.min() > 30.0
    assert abs(bm.ground_elevation_m - float(t.original.max())) < 1e-6

    # Pick a valley point (well below max DEM elevation), a ridge point, and both ore zones
    j_min, i_min = np.unravel_index(np.argmin(t.heights), t.heights.shape)
    j_max, i_max = np.unravel_index(np.argmax(t.heights), t.heights.shape)
    test_points = [
        ((i_min + 0.5) * t.cell, (j_min + 0.5) * t.cell),
        ((i_max + 0.5) * t.cell, (j_max + 0.5) * t.cell),
    ] + [(z.cx, z.cy) for z in bm.zones]

    valley_checked = 0
    for x, y in test_points:
        r = tools.drill(w, x=float(x), y=float(y), depth_m=30.0)
        assert r["ok"], r
        dh = r["drillhole"]
        collar_z = float(dh["collar_z"])
        assert collar_z == pytest.approx(float(t.height_at(x, y)), abs=0.02)
        if bm.ground_elevation_m - collar_z > 10.0:
            valley_checked += 1

        for iv in dh["intervals"]:
            d_mid = 0.5 * (float(iv["from_m"]) + float(iv["to_m"]))
            expected_z = collar_z - d_mid
            # Never sample above the collar in mid-air!
            assert float(iv["z_mid"]) < collar_z
            assert float(iv["z_mid"]) == pytest.approx(expected_z, abs=0.02)
            assert float(iv["grade_gt"]) == pytest.approx(bm.grade_at(x, y, expected_z), abs=0.002)
            assert iv["domain"] == bm.domain_at(x, y, expected_z)
            assert bool(iv["paf"]) == bool(bm.is_paf_at(x, y, expected_z))

    assert valley_checked >= 2


def test_v30_dem_3d_idw_subsurface_alignment_and_infill_convergence():
    """3D IDW on a valley DEM must anchor samples at world elevation z_mid and converge with infill."""
    w = World()
    assert tools.load_dem(w, "sample")["ok"]
    bm = w.sim.block_model
    t = w.sim.terrain
    in_place = in_place_block_mask(bm, t)

    # Drill 4 -> 9 -> 25 grid across the valley & flanks, comparing RMSE on the same in-place ore-zone volume
    z0 = bm.zones[0]
    xs_blk = (np.arange(bm.nx) + 0.5) * bm.block_xy
    ys_blk = (np.arange(bm.ny) + 0.5) * bm.block_xy
    zs_blk = bm.ground_elevation_m - (np.arange(bm.nz) + 0.5) * bm.block_z
    z0_surf = float(t.height_at(z0.cx, z0.cy))
    common_roi = (
        in_place
        & (np.abs(xs_blk[None, None, :] - z0.cx) <= 100.0)
        & (np.abs(ys_blk[None, :, None] - z0.cy) <= 90.0)
        & (zs_blk[:, None, None] >= z0_surf - 35.0)
    )
    assert int(common_roi.sum()) > 100

    def _drill_grid(n_side: int) -> tuple[float, np.ndarray, np.ndarray]:
        w_g = World()
        assert tools.load_dem(w_g, "sample")["ok"]
        xs = np.linspace(80.0, 420.0, n_side)
        ys = np.linspace(70.0, 330.0, n_side)
        for x in xs:
            for y in ys:
                assert tools.drill(w_g, x=float(x), y=float(y), depth_m=40.0)["ok"]
        dhs = list(w_g.sim.mine_layout.drillholes.values())
        g_est, _, _, supp = interpolate_drillholes_idw(w_g.sim.block_model, dhs)
        rmse = float(np.sqrt(np.mean((g_est[common_roi] - w_g.sim.block_model.grades_gt[common_roi]) ** 2)))
        return rmse, g_est, supp

    rmse_4, _, _ = _drill_grid(2)
    rmse_9, _, _ = _drill_grid(3)
    rmse_25, g_est_25, supp_25 = _drill_grid(5)

    # Strict infill convergence on hilly DEM over the common mineralized ROI
    assert rmse_25 < rmse_9 < rmse_4, f"Expected DEM infill convergence: {rmse_4:.3f} -> {rmse_9:.3f} -> {rmse_25:.3f}"

    # Verify a valley ore-zone block directly beneath a drilled valley collar is supported and accurate
    # (Without elevation alignment, a valley collar sample lands ~19 m up in mid-air above terrain!)
    collar_z = z0_surf
    assert bm.ground_elevation_m - collar_z > 15.0  # genuinely in the valley
    assert tools.drill(w, x=float(z0.cx), y=float(z0.cy), depth_m=35.0)["ok"]
    for x in np.linspace(120.0, 380.0, 3):
        for y in np.linspace(100.0, 300.0, 3):
            tools.drill(w, x=float(x), y=float(y), depth_m=35.0)
    dhs_w = list(w.sim.mine_layout.drillholes.values())
    g_est_w, _, _, supp_w = interpolate_drillholes_idw(bm, dhs_w)
    loc = bm._indices_at(z0.cx, z0.cy, collar_z - 7.5)
    assert loc is not None
    kz, jy, ix = loc
    assert bool(in_place[kz, jy, ix]), "Block 7.5 m below valley collar must be in-place"
    assert bool(supp_w[kz, jy, ix]), "Block 7.5 m below valley collar must have 3D IDW support"
    true_g = float(bm.grades_gt[kz, jy, ix])
    est_g = float(g_est_w[kz, jy, ix])
    assert abs(est_g - true_g) < 0.35, f"Valley block IDW mismatch: est={est_g:.3f} vs true={true_g:.3f}"

    # Also verify build_orebody_payload runs cleanly on the DEM with the drilled holes
    payload = build_orebody_payload(w.sim, source="drilled")
    assert payload["ready"] is True
    assert payload["summary"]["in_place_blocks"] > 0
    assert payload["summary"]["total_in_place_blocks"] == int(in_place.sum())


def test_v30_progressive_topsoil_stripping_mixed_step_lane_and_instant_conservation():
    """Mixing strip_topsoil_step/lane/instant never double-strips, and live crew flush conserves 100% mass."""
    # Part A: Pit unit-level zero double-stripping across all 3 topsoil APIs
    t = Terrain(200.0, 200.0, 1.0, 100.0)
    pit = Pit(t, 40.0, 40.0, 40.0, 30.0, depth=15.0, bench_height=5.0, start_xy=(40.0, 55.0))
    h = 0.5
    pit.init_topsoil_lanes((40.0, 55.0), thickness_m=h)
    v1, _ = pit.strip_topsoil_step(120.0, thickness_m=h)
    assert v1 > 0.0
    assert len(pit.topsoil_cell_done) == int(round(v1 / (t.cell_area * h)))
    # Now strip across lane 0 (which overlaps cells already stripped by strip_topsoil_step!)
    v2 = pit.strip_topsoil_lane_band(pit.topsoil_lanes[0], 0.0, 40.0)
    # Finish remaining cells via strip_topsoil()
    v3 = pit.strip_topsoil(thickness_m=h)

    expected_vol = 40.0 * 30.0 * h
    assert pit.topsoil_stripped is True
    assert v1 + v2 + v3 == pytest.approx(expected_vol, abs=1e-6)
    assert pit.topsoil_stripped_m3 == pytest.approx(expected_vol, abs=1e-6)
    assert abs(t.volume_change() + expected_vol) < 1e-6
    assert pit.in_situ_m3 + pit.topsoil_stripped_m3 == pytest.approx(pit.design_volume_m3, abs=1e-6)

    # Part B: Live progressive crew -> mid-strip conservation -> instant flush conservation
    w = World()
    assert tools.set_geology_seed(w, seed_code="AU-EASY-101")["ok"]
    assert tools.propose_pit(w, x=150, y=150, width=60, length=50, depth=15)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_topsoil_stockpile(w, x=30, y=150, width=60, length=50)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, [[150, 175], [90, 175]])["ok"]
    assert tools.confirm_build(w)["ok"]

    sim = w.sim
    start_res = sim.start_topsoil_stripping(1)
    assert start_res["target_bank_m3"] == pytest.approx(60.0 * 50.0 * sim.topsoil_depth_m, abs=1e-3)
    # Run partway through progressive stripping
    sim.run_for(600.0)
    p = sim.mine_layout.pits[1]
    pile = sim.mine_layout.dumps[1]
    assert p.topsoil_stripped_m3 > 0.0
    stripped_t = p.topsoil_stripped_m3 * sim.topsoil_density
    ops = sim.topsoil_ops or {}
    in_transit_t = (
        float(ops.get("windrow_t", 0.0))
        + float(ops.get("loader_bucket_t", 0.0))
        + sum(dz.blade_t for dz in ops.get("dozers", []))
        + sum(tr.payload_t for tr in ops.get("trucks", []))
    )
    assert pile.placed_tonnes + in_transit_t == pytest.approx(stripped_t, abs=0.5)

    # Flush remainder via strip_topsoil() and confirm exact 100% conservation on the pile
    sim.strip_topsoil(1)
    full_t = 60.0 * 50.0 * sim.topsoil_depth_m * sim.topsoil_density
    assert p.topsoil_stripped is True
    assert p.topsoil_stripped_m3 == pytest.approx(60.0 * 50.0 * sim.topsoil_depth_m, abs=1e-3)
    assert pile.placed_tonnes == pytest.approx(full_t, abs=1e-2)
    assert sim.topsoil_on_trucks_t == pytest.approx(0.0, abs=1e-6)
    assert p.in_situ_m3 + p.topsoil_stripped_m3 == pytest.approx(p.design_volume_m3, abs=1e-3)


def test_v30_free_dig_overburden_and_blasting_explosives_co2e_reconciliation():
    """Free-dig OB uses 0 kg ANFO; blast_strip + blast_pit reconcile explosives, cost, CO2e & volume."""
    w = World()
    assert tools.set_geology_seed(w, seed_code="AU-EASY-101")["ok"]
    assert tools.propose_pit(w, x=150, y=150, width=60, length=50, depth=15)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_topsoil_stockpile(w, x=30, y=150, width=60, length=50)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=260, y=150, width=80, length=70)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, [[150, 175], [90, 175]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, [[210, 175], [260, 175]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=2)["ok"]
    assert tools.set_fleet(w, count=4)["ok"]

    sim = w.sim
    sim.set_auto_blast(False)
    pit = sim.mine_layout.pits[1]

    # Step 1: Strip topsoil & release Bench 1 overburden for free-dig (0 kg ANFO, 0 CO2e from OB release)
    sim.strip_topsoil(1)
    s1_before_ob = float(sim.energy_and_blast_metrics()["scope1_co2_t"])
    ob = sim.strip_overburden(1)
    expected_b1_m3 = 60.0 * 50.0 * (5.0 - sim.topsoil_depth_m)
    assert ob["bank_m3"] == pytest.approx(expected_b1_m3, abs=1.0)
    assert ob["explosives_kg"] == 0.0
    assert sim.explosives_kg == 0.0
    assert sim.free_dig_bank_m3 == pytest.approx(expected_b1_m3, abs=1.0)
    assert sim.stats()["blasting_cost_usd"] == pytest.approx(0.0, abs=1e-6)
    assert sim.energy_and_blast_metrics()["scope1_co2_t"] == pytest.approx(s1_before_ob, abs=1e-6)

    # Step 2: Mine all of Bench 1 free-dig so pit advances to Bench 2 (hard rock)
    sim.run_for(36 * 3600.0)
    assert pit.bench >= 1, f"Expected pit to reach Bench 2 after free-digging Bench 1, got bench={pit.bench}"
    assert sim.explosives_kg == 0.0
    s1_before_blast = float(sim.energy_and_blast_metrics()["scope1_co2_t"])

    # Step 3: Targeted blast_strip at PF = 0.22 kg/t, then blast_pit at PF = 0.38 kg/t
    assert tools.set_powder_factor(w, 0.22)["ok"]
    v_strip, kg_strip = sim.blast_strip(1, x=150.0, y=150.0, width=30.0, length=50.0)
    assert v_strip > 0.0
    assert kg_strip == pytest.approx(v_strip * sim.density * 0.22, abs=1e-4)

    assert tools.set_powder_factor(w, 0.38)["ok"]
    v_pit, kg_pit = sim.blast_pit(1, volume_m3=2500.0)
    assert v_pit > 0.0
    assert kg_pit == pytest.approx(v_pit * sim.density * 0.38, abs=1e-4)

    # Independent hand reconciliation of ANFO mass, cost, Scope 1 CO2e delta, and pit bank volume
    total_kg = kg_strip + kg_pit
    cfg = load_config()
    anfo_price = float(cfg["economics"]["explosives_cost_usd_kg"])
    anfo_kg_co2_per_kg = 0.17  # IPCC/bulk ANFO detonation emission factor

    assert sim.explosives_kg == pytest.approx(total_kg, abs=1e-4)
    assert sim.stats()["blasting_cost_usd"] == pytest.approx(total_kg * anfo_price, abs=0.05)
    s1_after_blast = float(sim.energy_and_blast_metrics()["scope1_co2_t"])
    assert (s1_after_blast - s1_before_blast) == pytest.approx(
        (total_kg * anfo_kg_co2_per_kg) / 1000.0, abs=0.015
    )
    assert (
        pit.in_situ_m3 + pit.blasted_in_place_m3 + pit.removed_bank_m3 + pit.topsoil_stripped_m3
    ) == pytest.approx(pit.design_volume_m3, abs=1e-2)
    assert abs(sim.stats()["mass_balance_error_t"]) < 1e-4
