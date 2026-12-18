import math

import pytest

from mine.config import bucket_payload_t, kmh_to_ms, merged
from mine.haulage import MineSim
from mine.route import Route

TOL = 1e-6


def passes_per_load(cfg):
    b, cap = bucket_payload_t(cfg), cfg["trucks"]["payload_t"]
    n = 1
    while n * b < cap - 0.5 * b:
        n += 1
    return n


def cycle_time(cfg, route_len):
    tk = cfg["trucks"]
    return (tk["spot_time_s"] + passes_per_load(cfg) * cfg["excavator"]["pass_time_s"]
            + route_len / kmh_to_ms(tk["speed_loaded_kmh"]) + tk["dump_time_s"]
            + route_len / kmh_to_ms(tk["speed_empty_kmh"]))


def check_balance(sim):
    """Mass ledger closes and terrain volumes match the tonnes."""
    mb = sim.mass_balance()
    assert abs(mb["error_t"]) < TOL
    rho, swell = sim.density, sim.swell
    pit_removed_m3 = -sim.terrain.volume_change(sim.pit.cells)
    dump_added_m3 = sim.terrain.volume_change(sim.dump.cells)
    assert pit_removed_m3 * rho == pytest.approx(mb["dug_t"], abs=1e-4)
    assert dump_added_m3 == pytest.approx(mb["dumped_t"] / rho * swell, abs=1e-4)
    # Only the pit and dump footprints change.
    assert sim.terrain.volume_change() == pytest.approx(dump_added_m3 - pit_removed_m3, abs=1e-4)


def test_bucket_payload_formula(cfg):
    ex, mat = cfg["excavator"], cfg["material"]
    expected = ex["bucket_m3"] * ex["fill_factor"] / mat["swell_factor"] * mat["bank_density_t_m3"]
    assert bucket_payload_t(cfg) == pytest.approx(expected)


def test_route_lookup():
    r = Route([[0, 0], [30, 0], [30, 40]])
    assert r.length == pytest.approx(70)
    assert r.point_at(15)[:2] == pytest.approx((15, 0))
    x, y, h = r.point_at(50)
    assert (x, y) == pytest.approx((30, 20))
    assert h == pytest.approx(math.pi / 2)
    assert r.point_at(999)[:2] == pytest.approx((30, 40))


def test_single_truck_cycle_matches_hand_calc(small_cfg):
    sim = MineSim(small_cfg)
    ct = cycle_time(small_cfg, sim.route.length)
    ret = sim.route.length / kmh_to_ms(small_cfg["trucks"]["speed_empty_kmh"])
    # The k-th dump finishes at (k - 1) * ct + (ct - return time).
    sim.run_for(3 * ct - ret - 1.0)
    assert sim.loads_dumped == 2
    sim.run_for(2.0)
    assert sim.loads_dumped == 3
    t = sim.trucks[0]
    assert t.queue_time_s == pytest.approx(0.0)
    expected_payload = passes_per_load(small_cfg) * bucket_payload_t(small_cfg)
    assert sim.dumped_t == pytest.approx(3 * expected_payload)


def test_mass_balance_holds_throughout(cfg):
    sim = MineSim(merged(cfg, {"trucks": {"count": 4}}))
    for _ in range(400):
        sim.run_for(37.3)  # odd step so checks land mid-pass, mid-haul, mid-dump
        check_balance(sim)
    assert sim.loads_dumped > 10


def test_pit_runs_to_completion(small_cfg):
    sim = MineSim(merged(small_cfg, {"trucks": {"count": 3}}))
    sim.run_for(48 * 3600)
    assert sim.pit.complete
    design_t = sim.pit.design_volume_m3 * sim.density
    assert sim.dug_t == pytest.approx(design_t, abs=1e-4)
    assert sim.dumped_t == pytest.approx(design_t, abs=1e-4)
    assert all(t.state == "parked" and t.payload_t == 0 for t in sim.trucks)
    check_balance(sim)
    assert sim.terrain.flat[sim.pit.cells] == pytest.approx(
        small_cfg["terrain"]["ground_elevation_m"] - small_cfg["pit"]["depth_m"])


def _activity_intervals(truck, end_time):
    h = truck.history
    out = []
    for k, (state, t0, _) in enumerate(h):
        t1 = h[k + 1][1] if k + 1 < len(h) else end_time
        out.append((state, t0, t1))
    return out


def test_excavator_loads_one_truck_at_a_time(small_cfg):
    sim = MineSim(merged(small_cfg, {"trucks": {"count": 5}}))
    sim.run_for(3 * 3600)
    busy = []
    for t in sim.trucks:
        busy += [(a, b) for s, a, b in _activity_intervals(t, sim.now) if s in ("spot", "load") and b > a]
    busy.sort()
    for (a0, b0), (a1, b1) in zip(busy, busy[1:]):
        assert a1 >= b0 - TOL, "two trucks under the excavator at once"
    # With 5 trucks on a short haul there must be queueing.
    assert sum(t.queue_time_s for t in sim.trucks) > 0


def test_productivity_capped_by_excavator(small_cfg):
    cfg = merged(small_cfg, {"trucks": {"count": 8}, "pit": {"depth_m": 30}})
    sim = MineSim(cfg)
    sim.run_for(4 * 3600)
    per_load_s = cfg["trucks"]["spot_time_s"] + passes_per_load(cfg) * cfg["excavator"]["pass_time_s"]
    max_tph = passes_per_load(cfg) * bucket_payload_t(cfg) / per_load_s * 3600
    tph = sim.dumped_t / 4.0
    assert tph <= max_tph + 1e-6
    assert tph > 0.9 * max_tph  # over-trucked: the excavator is the bottleneck


def test_add_and_remove_trucks(small_cfg):
    sim = MineSim(small_cfg)
    sim.add_truck()
    sim.add_truck()
    assert sim.active_trucks == 3
    retired = sim.remove_truck()
    assert retired.retire and sim.active_trucks == 2
    sim.run_for(3600)
    assert retired not in sim.trucks
    assert len(sim.trucks) == 2
    check_balance(sim)


def test_snapshot_shapes(cfg):
    sim = MineSim(cfg)
    sim.run_for(600)
    snap = sim.snapshot()
    assert len(snap["trucks"]) == cfg["trucks"]["count"]
    assert {"x", "y", "z", "heading", "state", "payload_t"} <= set(snap["trucks"][0])
    assert snap["terrain_diff"]["idx"], "digging should report changed cells"
    assert sim.snapshot()["terrain_diff"]["idx"] == []
    for t in snap["trucks"]:
        assert 0 <= t["x"] <= cfg["terrain"]["width_m"] and 0 <= t["y"] <= cfg["terrain"]["length_m"]
