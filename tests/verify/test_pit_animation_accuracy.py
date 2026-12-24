"""CEO Priority Item 2: Pit-building animation accuracy — stepped benches with berms & batters,
spiral wall haul ramps, bench-by-bench dig progression, and waste dumps growing in stepped lifts."""
from __future__ import annotations

import math

import numpy as np
import pytest

from mine.config import load_config
from mine.haulage import MineSim
from mine.layout import MineLayout
from mine.terrain import Dump, Pit, Terrain


def test_pit_excavates_strictly_bench_by_bench_with_berm_and_batter_metadata():
    t = Terrain(240.0, 200.0, 1.0, 100.0)
    pit = Pit(
        t,
        x=40.0,
        y=40.0,
        width=120.0,
        length=100.0,
        depth=20.0,
        bench_height=5.0,
        start_xy=(165.0, 90.0),
        batter_angle_deg=70.0,
        berm_width_m=4.0,
        ramp=True,
    )
    assert pit.n_benches == 4
    expected_batter_run = 5.0 / math.tan(math.radians(70.0))
    bp0 = pit.bench_progress()
    assert len(bp0) == 4
    assert bp0[0]["inset_m"] == 0.0
    assert bp0[1]["inset_m"] == pytest.approx(expected_batter_run + 4.0, abs=0.05)
    assert bp0[1]["batter_run_m"] == pytest.approx(expected_batter_run, abs=0.05)
    assert bp0[1]["berm_width_m"] == pytest.approx(4.0, abs=1e-6)
    assert all(b["dug_frac"] == 0.0 for b in bp0)

    # Dig half of Bench 1 -> Bench 2 must remain 100% untouched (strict bench-by-bench progression)
    b1_vol = pit.bench_orders[0].size * pit.bench_thickness(0)
    pit.dig(b1_vol * 0.5)
    bp_mid = pit.bench_progress()
    assert 0.45 <= bp_mid[0]["dug_frac"] <= 0.55
    assert bp_mid[1]["dug_frac"] == 0.0
    assert pit.bench == 0

    # Finish Bench 1 + dig half of Bench 2 -> Bench 1 is 100% complete, Bench 3 untouched
    b2_vol = pit.bench_orders[1].size * pit.bench_thickness(1)
    pit.dig(b1_vol * 0.5 + b2_vol * 0.5)
    bp_b2 = pit.bench_progress()
    assert bp_b2[0]["complete"] is True
    assert bp_b2[0]["dug_frac"] == 1.0
    assert 0.45 <= bp_b2[1]["dug_frac"] <= 0.55
    assert bp_b2[2]["dug_frac"] == 0.0
    assert pit.bench == 1

    # Verify exact terrain volume conservation & catch-berm geometry
    assert -t.volume_change(pit.cells) == pytest.approx(pit.removed_bank_m3, abs=1e-3)


def test_spiral_wall_ramp_wraps_down_multi_bench_pit_at_design_grade():
    cfg = load_config()
    t = Terrain.from_config(cfg)
    layout = MineLayout()
    pit = Pit(
        t, x=80.0, y=145.0, width=120.0, length=100.0, depth=20.0,
        bench_height=5.0, start_xy=(205.0, 195.0),
        batter_angle_deg=70.0, berm_width_m=4.0, ramp=True,
    )
    dump = Dump(
        t, x=295.0, y=145.0, width=95.0, length=90.0,
        lift_height=6.0, tip_xy=(290.0, 195.0), kind="waste", repose_deg=37.0,
    )
    pid = layout.add_pit(pit, loading_point=(205.0, 195.0))
    did = layout.add_dump(dump, tip_point=(290.0, 195.0))
    layout.roads.add_road([(205.0, 195.0), (290.0, 195.0)])
    sim = MineSim.from_layout(cfg, t, layout)
    sim.assign_excavator(pid, did, spawn_trucks=False)

    pit = layout.pits[pid]
    # Dig down into Bench 3 (15 m depth)
    b1 = pit.bench_orders[0].size * pit.bench_thickness(0)
    b2 = pit.bench_orders[1].size * pit.bench_thickness(1)
    pit.dig(b1 + b2 + 5000.0)
    assert pit.bench == 2

    wr = sim.build_pit_wall_ramp(pit, pid)
    assert wr is not None
    assert wr["drop_m"] >= 14.5
    pts = wr["points"]
    foot_idx = wr["foot_index"]
    assert foot_idx >= 10, "Deep 15m spiral ramp must span multiple sloped wall segments"

    # Elevations along the wall ramp must descend monotonically at <= 10.5% grade
    wall_pts = pts[1 : foot_idx + 1]
    zs = [p[2] for p in wall_pts]
    assert all(zs[i + 1] <= zs[i] + 1e-3 for i in range(len(zs) - 1))
    for a, b in zip(wall_pts, wall_pts[1:]):
        horiz = math.hypot(b[0] - a[0], b[1] - a[1])
        dz = a[2] - b[2]
        if horiz > 0.5:
            assert dz / horiz <= wr["grade"] + 0.015

    # Spiral must turn around at least 2 distinct pit walls (x and y both traverse substantial span)
    xs = [p[0] for p in wall_pts]
    ys = [p[1] for p in wall_pts]
    assert (max(xs) - min(xs)) >= 40.0
    assert (max(ys) - min(ys)) >= 35.0

    # Ramp points inside the pit must stay inside pit rectangle
    px, py, pw, pl = pit.rect
    for x, y, _ in wall_pts:
        assert px <= x <= px + pw
        assert py <= y <= py + pl

    # Ensure full snapshot serialization (layout.to_dict) exposes benches_progress & dump lift metadata
    dump.place(12000.0, tonnes=12000.0)
    snap = sim.snapshot()
    p_dict = snap["layout"]["pits"][0]
    d_dict = snap["layout"]["dumps"][0]
    assert len(p_dict["benches_progress"]) == pit.n_benches
    assert d_dict["lift_berm_m"] == pytest.approx(3.5)
    assert d_dict["max_built_height_m"] > 1.0


def test_waste_dump_grows_in_stepped_lifts_with_catch_berms_and_exact_volume():
    t = Terrain(200.0, 200.0, 1.0, 100.0)
    dump = Dump(
        t, x=40.0, y=40.0, width=95.0, length=90.0,
        lift_height=6.0, tip_xy=(35.0, 85.0), kind="waste", repose_deg=37.0, max_lifts=3,
    )
    assert dump.lift_berm_m == pytest.approx(3.5)

    # Ore stockpile must stay continuous (lift_berm_m == 0)
    sp = Dump(
        t, x=140.0, y=40.0, width=50.0, length=50.0,
        lift_height=6.0, tip_xy=(135.0, 65.0), kind="ore", repose_deg=37.0, max_lifts=3,
    )
    assert sp.lift_berm_m == 0.0

    # Fill Lift 1 completely and into Lift 2
    lift1_cap = dump.lift_capacity_m3
    dump.place(lift1_cap * 0.5, tonnes=lift1_cap * 0.5)
    assert dump.lift == 0
    assert t.volume_change(dump.cells) == pytest.approx(dump.placed_loose_m3, abs=1e-2)

    dump.place(lift1_cap * 0.9, tonnes=lift1_cap * 0.9)
    assert dump.lift >= 1
    assert t.volume_change(dump.cells) == pytest.approx(dump.placed_loose_m3, abs=1e-2)

    # Cross-section across center y=85 must show a flat horizontal catch bench at +6.0 m
    # between d_edge = 6/tan(37) ≈ 7.96 m and d_edge = 7.96 + 3.5 = 11.46 m!
    j_mid = 85
    bench_zs = [float(t.heights[j_mid, 40 + d] - 100.0) for d in (8, 9, 10)]
    assert all(abs(z - 6.0) <= 0.15 for z in bench_zs), f"Expected flat +6 m catch berm, got {bench_zs}"
    # Interior Lift 2 cells must rise strictly above the +6 m catch berm
    center_h = float(t.heights[j_mid, 40 + 35] - 100.0)
    assert center_h > 6.5, f"Expected Lift 2 interior above +6.5 m, got {center_h}"
