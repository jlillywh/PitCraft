"""Stage V69: Hot-Path Profiling Pass 2 — Route.travel_profile, _excavator_xyz,
MineLayout.route_between, Dump.design_capacity_m3, and Pit._dig_internal caches & parity."""
from __future__ import annotations

import time

import pytest

from mine.config import load_config
from mine.layout import MineLayout
from mine.route import Route
from mine.scenarios import load_starter_scenario
from mine.terrain import Dump, Terrain
from mine.world import World


def test_v69_route_travel_profile_cache_matches_uncached_on_flat_and_valley_dem():
    cfg_dem = load_config()
    cfg_dem["terrain"]["dem_path"] = "sample"
    terr = Terrain.from_config(cfg_dem)
    r = Route([(120.0, 150.0), (240.0, 180.0), (360.0, 220.0)])

    p1 = r.travel_profile(terr, v_base=5.55, k_up=10.0, k_dn=4.0, reverse=False)
    p2 = r.travel_profile(terr, v_base=5.55, k_up=10.0, k_dn=4.0, reverse=False)
    assert p1 == p2
    assert p1["max_grade_pct"] > 0.0

    r1 = r.travel_profile(terr, v_base=9.72, k_up=5.0, k_dn=2.0, reverse=True)
    r2 = r.travel_profile(terr, v_base=9.72, k_up=5.0, k_dn=2.0, reverse=True)
    assert r1 == r2

    # Flat terrain fast-path returns exact flat_time_s
    t_flat = Terrain(500.0, 400.0, 1.0, 100.0)
    pf = r.travel_profile(t_flat, v_base=5.0, reverse=False)
    assert pf["travel_time_s"] == pytest.approx(r.length / 5.0, abs=1e-9)
    assert pf["grade_penalty_pct"] == 0.0


def test_v69_dump_design_capacity_cache_invalidates_on_expand_lifts_and_footprint():
    t = Terrain(250.0, 250.0, 1.0, 100.0)
    d = Dump(t, 40.0, 40.0, 80.0, 80.0, lift_height=8.0, tip_xy=(35.0, 80.0), kind="waste", repose_deg=37.0, max_lifts=2)
    cap1 = d.design_capacity_m3
    assert d.design_capacity_m3 == cap1

    d.expand_lifts(1)
    cap2 = d.design_capacity_m3
    assert cap2 > cap1

    d.expand_footprint("east", 20.0, tip_xy=(35.0, 80.0))
    cap3 = d.design_capacity_m3
    assert cap3 > cap2


def test_v69_route_between_cache_invalidates_on_road_mutation():
    t = Terrain(500.0, 400.0, 1.0, 100.0)
    layout = MineLayout()
    from mine.terrain import Pit
    pit = Pit(t, 60.0, 150.0, 80.0, 80.0, 15.0, 5.0, (145.0, 190.0))
    dump = Dump(t, 340.0, 150.0, 80.0, 80.0, 10.0, (335.0, 190.0))
    layout.add_pit(pit, (145.0, 190.0))
    layout.add_dump(dump, (335.0, 190.0))
    rid = layout.roads.add_road([(145.0, 190.0), (240.0, 240.0), (335.0, 190.0)])
    r_before = layout.route_between(1, 1)
    assert r_before is not None and r_before.length > 210.0

    # Straighten road -> cache must invalidate immediately
    layout.roads.replace_road(rid, [(145.0, 190.0), (335.0, 190.0)])
    r_after = layout.route_between(1, 1)
    assert r_after is not None and r_after.length == pytest.approx(190.0, abs=1.0)


def test_v69_copper_flotation_3d_bit_exact_and_fast():
    w = World(load_config())
    load_starter_scenario(w, "copper_flotation")
    t0 = time.perf_counter()
    w.sim.run_for(3 * 86400)
    dt = time.perf_counter() - t0
    mb = w.sim.mass_balance()
    assert abs(mb["error_t"]) < 1e-6
    assert abs(mb["pit_volume_error_m3"]) < 1e-3
    assert w.sim.dug_t == pytest.approx(261856.80, abs=0.05)
    assert w.sim.ore_processed_t == pytest.approx(11776.04, abs=0.05)
    assert w.sim.cu_recovered_t == pytest.approx(38.4182, abs=1e-3)
    assert dt < 5.0, f"Expected 3-day unprofiled copper_flotation < 5.0 s, got {dt:.2f} s"
