"""Stage V58: Hot-path vectorization/caching bit-exact parity & performance regression tests."""
from __future__ import annotations

import math
import time

import numpy as np
import pytest

from mine.config import load_config
from mine.geology import BlockModel
from mine.roads import RoadNetwork
from mine.route import Route
from mine.scenarios import load_starter_scenario
from mine.terrain import Terrain
from mine import tools
from mine.world import World


def test_v58_terrain_add_flat_many_and_heights_setter_parity():
    t1 = Terrain(50.0, 40.0, 1.0, 100.0)
    t2 = Terrain(50.0, 40.0, 1.0, 100.0)
    cells = t1.cells_in_rect(10.0, 8.0, 20.0, 15.0)
    assert cells.size == 300

    for idx in cells:
        t1.set_flat(int(idx), float(t1.flat[idx]) + 0.125)
    t2.add_flat_many(cells, 0.125)

    assert np.array_equal(t1.heights, t2.heights)
    assert t1.pop_dirty() == t2.pop_dirty()
    assert t2.pop_dirty() == ([], [])

    # Replacing heights array must keep cached flat view in sync
    custom = np.full((t2.ny, t2.nx), 142.5, dtype=np.float64)
    t2.heights = custom
    assert float(t2.flat[0]) == pytest.approx(142.5)
    t2.set_flat(5, 145.0)
    assert float(t2.heights.reshape(-1)[5]) == pytest.approx(145.0)


def test_v58_route_travel_profile_matches_scalar_reference_on_valley_dem():
    cfg = load_config()
    cfg["terrain"]["dem_path"] = "sample"
    terrain = Terrain.from_config(cfg)
    pts = [[80.0, 90.0], [180.0, 140.0], [290.0, 210.0], [380.0, 260.0]]
    route = Route(pts)

    for reverse in (False, True):
        got = route.travel_profile(terrain, v_base=11.0, k_up=10.0, k_dn=4.0, reverse=reverse, sample_step_m=5.0)

        # Independent scalar reference calculation
        total_len = route.length
        n_steps = max(1, int(math.ceil(total_len / 5.0)))
        ds = total_len / n_steps
        s_vals = np.linspace(total_len, 0.0, n_steps + 1) if reverse else np.linspace(0.0, total_len, n_steps + 1)
        zs = [float(terrain.height_at(*route.point_at(float(s))[:2])) for s in s_vals]
        t_ref = 0.0
        gain_ref = 0.0
        for z0, z1 in zip(zs, zs[1:]):
            dz = z1 - z0
            if dz > 0.0:
                gain_ref += dz
            g = dz / ds
            if abs(g) < 1e-6:
                v_s = 11.0
            elif g > 0.0:
                v_s = 11.0 / (1.0 + 10.0 * g)
            else:
                v_s = 11.0 / (1.0 + 4.0 * (-g))
            t_ref += ds / max(0.5, v_s)

        assert got["travel_time_s"] == pytest.approx(t_ref, rel=1e-12, abs=1e-12)
        assert got["elev_gain_m"] == pytest.approx(round(gain_ref, 2), abs=1e-9)


def test_v58_road_network_shortest_path_cache_invalidation():
    rn = RoadNetwork(snap_m=10.0)
    r1 = rn.add_road([[0.0, 0.0], [100.0, 0.0], [100.0, 100.0]])
    p1 = rn.shortest_path((0.0, 0.0), (100.0, 100.0))
    assert p1 is not None and p1.length == pytest.approx(200.0)
    # Second call hits cache
    assert rn.shortest_path((0.0, 0.0), (100.0, 100.0)) is p1

    # Adding a diagonal shortcut must invalidate cache and return shorter route
    r2 = rn.add_road([[0.0, 0.0], [100.0, 100.0]])
    p2 = rn.shortest_path((0.0, 0.0), (100.0, 100.0))
    assert p2 is not None and p2.length == pytest.approx(math.hypot(100.0, 100.0))

    # Removing the shortcut must invalidate cache and revert to 200 m route
    assert rn.remove_road(r2) is True
    p3 = rn.shortest_path((0.0, 0.0), (100.0, 100.0))
    assert p3 is not None and p3.length == pytest.approx(200.0)

    # Replacing r1 must invalidate cache cleanly
    assert rn.replace_road(r1, [[0.0, 0.0], [50.0, 0.0], [100.0, 100.0]]) is True
    p4 = rn.shortest_path((0.0, 0.0), (100.0, 100.0))
    assert p4 is not None and p4.length == pytest.approx(50.0 + math.hypot(50.0, 100.0), abs=0.1)


@pytest.mark.parametrize("deposit", ["gold", "gold_copper", "copper", "iron"])
def test_v58_block_model_cell_geology_at_matches_individual_lookups(deposit):
    cfg = load_config()
    cfg["geology"]["deposit"] = deposit
    bm = BlockModel.from_config(cfg)
    pts = [
        (180.0, 180.0, 95.0),
        (180.0, 180.0, 75.0),
        (180.0, 180.0, 55.0),
        (25.0, 25.0, 90.0),
        (-10.0, 50.0, 90.0),   # out of bounds X
        (180.0, 180.0, 150.0), # above ground
    ]
    for x, y, z in pts:
        au, cu, fe, dom, paf = bm.cell_geology_at(x, y, z)
        el = bm.element_grades_at(x, y, z)
        assert au == el["Au"]
        assert cu == el["Cu"]
        assert fe == el["Fe"]
        assert dom == bm.domain_at(x, y, z)
        assert paf is bm.is_paf_at(x, y, z)


def test_v58_ten_day_full_mine_advance_fast_and_closed():
    w = World()
    assert load_starter_scenario(w, "copper_flotation")["ok"] is True
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"] is True
    assert tools.strip_overburden(w, pit_id=1)["ok"] is True

    t0 = time.perf_counter()
    w.advance(10 * 86400.0)
    elapsed = time.perf_counter() - t0
    s = w.sim.stats()

    assert elapsed < 12.0, f"10-day copper_flotation advance regressed to {elapsed:.2f}s"
    assert s["tonnes_dug"] > 200_000.0
    assert abs(s["mass_balance_error_t"]) < 1e-4
    assert abs(s["water_balance_error_m3"]) < 1e-3
