"""Tests for Phase 3 Task 3: Ramps (in-pit haul)."""
from __future__ import annotations

import math

import pytest

from mine import tools
from mine.config import bucket_payload_t, kmh_to_ms, load_config, merged
from mine.haulage import MineSim
from mine.world import World

TOL = 1e-6


def _passes_per_load(cfg: dict) -> int:
    b, cap = bucket_payload_t(cfg), cfg["trucks"]["payload_t"]
    n = 1
    while n * b < cap - 0.5 * b:
        n += 1
    return n


def _hand_cycle_time(cfg: dict, route_len: float, ramp_leg: float | None) -> float:
    tk = cfg["trucks"]
    base = (
        tk["spot_time_s"]
        + _passes_per_load(cfg) * cfg["excavator"]["pass_time_s"]
        + route_len / kmh_to_ms(tk["speed_loaded_kmh"])
        + tk["dump_time_s"]
        + route_len / kmh_to_ms(tk["speed_empty_kmh"])
    )
    if ramp_leg is None:
        return base
    rmp = cfg["ramp"]
    return (
        base
        + ramp_leg / kmh_to_ms(rmp["speed_empty_kmh"])
        + ramp_leg / kmh_to_ms(rmp["speed_loaded_kmh"])
    )


def _build_ramp_world(
    *,
    pit_rect: tuple[float, float, float, float] = (50.0, 150.0, 40.0, 40.0),
    depth: float = 15.0,
    bench_height: float = 5.0,
    batter_angle_deg: float = 70.0,
    berm_width_m: float = 4.0,
    route_len: float = 100.0,
    trucks: int = 1,
    ramp: bool = True,
    auto_blast: bool = True,
) -> World:
    cfg = merged(
        load_config(),
        {
            "scenario": {"start": "bare"},
            "pit_design": {"ramp": ramp},
            "blasting": {"auto_blast": auto_blast},
            "trucks": {"count": trucks},
        },
    )
    world = World(cfg)
    x, y, w, l = pit_rect
    lp_x = x + w + 5.0
    lp_y = y + l / 2.0
    tp_x = lp_x + route_len
    tp_y = lp_y
    dump_x = tp_x + 5.0
    dump_y = tp_y - 50.0

    assert tools.propose_pit(
        world,
        x=x,
        y=y,
        width=w,
        length=l,
        depth=depth,
        bench_height=bench_height,
        batter_angle_deg=batter_angle_deg,
        berm_width_m=berm_width_m,
    )["ok"]
    assert tools.confirm_build(world)["ok"]

    assert tools.propose_dump(world, x=dump_x, y=dump_y, width=100.0, length=100.0, lift_height=10.0)["ok"]
    assert tools.confirm_build(world)["ok"]

    assert tools.propose_haul_road(world, [[lp_x, lp_y], [tp_x, tp_y]])["ok"]
    assert tools.confirm_build(world)["ok"]

    assert tools.assign_excavator(world, 1, 1)["ok"]
    return world


def _assert_balance(sim: MineSim) -> None:
    mb = sim.mass_balance()
    assert abs(mb["error_t"]) < TOL
    assert mb["pit_volume_error_m3"] < TOL
    rho, swell = sim.density, sim.swell
    for pit in sim.mine_layout.pits.values():
        assert pit.in_situ_m3 + pit.blasted_in_place_m3 + pit.removed_bank_m3 == pytest.approx(
            pit.design_volume_m3, abs=TOL
        )
        assert -sim.terrain.volume_change(pit.cells) == pytest.approx(pit.removed_bank_m3, abs=1e-4)
    total_pit = sum(p.removed_bank_m3 for p in sim.mine_layout.pits.values())
    total_dump = sum(sim.terrain.volume_change(d.cells) for d in sim.mine_layout.dumps.values())
    assert total_pit * rho == pytest.approx(mb["dug_t"], abs=1e-4)
    assert total_dump == pytest.approx(mb["dumped_t"] / rho * swell, abs=1e-4)


def _completed_cycles(history: list[tuple[str, float, float]]) -> list[list[tuple[str, float, float]]]:
    """Group a ramp truck's history into complete cycles starting at 'ramp_down' and ending at 'return'."""
    cycles: list[list[tuple[str, float, float]]] = []
    cur: list[tuple[str, float, float]] = []
    for entry in history:
        if entry[0] == "ramp_down":
            cur = [entry]
        elif cur:
            cur.append(entry)
            if entry[0] == "return":
                cycles.append(cur)
                cur = []
    return cycles


def test_ramp_config_defaults():
    cfg = load_config()
    rmp = cfg["ramp"]
    assert rmp["grade"] == pytest.approx(0.10)
    assert rmp["speed_loaded_kmh"] == pytest.approx(10.0)
    assert rmp["speed_empty_kmh"] == pytest.approx(20.0)
    assert cfg["pit"]["ramp"] is False
    assert cfg["pit_design"]["ramp"] is True


def test_ramp_leg_length_max_of_horizontal_and_grade():
    world = _build_ramp_world(pit_rect=(50, 150, 40, 40), depth=15.0, bench_height=5.0)
    sim = world.sim
    # Grade-limited: horizontal 30 m, depth 10 m, grade 0.10 -> max(30, 100) = 100 m
    assert sim.ramp_leg_length((100.0, 170.0, 100.0), (70.0, 170.0, 90.0)) == pytest.approx(100.0)
    # Horizontal-limited: horizontal 80 m, depth 5 m, grade 0.10 -> max(80, 50) = 80 m
    assert sim.ramp_leg_length((150.0, 170.0, 100.0), (70.0, 170.0, 95.0)) == pytest.approx(80.0)


def test_single_truck_cycle_at_10m_bench_depth_matches_hand_calc():
    # Single 10 m bench so floor is 10 m below rim immediately; 40x40 pit keeps horiz <= 45 m < 100 m.
    # Therefore in-pit leg = max(horiz, 10 / 0.10) = 100.0 m exactly.
    world = _build_ramp_world(
        pit_rect=(50.0, 150.0, 40.0, 40.0),
        depth=10.0,
        bench_height=10.0,
        batter_angle_deg=90.0,
        berm_width_m=0.0,
        route_len=100.0,
        trucks=1,
        ramp=True,
    )
    sim = world.sim
    assert sim.pit.ramp is True
    assert sim.route.length == pytest.approx(100.0)

    expected_leg = 10.0 / 0.10  # 100 m
    ct = _hand_cycle_time(world.cfg, sim.route.length, expected_leg)
    ret = sim.route.length / kmh_to_ms(world.cfg["trucks"]["speed_empty_kmh"])

    # 3rd dump finishes at 3 * ct - ret. Check within 1 s.
    sim.run_for(3 * ct - ret - 0.5)
    assert sim.loads_dumped == 2
    sim.run_for(1.0)
    assert sim.loads_dumped == 3

    # Finish 3rd return and check recorded durations of the 3 full cycles.
    sim.run_for(ret + 1.0)
    truck = sim.trucks[0]
    cycles = _completed_cycles(truck.history)
    assert len(cycles) >= 3
    for cyc in cycles[:3]:
        states = [s for s, _, _ in cyc]
        assert states == ["ramp_down", "queue", "spot", "load", "ramp_up", "haul", "dump", "return"]
        dur = cyc[-1][2] - cyc[0][1]
        assert dur == pytest.approx(ct, abs=1.0)
        # Verify ramp legs individually: 100 m @ 20 km/h = 18 s, 100 m @ 10 km/h = 36 s
        rd = next(t1 - t0 for s, t0, t1 in cyc if s == "ramp_down")
        ru = next(t1 - t0 for s, t0, t1 in cyc if s == "ramp_up")
        assert rd == pytest.approx(18.0, abs=1e-6)
        assert ru == pytest.approx(36.0, abs=1e-6)
    _assert_balance(sim)


def test_wide_pit_uses_horizontal_distance_when_exceeding_grade_length():
    # Wide shallow pit (120 x 20 x 5 m): depth/grade = 50 m, but far end is > 100 m horizontally from rim.
    world = _build_ramp_world(
        pit_rect=(20.0, 150.0, 120.0, 20.0),
        depth=5.0,
        bench_height=5.0,
        batter_angle_deg=90.0,
        berm_width_m=0.0,
        route_len=100.0,
        trucks=1,
        ramp=True,
    )
    sim = world.sim
    # Mine ~75% of the pit so excavator is ~95 m horizontally west of loading point (145, 160).
    while sim.pit.removed_bank_m3 < 0.75 * sim.pit.design_volume_m3:
        sim.run_for(600.0)

    ex_pose = sim.excavator_pose()
    rx, ry = sim.route.start
    horiz = math.hypot(ex_pose["x"] - rx, ex_pose["y"] - ry)
    assert horiz > 80.0  # well above depth / grade = 50 m

    # Run two cycles so a fresh cycle completes at this horizontal distance
    sim.run_for(900.0)
    cycles = _completed_cycles(sim.trucks[0].history)
    last = cycles[-1]
    rd = next(t1 - t0 for s, t0, t1 in last if s == "ramp_down")
    ru = next(t1 - t0 for s, t0, t1 in last if s == "ramp_up")
    # Both legs must exceed the grade-only minimum (50 m -> 9 s down, 18 s up)
    assert rd > 80.0 / kmh_to_ms(20.0)
    assert ru > 80.0 / kmh_to_ms(10.0)
    assert ru == pytest.approx(2.0 * rd, abs=1.0)
    _assert_balance(sim)


def test_cycle_time_increases_as_pit_deepens():
    # 3-bench stepped pit: 40 x 40 x 15 m, bench_height = 5 m, batter = 70 deg, berm = 4 m.
    # Horiz <= 45 m on all benches, so legs are grade-limited:
    # bench 0 (5 m): 50 m, bench 1 (10 m): 100 m, bench 2 (15 m): 150 m.
    world = _build_ramp_world(
        pit_rect=(50.0, 150.0, 40.0, 40.0),
        depth=15.0,
        bench_height=5.0,
        batter_angle_deg=70.0,
        berm_width_m=4.0,
        route_len=100.0,
        trucks=1,
        ramp=True,
    )
    sim = world.sim
    pit = sim.pit
    assert pit.n_benches == 3

    bench_cycle_times: dict[int, float] = {}
    bench_ramp_up: dict[int, float] = {}

    for target_bench in (0, 1, 2):
        # Advance until we are cleanly on target_bench
        while pit.bench < target_bench and not pit.complete:
            sim.run_for(120.0)
        assert pit.bench == target_bench
        # Run 3 cycles on this bench so at least one full cycle starts and finishes on target_bench
        t_start = sim.now
        sim.run_for(1200.0)
        cycles = [c for c in _completed_cycles(sim.trucks[0].history) if c[0][1] >= t_start]
        assert cycles, f"no completed cycle captured on bench {target_bench}"
        # Pick the first cycle fully inside this bench
        cyc = cycles[0]
        bench_cycle_times[target_bench] = cyc[-1][2] - cyc[0][1]
        bench_ramp_up[target_bench] = next(t1 - t0 for s, t0, t1 in cyc if s == "ramp_up")

    assert bench_cycle_times[0] < bench_cycle_times[1] < bench_cycle_times[2]
    assert bench_ramp_up[0] < bench_ramp_up[1] < bench_ramp_up[2]

    # Each bench cycle time matches hand calculation to within 1 s
    for b, expected_leg in ((0, 50.0), (1, 100.0), (2, 150.0)):
        expected_ct = _hand_cycle_time(world.cfg, sim.route.length, expected_leg)
        assert bench_cycle_times[b] == pytest.approx(expected_ct, abs=1.0)
    _assert_balance(sim)


def test_truck_pose_on_ramp_and_loading_at_excavator():
    world = _build_ramp_world(
        pit_rect=(50.0, 150.0, 40.0, 40.0),
        depth=10.0,
        bench_height=10.0,
        batter_angle_deg=90.0,
        berm_width_m=0.0,
        route_len=100.0,
        trucks=1,
        ramp=True,
    )
    sim = world.sim
    truck = sim.trucks[0]
    rx, ry = sim.route.start
    rz = sim.terrain.height_at(rx, ry)  # 100.0
    ex0 = sim.excavator_pose()
    assert ex0["z"] == pytest.approx(90.0)

    # Halfway through ramp_down (leg = 100 m @ 20 km/h -> 18 s; midpoint at t = 9 s)
    sim.run_for(9.0)
    p_down = sim.truck_pose(truck)
    assert p_down["state"] == "ramp_down"
    assert p_down["payload_t"] == 0.0
    assert p_down["x"] == pytest.approx(0.5 * (rx + ex0["x"]), abs=0.05)
    assert p_down["y"] == pytest.approx(0.5 * (ry + ex0["y"]), abs=0.05)
    assert p_down["z"] == pytest.approx(0.5 * (rz + ex0["z"]), abs=0.05)
    expected_h_down = math.atan2(ex0["y"] - ry, ex0["x"] - rx)
    assert p_down["heading"] == pytest.approx(expected_h_down, abs=1e-3)

    # Mid-spot (t = 18 + 22.5 = 40.5 s): at the excavator on the bench floor
    sim.run_for(31.5)
    p_spot = sim.truck_pose(truck)
    ex_spot = sim.excavator_pose()
    assert p_spot["state"] == "spot"
    assert (p_spot["x"], p_spot["y"], p_spot["z"]) == pytest.approx(
        (ex_spot["x"], ex_spot["y"], ex_spot["z"]), abs=0.05
    )

    # Mid-load (t = 18 + 45 + 60 = 123 s): at the excavator on the bench floor, carrying rock
    sim.run_for(82.5)
    p_load = sim.truck_pose(truck)
    ex_load = sim.excavator_pose()
    assert p_load["state"] == "load"
    assert p_load["payload_t"] > 0.0
    assert (p_load["x"], p_load["y"], p_load["z"]) == pytest.approx(
        (ex_load["x"], ex_load["y"], ex_load["z"]), abs=0.05
    )

    # Halfway through ramp_up (starts at 18 + 45 + 120 = 183 s, duration 36 s -> midpoint at t = 201 s)
    sim.run_for(78.0)
    p_up = sim.truck_pose(truck)
    assert p_up["state"] == "ramp_up"
    assert p_up["payload_t"] > 0.0
    ex_x, ex_y, ex_z = truck.ramp_ex
    assert p_up["x"] == pytest.approx(0.5 * (ex_x + rx), abs=0.05)
    assert p_up["y"] == pytest.approx(0.5 * (ex_y + ry), abs=0.05)
    assert p_up["z"] == pytest.approx(0.5 * (ex_z + rz), abs=0.05)
    expected_h_up = math.atan2(ry - ex_y, rx - ex_x)
    assert p_up["heading"] == pytest.approx(expected_h_up, abs=1e-3)

    # Surface haul (starts at 183 + 36 = 219 s; check at t = 225 s)
    sim.run_for(24.0)
    p_haul = sim.truck_pose(truck)
    assert p_haul["state"] == "haul"
    assert p_haul["z"] == pytest.approx(rz, abs=0.05)


def test_ramp_false_and_demo_behave_exactly_as_before():
    # 1) Phase 1 demo: ramp is False, no ramp states ever, loading at rim
    demo = MineSim(load_config())
    assert demo.pit.ramp is False
    demo.run_for(20.0)  # truck 1 in spot at rim
    rx, ry = demo.route.start
    p0 = demo.truck_pose(demo.trucks[0])
    assert p0["state"] == "spot"
    assert (p0["x"], p0["y"]) == pytest.approx((rx, ry), abs=0.05)
    assert p0["z"] == pytest.approx(100.0, abs=0.05)

    demo.run_for(2 * 3600)
    for t in demo.trucks:
        states = {s for s, _, _ in t.history}
        assert "ramp_down" not in states
        assert "ramp_up" not in states
    _assert_balance(demo)

    # 2) Proposed pit with ramp=False: exact Phase 1 single-truck cycle time (no ramp leg)
    world_no_ramp = _build_ramp_world(
        pit_rect=(50.0, 150.0, 40.0, 40.0),
        depth=10.0,
        bench_height=10.0,
        batter_angle_deg=90.0,
        berm_width_m=0.0,
        route_len=100.0,
        trucks=1,
        ramp=False,
    )
    sim = world_no_ramp.sim
    assert sim.pit.ramp is False
    ct_no_ramp = _hand_cycle_time(world_no_ramp.cfg, sim.route.length, ramp_leg=None)
    ret = sim.route.length / kmh_to_ms(world_no_ramp.cfg["trucks"]["speed_empty_kmh"])
    sim.run_for(3 * ct_no_ramp - ret - 0.5)
    assert sim.loads_dumped == 2
    sim.run_for(1.0)
    assert sim.loads_dumped == 3
    for s, _, _ in sim.trucks[0].history:
        assert s not in ("ramp_down", "ramp_up")
    _assert_balance(sim)


def test_multi_truck_ramp_pit_mass_balance_throughout_and_to_completion():
    world = _build_ramp_world(
        pit_rect=(50.0, 150.0, 30.0, 30.0),
        depth=15.0,
        bench_height=5.0,
        batter_angle_deg=70.0,
        berm_width_m=4.0,
        route_len=120.0,
        trucks=4,
        ramp=True,
    )
    sim = world.sim
    pit = sim.pit
    assert pit.n_benches == 3
    map_w = world.cfg["terrain"]["width_m"]
    map_l = world.cfg["terrain"]["length_m"]
    seen_states: set[str] = set()

    # Sample at odd intervals throughout the run until pit completion
    for _ in range(2500):
        sim.run_for(23.7)
        _assert_balance(sim)
        for t in sim.trucks:
            pose = sim.truck_pose(t)
            seen_states.add(pose["state"])
            assert 0.0 <= pose["x"] <= map_w
            assert 0.0 <= pose["y"] <= map_l
            assert 85.0 - 1e-3 <= pose["z"] <= 100.0 + 1e-3
        if pit.complete and all(t.state == "parked" for t in sim.trucks):
            break

    assert pit.complete
    assert all(t.state == "parked" and t.payload_t == 0.0 for t in sim.trucks)
    assert {"ramp_down", "queue", "spot", "load", "ramp_up", "haul", "dump", "return", "parked"} <= seen_states
    design_t = pit.design_volume_m3 * sim.density
    assert sim.dug_t == pytest.approx(design_t, abs=1e-4)
    assert sim.dumped_t == pytest.approx(design_t, abs=1e-4)
    _assert_balance(sim)


def test_pit_wall_ramp_geometry_descends_at_design_grade_along_walls():
    world = _build_ramp_world(
        pit_rect=(155.0, 150.0, 90.0, 80.0),
        depth=20.0,
        bench_height=5.0,
        batter_angle_deg=70.0,
        berm_width_m=4.0,
        route_len=100.0,
        trucks=2,
        ramp=True,
    )
    sim = world.sim
    # Dig into Bench 2 (10 m deep) so wall ramp spirals around at least 2 walls
    while sim.pit.bench < 2 and not sim.pit.complete:
        sim.run_for(1200.0)
    layout = sim.layout()
    wr = layout["pits"][0]["wall_ramp"]
    assert wr is not None
    assert wr["width_m"] == pytest.approx(12.0)
    assert wr["drop_m"] >= 10.0 - 1e-3
    pts = wr["points"]
    assert len(pts) >= 10
    # Monotonic descent from rim to floor
    zs = [p[2] for p in pts]
    assert zs[0] == pytest.approx(100.0, abs=0.1)
    assert all(zs[i + 1] <= zs[i] + 1e-6 for i in range(len(zs) - 1))
    # All points after the rim portal stay strictly inside the pit walls
    for x, y, _ in pts[1:]:
        assert 155.0 <= x <= 245.0
        assert 150.0 <= y <= 230.0
    # Total horizontal run of sloped wall portion matches drop / 0.10
    foot_idx = wr["foot_index"]
    wall_run = sum(
        math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
        for i in range(1, foot_idx)
    )
    assert wall_run >= wr["drop_m"] / 0.10 - 15.0
