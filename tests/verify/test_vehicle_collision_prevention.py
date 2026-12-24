"""CEO Priority Items 3 & 4: Vehicle collision prevention & 30-day max-fleet stress test.

Verifies:
- Two-way right-hand haul road lanes (loaded vs empty lateral separation)
- Passing/yield priority at road intersections and narrow pit ramps
- Ordered non-overlapping queues at excavator loading bays & dump tipping bays
- Minimum longitudinal following distance (16 m center-to-center)
- Zero OBB overlaps across long simulations and a 30-day max-fleet (6 EX + 20 trucks) stress run
- 30-day throughput preserved within 5% of baseline with exact 0.0 t mass balance closure
"""
from __future__ import annotations

import math

import pytest

from mine.config import load_config, merged
from mine.haulage import MineSim
from mine.layout import MineLayout
from mine.terrain import Dump, Pit, Terrain
from mine.traffic import (
    MIN_FOLLOW_DIST_M,
    ROAD_LANE_OFFSET_M,
    check_vehicle_overlaps,
    obb_overlap,
)


def _make_t_junction_mine(
    *,
    pit_rect=(40.0, 60.0, 180.0, 180.0),
    pit_depth=45.0,
    n_excavators=1,
    n_trucks=6,
    ramp=True,
) -> MineSim:
    cfg = merged(load_config(), {"economics": {"investor_budget_usd": 100_000_000.0}})
    t = Terrain.from_config(cfg)
    layout = MineLayout()
    px, py, pw, pl = pit_rect
    lp = (px + pw + 5.0, py + pl * 0.5)
    pit = Pit(
        t, px, py, pw, pl, pit_depth, 5.0, lp,
        batter_angle_deg=70.0, berm_width_m=4.0, ramp=ramp,
    )
    dump = Dump(
        t, 320.0, 210.0, 150.0, 150.0, 10.0, (315.0, 280.0),
        kind="waste", repose_deg=37.0, max_lifts=6,
    )
    sp = Dump(
        t, 320.0, 30.0, 140.0, 140.0, 10.0, (315.0, 100.0),
        kind="ore", repose_deg=37.0, max_lifts=6,
    )
    layout.add_pit(pit, lp)
    layout.add_dump(dump, (315.0, 280.0))
    layout.add_dump(sp, (315.0, 100.0))
    # T-junction at (275, 150) splitting pit traffic to waste dump (north) and ore stockpile (south)
    layout.roads.add_road([lp, (275.0, 150.0), (275.0, 280.0), (315.0, 280.0)])
    layout.roads.add_road([(275.0, 150.0), (275.0, 100.0), (315.0, 100.0)])
    sim = MineSim.from_layout(cfg, t, layout)
    sim.assign_excavator(1, 1, stockpile_id=2, spawn_trucks=False)
    if n_excavators > 1:
        sim.buy_excavator(n_excavators - 1)
    for _ in range(n_trucks):
        sim.add_truck()
    sim.auto_blast = True
    return sim


def test_obb_overlap_detects_real_collisions_and_clears_separate_lanes():
    # Identical pose overlaps
    assert obb_overlap(100, 100, 0.0, 10.0, 4.8, 100, 100, 0.0, 10.0, 4.8) is True
    # Bumper-to-bumper overlap (distance 8 m < 10 m length)
    assert obb_overlap(100, 100, 0.0, 10.0, 4.8, 108, 100, 0.0, 10.0, 4.8) is True
    # Opposing two-way lanes separated by 6.0 m laterally (> 4.8 m width): zero overlap!
    assert obb_overlap(100, 100 - ROAD_LANE_OFFSET_M, 0.0, 10.0, 4.8, 100, 100 + ROAD_LANE_OFFSET_M, math.pi, 10.0, 4.8) is False
    # Vertically separated on different multi-bench spiral ramp tiers (>= 8.0 m): zero overlap!
    assert obb_overlap(100, 100, 0.0, 10.0, 4.8, 100, 100, 0.0, 10.0, 4.8, az=100.0, bz=91.5) is False


def test_two_way_road_lanes_and_minimum_following_distance():
    cfg = load_config()
    t = Terrain.from_config(cfg)
    layout = MineLayout()
    pit = Pit(t, 40.0, 150.0, 80.0, 80.0, 15.0, 5.0, (125.0, 190.0), batter_angle_deg=70.0, berm_width_m=4.0, ramp=False)
    dump = Dump(t, 360.0, 150.0, 90.0, 90.0, 10.0, (355.0, 190.0), kind="waste", repose_deg=37.0, max_lifts=4)
    layout.add_pit(pit, (125.0, 190.0))
    layout.add_dump(dump, (355.0, 190.0))
    layout.roads.add_road([(125.0, 190.0), (355.0, 190.0)])
    sim = MineSim.from_layout(cfg, t, layout)
    sim.assign_excavator(1, 1, spawn_trucks=False)
    for _ in range(4):
        sim.add_truck()
    sim.auto_blast = True

    # Force 2 trucks into haul at identical progress & 1 truck into return at same x
    t1, t2, t3, t4 = sim.trucks
    t1.route = sim.route
    t2.route = sim.route
    t3.route = sim.route
    t4.route = sim.route
    t1.set("haul", 0.0, 100.0)
    t2.set("haul", 0.0, 100.0)
    t3.set("return", 0.0, 100.0)
    t4.set("dump_queue", 0.0, 100.0)
    sim.env._now = 50.0  # midpoint for all 3 moving trucks

    poses = {p["id"]: p for p in sim.truck_poses()}
    # Outbound haul sits in south lane (y = 190 - 3 = 187), inbound return in north lane (y = 190 + 3 = 193)
    assert poses[t1.id]["y"] == pytest.approx(190.0 - ROAD_LANE_OFFSET_M, abs=0.2)
    assert poses[t3.id]["y"] == pytest.approx(190.0 + ROAD_LANE_OFFSET_M, abs=0.2)
    # Co-moving haul trucks t1 & t2 must maintain >= MIN_FOLLOW_DIST_M longitudinal separation
    dist_12 = math.hypot(poses[t1.id]["x"] - poses[t2.id]["x"], poses[t1.id]["y"] - poses[t2.id]["y"])
    assert dist_12 >= MIN_FOLLOW_DIST_M - 0.1
    assert check_vehicle_overlaps(list(poses.values()), sim.excavator_poses()) == []


def test_long_simulation_zero_overlaps_across_ramps_queues_and_intersections():
    """Sample every 60 s over a 12-hour T-junction run with 2 excavators & 10 trucks: ZERO overlaps."""
    sim = _make_t_junction_mine(n_excavators=2, n_trucks=10, ramp=True)
    total_samples = 720  # 12 hours at 60 s cadence
    seen_states: set[str] = set()
    for _ in range(total_samples):
        sim.run_for(60.0)
        ex_poses = sim.excavator_poses()
        tr_poses = sim.truck_poses(excavator_poses=ex_poses)
        for p in tr_poses:
            seen_states.add(p["state"])
        overlaps = check_vehicle_overlaps(tr_poses, ex_poses)
        assert overlaps == [], f"Overlap at t={sim.now:.1f}s: {overlaps}"

    # Verify we actually exercised ramps, queues, loading, hauling, dumping & returning
    assert {"ramp_down", "ramp_up", "haul", "return", "load", "dump"}.issubset(seen_states)
    assert abs(sim.mass_balance()["error_t"]) < 1e-6


def test_30_day_max_fleet_collision_stress_and_throughput_parity():
    """Item 4: 30-day stress test with max fleet (6 excavators + 20 trucks), zero overlaps,
    and throughput within 5% of baseline (824,734.5 t)."""
    BASELINE_30D_TONNES = 824_734.5
    sim = _make_t_junction_mine(n_excavators=6, n_trucks=20, ramp=True)

    # Sample every 30 minutes across the entire 30-day horizon (1,440 full-fleet collision checks)
    step_s = 1800.0
    n_steps = int((30 * 86400) // step_s)
    checked = 0
    for _ in range(n_steps):
        sim.run_for(step_s)
        ex_poses = sim.excavator_poses()
        tr_poses = sim.truck_poses(excavator_poses=ex_poses)
        overlaps = check_vehicle_overlaps(tr_poses, ex_poses)
        assert overlaps == [], f"Max-fleet overlap at t={sim.now:.1f}s (day {sim.now/86400:.2f}): {overlaps}"
        checked += 1

    assert checked == 1440
    # Throughput must stay within +/- 5% of baseline
    rel_diff = abs(sim.dumped_t - BASELINE_30D_TONNES) / BASELINE_30D_TONNES
    assert rel_diff <= 0.05, (
        f"30-day max-fleet throughput drifted {rel_diff * 100:.2f}% from baseline "
        f"({sim.dumped_t:,.1f} t vs {BASELINE_30D_TONNES:,.1f} t)"
    )
    # Exact mass & pit volume closure
    mb = sim.mass_balance()
    assert abs(mb["error_t"]) < 1e-4
    assert abs(mb["pit_volume_error_m3"]) < 1e-3
