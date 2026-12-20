import numpy as np
import pytest

from mine.terrain import Dump, Pit, Terrain

TOL = 1e-6


@pytest.fixture
def terrain():
    return Terrain(100, 80, 1.0, 100.0)


def test_grid_shape_and_flat_ground(terrain):
    assert terrain.heights.shape == (80, 100)
    assert np.all(terrain.heights == 100.0)
    assert terrain.volume_change() == 0.0


def test_cells_in_rect_counts(terrain):
    assert terrain.cells_in_rect(10, 20, 30, 15).size == 30 * 15
    assert terrain.cells_in_rect(-50, -50, 10, 10).size == 0
    # clipped at the map edge
    assert terrain.cells_in_rect(90, 70, 50, 50).size == 10 * 10


def test_pit_dig_removes_exact_volume(terrain):
    pit = Pit(terrain, 10, 10, 20, 10, depth=6, bench_height=3, start_xy=(30, 15))
    got = pit.dig(123.4)
    assert got == pytest.approx(123.4, abs=TOL)
    assert -terrain.volume_change() == pytest.approx(123.4, abs=TOL)
    assert pit.removed_bank_m3 == pytest.approx(123.4, abs=TOL)


def test_pit_never_exceeds_design_and_reaches_floor(terrain):
    pit = Pit(terrain, 10, 10, 20, 10, depth=7, bench_height=3, start_xy=(30, 15))
    assert pit.n_benches == 3
    design = pit.design_volume_m3
    assert design == pytest.approx(20 * 10 * 7)
    total = 0.0
    while not pit.complete:
        total += pit.dig(37.0)
    assert total == pytest.approx(design, abs=TOL)
    assert pit.dig(50.0) == 0.0
    footprint = terrain.flat[pit.cells]
    assert np.allclose(footprint, 93.0)
    # nothing outside the footprint moved
    mask = np.ones(terrain.flat.size, bool)
    mask[pit.cells] = False
    assert np.all(terrain.flat[mask] == 100.0)


def test_pit_mines_bench_by_bench(terrain):
    pit = Pit(terrain, 0, 0, 10, 10, depth=10, bench_height=5, start_xy=(10, 5))
    pit.dig(10 * 10 * 5 - 1.0)  # almost all of bench 1
    assert pit.bench == 0
    assert terrain.flat[pit.cells].min() >= 95.0 - TOL
    pit.dig(2.0)
    assert pit.bench == 1
    assert terrain.flat[pit.cells].min() >= 90.0 - TOL


def test_pit_digs_outward_from_start_point(terrain):
    pit = Pit(terrain, 0, 0, 20, 10, depth=5, bench_height=5, start_xy=(20, 5))
    pit.dig(5 * 10)  # ten full cells
    changed = np.flatnonzero(terrain.flat != 100.0)
    xs = [terrain.cell_center(i)[0] for i in changed]
    assert min(xs) > 15  # dug next to the loading point at the east edge


def test_dump_conserves_volume_and_respects_lift(terrain):
    dump = Dump(terrain, 50, 20, 20, 20, lift_height=4, tip_xy=(60, 45))
    placed = dump.place(1000.0)
    assert placed == pytest.approx(1000.0, abs=TOL)
    assert terrain.volume_change() == pytest.approx(1000.0, abs=TOL)
    assert terrain.flat[dump.cells].max() <= 104.0 + TOL


def test_dump_starts_new_lift_when_full(terrain):
    dump = Dump(terrain, 0, 0, 10, 10, lift_height=2, tip_xy=(5, 12))
    dump.place(dump.lift_capacity_m3 + 50.0)
    assert dump.lift == 1
    assert terrain.volume_change() == pytest.approx(250.0, abs=TOL)
    assert terrain.flat[dump.cells].max() <= 104.0 + TOL
    assert np.all(terrain.flat[dump.cells] >= 102.0 - TOL)


def test_dump_sloped_repose_angle_conserves_volume_on_place_and_reclaim(terrain):
    dump = Dump(terrain, 20, 20, 40, 40, lift_height=10, tip_xy=(15, 40), kind="ore", repose_deg=37.0)
    placed = dump.place(6500.0, tonnes=13000.0, gold_g=19500.0)
    assert placed == pytest.approx(6500.0, abs=TOL)
    assert terrain.volume_change(dump.cells) == pytest.approx(6500.0, abs=TOL)
    # Perimeter cells are capped by 37° slope, strictly lower than interior top cells
    xs = np.array([terrain.cell_center(int(c))[0] for c in dump.cells])
    ys = np.array([terrain.cell_center(int(c))[1] for c in dump.cells])
    zs = terrain.flat[dump.cells]
    edge_mask = (xs < 22.0) | (xs > 58.0) | (ys < 22.0) | (ys > 58.0)
    inner_mask = (xs > 32.0) & (xs < 48.0) & (ys > 32.0) & (ys < 48.0)
    assert zs[edge_mask].max() < zs[inner_mask].max() - 5.0
    # Reclaim reverses cleanly and preserves exact remaining terrain volume
    taken_t, taken_g = dump.reclaim(4000.0, density=2.7, swell=1.35)
    assert taken_t == pytest.approx(4000.0, abs=TOL)
    assert taken_g == pytest.approx(6000.0, abs=TOL)
    assert terrain.volume_change(dump.cells) == pytest.approx(dump.placed_loose_m3, abs=TOL)


def test_dirty_cells_reported_once(terrain):
    pit = Pit(terrain, 0, 0, 5, 5, depth=2, bench_height=2, start_xy=(0, 0))
    pit.dig(3.0)
    idx, z = terrain.pop_dirty()
    assert len(idx) == len(z) >= 2
    assert all(abs(terrain.flat[i] - v) < 1e-3 for i, v in zip(idx, z))
    assert terrain.pop_dirty() == ([], [])
