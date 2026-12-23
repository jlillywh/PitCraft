"""Stage V56: Deep behavioral test coverage for mine/dem.py, mine/geotech.py, mine/roads.py, and mine/inbox.py."""
from __future__ import annotations

import json
import numpy as np
import pytest

from mine.dem import _bilinear_resample, _fill_nodata, load_dem, write_sample_valley_asc
from mine.geotech import (
    DOMAIN_STRENGTH,
    culmann_fos,
    effective_wall_strength,
    evaluate_pit_stability,
    overall_slope_angle_deg,
)
from mine.inbox import append_message, list_messages, mark_all_read
from mine.roads import RoadNetwork


# ---------------------------------------------------------------------------
# 1. mine/dem.py
# ---------------------------------------------------------------------------

def test_v56_dem_asc_nodata_orientation_and_validation(tmp_path):
    # North-to-south ASCII grid: row 0 (north) = 200, row 1 (south) = 100, with one NODATA cell
    asc = tmp_path / "mini.asc"
    asc.write_text(
        "NCOLS 3\nNROWS 2\nXLLCORNER 0\nYLLCORNER 0\nCELLSIZE 10\nNODATA_VALUE -9999\n"
        "200 -9999 200\n100 100 100\n",
        encoding="utf-8",
    )
    arr = load_dem(str(asc), target_nx=3, target_ny=2)
    assert arr.shape == (2, 3)
    # Row 0 after south-to-north flip must be the south row (100.0)
    assert np.allclose(arr[0, :], 100.0)
    # North row corners = 200.0; middle NODATA filled with median of [100,100,100,200,200] = 100.0
    assert arr[1, 0] == pytest.approx(200.0)
    assert arr[1, 2] == pytest.approx(200.0)
    assert arr[1, 1] == pytest.approx(100.0)

    # Bilinear resample preserves corners & linear ramp exactness
    ramp = np.array([[0.0, 10.0], [20.0, 30.0]], dtype=np.float64)
    up = _bilinear_resample(ramp, 5, 5)
    assert up.shape == (5, 5)
    assert up[0, 0] == pytest.approx(0.0)
    assert up[0, -1] == pytest.approx(10.0)
    assert up[-1, 0] == pytest.approx(20.0)
    assert up[-1, -1] == pytest.approx(30.0)
    assert up[2, 2] == pytest.approx(15.0)

    # Validation failures: missing header, non-positive dims, wrong count, all-NODATA, missing file, bad ext
    bad_hdr = tmp_path / "bad_hdr.asc"
    bad_hdr.write_text("CELLSIZE 5\n1 2 3 4\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid ASCII Grid header"):
        load_dem(str(bad_hdr), 2, 2)

    bad_dims = tmp_path / "bad_dims.asc"
    bad_dims.write_text("NCOLS 0\nNROWS 2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="positive"):
        load_dem(str(bad_dims), 2, 2)

    bad_cnt = tmp_path / "bad_cnt.asc"
    bad_cnt.write_text("NCOLS 2\nNROWS 2\n10 20 30\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Expected 4"):
        load_dem(str(bad_cnt), 2, 2)

    with pytest.raises(ValueError, match="no valid elevation"):
        _fill_nodata(np.array([[np.nan, -9999.0]]), nodata=-9999.0)

    with pytest.raises(ValueError, match="not found"):
        load_dem(str(tmp_path / "missing.asc"), 4, 4)

    bad_ext = tmp_path / "grid.csv"
    bad_ext.write_text("1,2\n3,4\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported DEM format"):
        load_dem(str(bad_ext), 2, 2)


def test_v56_dem_npy_npz_and_sample_valley_generator(tmp_path):
    arr2d = np.full((6, 8), 125.0, dtype=np.float64)
    npy = tmp_path / "flat.npy"
    np.save(npy, arr2d)
    loaded = load_dem(str(npy), 16, 12)
    assert loaded.shape == (12, 16) and np.allclose(loaded, 125.0)

    # 1-D .npy rejected
    npy1d = tmp_path / "bad1d.npy"
    np.save(npy1d, np.array([1.0, 2.0, 3.0]))
    with pytest.raises(ValueError, match="2-D array"):
        load_dem(str(npy1d), 4, 4)

    # .npz with custom key fallback and "heights" key preference
    npz_custom = tmp_path / "custom.npz"
    np.savez(npz_custom, elev=np.full((4, 4), 88.0))
    assert np.allclose(load_dem(str(npz_custom), 4, 4), 88.0)

    npz_pref = tmp_path / "pref.npz"
    np.savez(npz_pref, other=np.full((4, 4), 10.0), heights=np.full((4, 4), 77.0))
    assert np.allclose(load_dem(str(npz_pref), 4, 4), 77.0)

    # Sample valley writer produces valid, deterministic DEM
    p1 = write_sample_valley_asc(tmp_path / "v1.asc", nx=20, ny=16, cell=5.0)
    p2 = write_sample_valley_asc(tmp_path / "v2.asc", nx=20, ny=16, cell=5.0)
    assert p1.read_text(encoding="utf-8") == p2.read_text(encoding="utf-8")
    g = load_dem(str(p1), 20, 16)
    assert g.shape == (16, 20) and np.all(np.isfinite(g)) and g.max() > g.min() + 10.0


# ---------------------------------------------------------------------------
# 2. mine/geotech.py
# ---------------------------------------------------------------------------

def test_v56_geotech_slope_angle_and_culmann_continuity():
    assert overall_slope_angle_deg(5.0, 90.0, 0.0) == pytest.approx(90.0)
    a_steep = overall_slope_angle_deg(5.0, 75.0, 2.0)
    a_flat = overall_slope_angle_deg(5.0, 60.0, 6.0)
    assert 0.0 < a_flat < a_steep < 90.0

    # Monotonicity across the alpha == phi + 0.5 boundary (no jump discontinuity)
    phi = 32.0
    angles = [20.0, 28.0, 32.0, 32.5, 33.0, 40.0, 55.0, 75.0, 90.0]
    foss = [culmann_fos(25.0, a, cohesion_kpa=25.0, phi_deg=phi, ru=0.05) for a in angles]
    for prev, nxt in zip(foss, foss[1:]):
        assert prev >= nxt, f"FoS must decrease monotonically with steeper angle: {list(zip(angles, foss))}"
    # Boundary continuity around 32.5 deg
    assert abs(culmann_fos(25.0, 32.4, 25.0, phi, ru=0.05) - culmann_fos(25.0, 32.6, 25.0, phi, ru=0.05)) < 0.08

    # Cohesion up -> FoS up; pore pressure up -> FoS down; height up -> FoS down
    base = culmann_fos(30.0, 50.0, cohesion_kpa=25.0, phi_deg=34.0, ru=0.05)
    assert culmann_fos(30.0, 50.0, cohesion_kpa=55.0, phi_deg=34.0, ru=0.05) > base
    assert culmann_fos(30.0, 50.0, cohesion_kpa=25.0, phi_deg=34.0, ru=0.35) < base
    assert culmann_fos(60.0, 50.0, cohesion_kpa=25.0, phi_deg=34.0, ru=0.05) < base


def test_v56_geotech_effective_strength_and_pit_stability_regimes():
    c_ob, phi_ob, dom_ob = effective_wall_strength(3.0, overburden_depth_m=4.0)
    assert dom_ob == "overburden"
    assert c_ob == pytest.approx(DOMAIN_STRENGTH["overburden"]["c_kpa"])
    assert phi_ob == pytest.approx(DOMAIN_STRENGTH["overburden"]["phi_deg"])

    c_deep, phi_deep, dom_deep = effective_wall_strength(60.0)
    assert dom_deep == "sulfide"
    assert c_deep > c_ob and phi_deep > phi_ob

    # Well-benched drained pit is safe
    safe = evaluate_pit_stability(
        depth_m=20.0, bench_height_m=5.0, batter_angle_deg=65.0, berm_width_m=5.0,
        dewatering_on=True, pit_water_m3=0.0,
    )
    assert safe["stability_status"] == "safe" and safe["wall_fos"] >= 1.30

    # Vertical undrained flooded pit is unstable
    bad = evaluate_pit_stability(
        depth_m=45.0, bench_height_m=5.0, batter_angle_deg=88.0, berm_width_m=0.0,
        dewatering_on=False, pit_water_m3=25000.0, pit_area_m2=2500.0,
    )
    assert bad["stability_status"] == "unstable" and bad["wall_fos"] < 1.10
    assert bad["pore_pressure_ru"] > safe["pore_pressure_ru"]


# ---------------------------------------------------------------------------
# 3. mine/roads.py
# ---------------------------------------------------------------------------

def test_v56_road_network_t_junction_replace_remove_and_errors():
    with pytest.raises(ValueError, match="non-negative"):
        RoadNetwork(snap_m=-1.0)

    rn = RoadNetwork(snap_m=10.0)
    with pytest.raises(ValueError, match="at least two"):
        rn.add_road([[0.0, 0.0]])

    r1 = rn.add_road([[0.0, 0.0], [100.0, 0.0]])
    # Adding a branch whose start lands near midpoint (50, 4) splits r1 cleanly into a T-junction
    r2 = rn.add_road([[50.0, 4.0], [50.0, 80.0]])
    assert len(rn.roads[r1]) == 3  # start -> T-junction -> end
    route = rn.shortest_path((0.0, 0.0), (50.0, 80.0))
    assert route is not None and route.length == pytest.approx(50.0 + 80.0, abs=0.5)

    # Same-node shortest_path returns 2-point zero-length route
    same = rn.shortest_path(0, 0)
    assert same is not None and same.length == pytest.approx(0.0)

    # Disconnected road returns None for shortest_path
    r3 = rn.add_road([[300.0, 300.0], [350.0, 300.0]])
    assert rn.shortest_path((0.0, 0.0), (350.0, 300.0)) is None

    # replace_road validates before mutating & preserves all road IDs
    with pytest.raises(ValueError, match="at least two"):
        rn.replace_road(r2, [[50.0, 0.0]])
    assert sorted(rn.roads.keys()) == [r1, r2, r3]
    assert rn.replace_road(999, [[0.0, 0.0], [10.0, 0.0]]) is False
    assert rn.replace_road(r2, [[50.0, 0.0], [50.0, 120.0]]) is True
    assert sorted(rn.roads.keys()) == [r1, r2, r3]
    assert rn.shortest_path((0.0, 0.0), (50.0, 120.0)).length == pytest.approx(170.0, abs=0.5)

    # remove_road returns False for unknown id and preserves remaining IDs
    assert rn.remove_road(999) is False
    assert rn.remove_road(r3) is True
    assert sorted(rn.roads.keys()) == [r1, r2]
    assert len(rn.to_list()) == 2


# ---------------------------------------------------------------------------
# 4. mine/inbox.py
# ---------------------------------------------------------------------------

def test_v56_inbox_append_malformed_jsonl_filter_and_partial_mark_read(tmp_path):
    inbox = tmp_path / "dev_inbox.jsonl"
    assert list_messages(inbox_path=inbox) == []
    assert mark_all_read(inbox_path=inbox) == 0

    with pytest.raises(ValueError, match="empty"):
        append_message("   ", inbox_path=inbox)

    # Pre-seed a corrupt JSON line, a non-dict JSON line, and a dict missing "id"
    inbox.write_text(
        "{not valid json\n[1, 2, 3]\n" + json.dumps({"message": "legacy_no_id", "read": False}) + "\n",
        encoding="utf-8",
    )

    m1 = append_message(
        "Check road grades on valley DEM",
        category="bug_report",
        clicks=[[120.0, 140.0]],
        mine_summary="Pit 1 active",
        inbox_path=inbox,
    )
    m2 = append_message("Unknown category test", category="nonsense_cat", inbox_path=inbox)
    assert m1["id"] == 1
    assert m2["id"] == 2
    assert m2["category"] == "note"
    assert m1["read"] is False and m1["clicks"] == [[120.0, 140.0]]

    unread = list_messages(unread_only=True, inbox_path=inbox)
    assert len(unread) == 3  # legacy + m1 + m2

    # Partial mark_all_read up_to_id=1 marks legacy (id=0) and m1 (id=1), leaving m2 unread
    changed = mark_all_read(up_to_id=1, inbox_path=inbox)
    assert changed == 2
    still_unread = list_messages(unread_only=True, inbox_path=inbox)
    assert [m["id"] for m in still_unread] == [2]

    # Marking remaining read returns 1, then 0 on repeat
    assert mark_all_read(inbox_path=inbox) == 1
    assert mark_all_read(inbox_path=inbox) == 0
