"""Stage V15 — Real DEM Terrain, 3D Auto-Router, Pad/Road Earthworks & Repose Dump Geometry Robustness.

Verifies:
1. Real DEM loading (.asc north-to-south flip, nodata fill, .npy/.npz, bilinear resampling bounds).
2. Pad grading (grade_pad) exact level elevation, balanced cut/fill reconciliation vs. cell deltas,
   zero post-grade volume_change baseline, and exclude_rects protection.
3. Road corridor grading (grade_road_corridor) symmetric convex Lipschitz longitudinal <= 10%
   grade clamping, reversal symmetry, cut/fill reconciliation, and exclude_segments T-junction protection.
4. Bundled Valley DEM (data/sample_valley.asc) auto-router with obstacle avoidance, true T-junction
   trunk-and-branch sharing, <= 10% graded max route grade, zero Blueprint Mentor haul_road_grade
   warnings, and exact mass/volume/water closure during active hauling.
5. Synthetic 25 m cliff detour pathfinding (smooth contour pass, zero micro-sawtooth hairpins,
   <= 10% post-grade profile).
6. Multi-lift 37-deg angle-of-repose Dump placement, lift expansion, lateral footprint expansion,
   and stockpile reclaim exact loose-volume conservation on graded DEM terrain.
7. RoadNetwork vertex snapping, T-junction segment splitting, and symmetric Dijkstra shortest paths.
"""
from __future__ import annotations

import math

import numpy as np
import pytest

from mine import tools
from mine.autoroute import evaluate_road_profile, route_between_portals
from mine.config import load_config, merged
from mine.dem import load_dem
from mine.roads import RoadNetwork
from mine.route import Route
from mine.terrain import Dump, Terrain
from mine.world import World


def test_v15_dem_loaders_nodata_resampling_and_bounds(tmp_path):
    """DEM .asc/.npy/.npz loaders must flip N->S correctly, fill nodata, and stay within source bounds."""
    # Esri ASCII Grid: row 0 is north (elev 130..140), row 2 is south (elev 100..110), one nodata cell
    asc = tmp_path / "test_dem.asc"
    asc.write_text(
        "NCOLS 3\nNROWS 3\nXLLCORNER 0\nYLLCORNER 0\nCELLSIZE 10\nNODATA_VALUE -9999\n"
        "130 135 140\n"
        "115 -9999 125\n"
        "100 105 110\n",
        encoding="utf-8",
    )
    g_asc = load_dem(str(asc), target_nx=15, target_ny=15)
    assert g_asc.shape == (15, 15)
    assert np.all(np.isfinite(g_asc))
    # South-west corner (j=0, i=0) = 100, North-east corner (j=-1, i=-1) = 140
    assert g_asc[0, 0] == pytest.approx(100.0, abs=1e-6)
    assert g_asc[0, -1] == pytest.approx(110.0, abs=1e-6)
    assert g_asc[-1, 0] == pytest.approx(130.0, abs=1e-6)
    assert g_asc[-1, -1] == pytest.approx(140.0, abs=1e-6)
    # Nodata center filled with median of valid cells = median([100,105,110,115,125,130,135,140]) = 120.0
    assert g_asc[7, 7] == pytest.approx(120.0, abs=1e-6)
    assert float(g_asc.min()) >= 100.0 - 1e-9 and float(g_asc.max()) <= 140.0 + 1e-9

    # .npy and .npz round-trip
    src = np.linspace(80.0, 120.0, 20, dtype=np.float64).reshape(4, 5)
    npy_p = tmp_path / "ridge.npy"
    np.save(npy_p, src)
    g_npy = load_dem(str(npy_p), target_nx=25, target_ny=20)
    assert g_npy.shape == (20, 25)
    assert float(g_npy.min()) == pytest.approx(80.0, abs=1e-6)
    assert float(g_npy.max()) == pytest.approx(120.0, abs=1e-6)

    npz_p = tmp_path / "ridge.npz"
    np.savez(npz_p, heights=src)
    g_npz = load_dem(str(npz_p), target_nx=25, target_ny=20)
    assert np.allclose(g_npy, g_npz, atol=1e-12)


def test_v15_grade_pad_exact_cut_fill_balance_and_protection():
    """grade_pad on a tilted plane must hit exact mean pad_z, reconcile cut/fill, and protect excluded rects."""
    t = Terrain(200.0, 200.0, 1.0, 100.0)
    xs = (np.arange(200, dtype=np.float64) + 0.5)[None, :]
    t.heights[:, :] = 100.0 + 0.12 * xs
    t.original[:, :] = t.heights.copy()

    before = t.heights.copy()
    excl_rect = (112.0, 70.0, 30.0, 40.0)  # right inside skirt reach east of pad [50..110]
    excl_cells = t.cells_in_rect(*excl_rect)
    excl_before = t.flat[excl_cells].copy()

    res = t.grade_pad(50.0, 60.0, 60.0, 50.0, skirt_m=6.0, exclude_rects=[excl_rect])
    assert res["graded"] is True
    # Analytical mean z on x in [50, 110]: 100 + 0.12 * 80 = 109.6 m
    assert res["pad_z"] == pytest.approx(109.6, abs=1e-2)

    pad_cells = t.cells_in_rect(50.0, 60.0, 60.0, 50.0)
    assert float(t.flat[pad_cells].max() - t.flat[pad_cells].min()) < 1e-9
    assert float(t.flat[pad_cells].mean()) == pytest.approx(109.6, abs=1e-6)
    # Volume baseline updated so volume_change is exactly 0.0 m3 right after grading
    assert t.volume_change(pad_cells) == pytest.approx(0.0, abs=1e-9)

    # Exact cut/fill earthworks reconciliation against cell-by-cell terrain delta
    dz = before - t.heights
    actual_cut = float(np.maximum(dz, 0.0).sum() * t.cell_area)
    actual_fill = float(np.maximum(-dz, 0.0).sum() * t.cell_area)
    assert abs(res["cut_m3"] - actual_cut) < 0.2
    assert abs(res["fill_m3"] - actual_fill) < 0.2
    assert abs(res["earthworks_m3"] - (actual_cut + actual_fill)) < 0.2

    # Excluded neighbor footprint must be completely untouched
    assert np.array_equal(t.flat[excl_cells], excl_before)


def test_v15_road_corridor_longitudinal_grade_clamp_symmetry_and_t_junction_protection():
    """grade_road_corridor must clamp >20% knolls to <=10%, be reversal-symmetric, and protect parent roads."""
    def _make_knoll_terrain() -> Terrain:
        t = Terrain(300.0, 200.0, 1.0, 100.0)
        xs = (np.arange(300, dtype=np.float64) + 0.5)[None, :]
        # Gentle 2% overall rise plus a sharp +10 m Gaussian knoll (~28% flanks) at x=150
        knoll = 10.0 * np.exp(-((xs - 150.0) / 18.0) ** 2)
        t.heights[:, :] = 100.0 + 0.02 * (xs - 50.0) + knoll
        t.original[:, :] = t.heights.copy()
        return t

    pts_fwd = [[50.0, 100.0], [250.0, 100.0]]
    pts_rev = [[250.0, 100.0], [50.0, 100.0]]

    t_fwd = _make_knoll_terrain()
    pre_g = evaluate_road_profile(t_fwd, pts_fwd)["max_grade_pct"]
    assert pre_g > 20.0, f"Expected steep knoll >20%, got {pre_g}%"

    before_fwd = t_fwd.heights.copy()
    g_fwd = t_fwd.grade_road_corridor(pts_fwd, width_m=12.0, skirt_m=4.0, max_grade=0.10)
    post_g = Route(pts_fwd).travel_profile(t_fwd, v_base=5.5, k_up=10.0, k_dn=4.0)["max_grade_pct"]
    assert g_fwd["graded"] is True
    assert post_g <= 10.0, f"Expected graded road <= 10.0%, got {post_g:.2f}%"

    # Reconcile cut/fill earthworks against actual terrain delta
    dz = before_fwd - t_fwd.heights
    assert abs(g_fwd["cut_m3"] - float(np.maximum(dz, 0.0).sum())) < 0.5
    assert abs(g_fwd["fill_m3"] - float(np.maximum(-dz, 0.0).sum())) < 0.5

    # Reversal symmetry: grading [250->50] produces identical cut/fill & centerline profile as [50->250]
    t_rev = _make_knoll_terrain()
    g_rev = t_rev.grade_road_corridor(pts_rev, width_m=12.0, skirt_m=4.0, max_grade=0.10)
    assert abs(g_fwd["cut_m3"] - g_rev["cut_m3"]) < 0.5
    assert abs(g_fwd["fill_m3"] - g_rev["fill_m3"]) < 0.5
    assert np.allclose(t_fwd.heights[100, 50:250], t_rev.heights[100, 50:250], atol=0.01)

    # T-junction protection: grading a branch road with exclude_segments must not disturb the trunk centerline
    trunk_before = t_fwd.heights[100, 50:250].copy()
    branch_pts = [[150.0, 100.0], [150.0, 175.0]]
    t_fwd.grade_road_corridor(
        branch_pts,
        width_m=12.0,
        skirt_m=4.0,
        max_grade=0.10,
        exclude_segments=[((50.0, 100.0), (250.0, 100.0))],
    )
    assert np.array_equal(t_fwd.heights[100, 50:250], trunk_before)


def test_v15_valley_dem_autoroute_trunk_branch_below_10pct_and_mentor_clean():
    """Auto-routed & graded Valley DEM haul network must stay <=10%, clear Mentor, and conserve mass/water."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}, "terrain": {"mode": "dem", "dem_path": "sample"}})
    w = World(cfg)
    assert tools.propose_pit(w, x=90.0, y=220.0, width=80.0, length=65.0, depth=20.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=350.0, y=100.0, width=90.0, length=80.0, lift_height=10.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_stockpile(w, x=240.0, y=60.0, width=60.0, length=50.0, lift_height=8.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    pond_rect = (210.0, 180.0, 60.0, 50.0)
    assert tools.propose_water_pond(
        w, x=pond_rect[0], y=pond_rect[1], width=pond_rect[2], length=pond_rect[3], kind="contact_pond", depth_m=4.0
    )["ok"]
    assert tools.confirm_build(w)["ok"]

    rp = tools.propose_auto_roads(w)
    assert rp["ok"] is True
    assert rp["proposal"]["count"] == 2
    # Verify zero obstacle clipping across the Contact Water Pond
    rx, ry, rw, rl = pond_rect
    for rd in rp["proposal"]["roads"]:
        pts = rd["points"]
        for a, b in zip(pts[:-1], pts[1:]):
            for u in np.linspace(0.0, 1.0, 15):
                px = a[0] + u * (b[0] - a[0])
                py = a[1] + u * (b[1] - a[1])
                assert not (rx + 0.5 < px < rx + rw - 0.5 and ry + 0.5 < py < ry + rl - 0.5)

    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=1, stockpile_id=2)["ok"]
    assert w.layout.route_between(1, 1) is not None
    assert w.layout.route_between(1, 2) is not None

    gm = w.sim.route_grade_metrics()
    assert gm["max_route_grade_pct"] <= 10.0, f"Expected graded Valley DEM <= 10.0%, got {gm}"
    rev = tools.review_blueprint(w)
    grade_warns = [f for f in rev["findings"] if f["rule"] == "haul_road_grade"]
    assert not grade_warns, f"Expected zero Mentor haul_road_grade warnings, got {grade_warns}"

    # Run 8 h of active DEM haulage (with topsoil stripped) and verify exact conservation
    assert tools.propose_topsoil_stockpile(w, x=20.0, y=225.0, width=55.0, length=50.0, lift_height=5.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_auto_roads(w)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.sim.auto_blast = True
    w.advance(8 * 3600.0)
    mb = w.sim.mass_balance()
    wb = w.sim.water_balance()
    assert w.sim.dug_t > 500.0
    assert mb["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert mb["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-3)
    assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)


def test_v15_steep_cliff_detour_smooth_pass_and_below_10pct():
    """Auto-router must detour smoothly around a 25 m vertical cliff via a gentle pass without micro-sawtooths."""
    t = Terrain(500.0, 400.0, 1.0, 100.0)
    xx = (np.arange(500) + 0.5)[None, :]
    yy = (np.arange(400) + 0.5)[:, None]
    ramp = np.clip((xx - 100.0) / 300.0, 0.0, 1.0) * 25.0
    cliff = np.where(xx >= 250.0, 25.0, 0.0)
    blend = np.clip((yy - 300.0) / 40.0, 0.0, 1.0)
    t.heights[:, :] = 100.0 + cliff * (1.0 - blend) + ramp * blend
    t.original[:, :] = t.heights.copy()

    pts = route_between_portals(t, (100.0, 150.0), (400.0, 150.0), [], max_grade=0.10)
    assert pts is not None
    assert max(p[1] for p in pts) > 310.0, "Expected route to climb north to the gentle pass"
    assert len(pts) <= 20, f"Expected smooth contour polyline (<=20 pts), got {len(pts)}"

    t.grade_road_corridor(pts, width_m=12.0, skirt_m=4.0, max_grade=0.10)
    prof = evaluate_road_profile(t, pts)
    assert prof["max_grade_pct"] <= 10.0, f"Expected cliff detour post-grade <= 10.0%, got {prof}"


def test_v15_multi_lift_repose_dump_and_lateral_expansion_volume_conservation_on_dem():
    """Multi-lift 37-deg repose dump placement, lift/lateral expansion, and reclaim must conserve volume on DEM."""
    cfg = merged(load_config(), {"terrain": {"mode": "dem", "dem_path": "sample"}})
    t = Terrain.from_config(cfg)
    t.grade_pad(280.0, 120.0, 70.0, 60.0, skirt_m=6.0)
    dump = Dump(
        t, 280.0, 120.0, 70.0, 60.0, lift_height=8.0, tip_xy=(275.0, 150.0), kind="ore", repose_deg=37.0, max_lifts=3
    )

    # Place 55,000 loose m3 across multiple lifts
    vol1 = 55_000.0
    density, swell = 2.7, 1.3
    tonnes1 = vol1 / swell * density
    put1 = dump.place(vol1, tonnes=tonnes1, gold_g=tonnes1 * 2.0, domains={"oxide": tonnes1})
    assert put1 == pytest.approx(vol1, abs=1e-3)
    assert t.volume_change(dump.cells) == pytest.approx(dump.placed_loose_m3, abs=1e-2)
    assert dump.lift >= 1
    # Verify 37-deg repose cap respected on every cell
    dz_cells = t.flat[dump.order] - dump.base
    assert float(np.max(dz_cells - dump.max_height)) <= 1e-6

    # On a 70x60 m pad, 37-deg repose apex is 30*tan(37)=22.6 m < 3*8=24 m, so 4th lift must be rejected
    with pytest.raises(ValueError, match="angle-of-repose"):
        dump.expand_lifts(1)

    # Lateral footprint expansion north (+20 m -> 70x80 m) raises apex to 35*tan(37)=26.4 m without teleporting rock
    existing_cells = dump.cells.copy()
    existing_h = t.flat[existing_cells].copy()
    res_lat = dump.expand_footprint("north", 20.0, tip_xy=(275.0, 150.0))
    assert res_lat["added_capacity_m3"] > 0.0
    assert np.array_equal(t.flat[existing_cells], existing_h)
    assert t.volume_change(dump.cells) == pytest.approx(dump.placed_loose_m3, abs=1e-2)

    # Now a 4th lift (24->32 m) unlocks genuine new apex capacity (24->26.4 m) without mutating terrain
    vol_before_exp = t.volume_change(dump.cells)
    res_lift = dump.expand_lifts(1)
    assert res_lift["added_capacity_m3"] > 0.0
    assert t.volume_change(dump.cells) == pytest.approx(vol_before_exp, abs=1e-6)

    # Place another 30,000 loose m3 into the expanded pad and reclaim 10,000 t -> exact conservation
    vol2 = 30_000.0
    tonnes2 = vol2 / swell * density
    dump.place(vol2, tonnes=tonnes2, gold_g=tonnes2 * 2.0, domains={"oxide": tonnes2})
    assert t.volume_change(dump.cells) == pytest.approx(dump.placed_loose_m3, abs=1e-2)

    taken_t, metals, _ = dump.reclaim_multi(10_000.0, density=density, swell=swell)
    assert taken_t == pytest.approx(10_000.0, abs=1e-6)
    assert metals["Au_g"] == pytest.approx(20_000.0, abs=1e-3)
    assert t.volume_change(dump.cells) == pytest.approx(dump.placed_loose_m3, abs=1e-2)


def test_v15_road_network_t_junction_splitting_and_dijkstra_symmetry():
    """RoadNetwork must split mid-segment T-junctions accurately and return exact symmetric shortest paths."""
    rn = RoadNetwork(snap_m=15.0)
    # Main east-west trunk: (0, 0) -> (200, 0)
    rn.add_road([[0.0, 0.0], [200.0, 0.0]])
    # North branch starting 6 m north of trunk midpoint -> snaps & splits at (100, 0)
    rn.add_road([[100.0, 6.0], [100.0, 120.0]])
    # Diagonal shortcut from (200, 0) to (100, 120): length sqrt(100^2 + 120^2) = 156.205 m
    rn.add_road([[200.0, 0.0], [100.0, 120.0]])

    r_ab = rn.shortest_path((0.0, 0.0), (100.0, 120.0))
    r_ba = rn.shortest_path((100.0, 120.0), (0.0, 0.0))
    assert r_ab is not None and r_ba is not None
    # Shortest path (0,0)->(100,0)->(100,120) = 220.0 m (strictly shorter than via (200,0) = 356.2 m)
    assert r_ab.length == pytest.approx(220.0, abs=1e-6)
    assert r_ba.length == pytest.approx(r_ab.length, abs=1e-9)

    r_bc = rn.shortest_path((200.0, 0.0), (100.0, 120.0))
    assert r_bc is not None
    assert r_bc.length == pytest.approx(math.hypot(100.0, 120.0), abs=1e-6)
