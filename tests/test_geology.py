"""Tests for Phase 4 Task 1: synthetic 3D gold block model."""
import numpy as np
import pytest

from mine.config import load_config
from mine.geology import TROY_OZ_G, BlockModel, grams_to_oz


def test_block_model_reproducible_and_seed_dependent():
    cfg = load_config()
    m1 = BlockModel.from_config(cfg)
    m2 = BlockModel.from_config(cfg)
    assert np.array_equal(m1.grades_gt, m2.grades_gt)
    assert m1.zones == m2.zones

    m_other = BlockModel(
        width_m=500.0, length_m=400.0, ground_elevation_m=100.0, seed=99
    )
    assert not np.array_equal(m1.grades_gt, m_other.grades_gt)
    assert m1.zones != m_other.zones


def test_block_model_grade_falloff_and_sparsity():
    cfg = load_config()
    bm = BlockModel.from_config(cfg)
    cutoff = cfg["geology"]["cutoff_grade_gt"]

    assert np.all(np.isfinite(bm.grades_gt))
    assert float(bm.grades_gt.min()) >= cfg["geology"]["background_grade_gt"] - 1e-9

    summary = bm.true_summary(cutoff)
    assert summary["max_grade_gt"] >= 2.5
    # Deposit should be localized so exploration matters (< 30% of all blocks above cutoff).
    assert 0.01 < summary["ore_fraction"] < 0.30

    # Grade decreases radially outward from each zone centre.
    for z in bm.zones:
        z_elev = bm.ground_elevation_m - z.depth_m
        g_center = bm.grade_at(z.cx, z.cy, z_elev)
        g_mid = bm.grade_at(z.cx + z.rx, z.cy, z_elev)
        g_far = bm.grade_at(z.cx + 2.5 * z.rx, z.cy, z_elev)
        assert g_center > g_mid > g_far
        assert g_center > cutoff


def test_grade_at_out_of_bounds_is_zero():
    bm = BlockModel.from_config(load_config())
    assert bm.grade_at(-1.0, 200.0, 90.0) == 0.0
    assert bm.grade_at(501.0, 200.0, 90.0) == 0.0
    assert bm.grade_at(200.0, -1.0, 90.0) == 0.0
    assert bm.grade_at(200.0, 401.0, 90.0) == 0.0
    assert bm.grade_at(200.0, 200.0, 105.0) == 0.0   # above original ground
    assert bm.grade_at(200.0, 200.0, -5.0) == 0.0    # below max_depth_m


def test_sample_drillhole_intervals_match_grade_at():
    bm = BlockModel.from_config(load_config())
    z = bm.zones[0]
    intervals = bm.sample_drillhole(z.cx, z.cy, depth_m=42.0, interval_m=5.0)

    assert intervals[0]["from_m"] == 0.0
    assert intervals[-1]["to_m"] == 42.0
    for prev, cur in zip(intervals, intervals[1:]):
        assert prev["to_m"] == cur["from_m"]
    for iv in intervals:
        expected = round(bm.grade_at(z.cx, z.cy, iv["z_mid"]), 3)
        assert iv["grade_gt"] == pytest.approx(expected)

    # Peak interval through the zone centre should exceed cutoff.
    assert max(iv["grade_gt"] for iv in intervals) > 2.5

    # Invalid collar or depth raises ValueError.
    with pytest.raises(ValueError):
        bm.sample_drillhole(-5.0, 100.0, 30.0)
    with pytest.raises(ValueError):
        bm.sample_drillhole(100.0, 100.0, 0.0)
    with pytest.raises(ValueError):
        bm.sample_drillhole(100.0, 100.0, 150.0)


def test_grams_to_oz_conversion():
    assert grams_to_oz(TROY_OZ_G) == pytest.approx(1.0)
    assert grams_to_oz(0.0) == 0.0
