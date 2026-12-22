"""Tests for Phase 15a: Seeded Procedural Geology, Difficulty Presets & Shareable Seed Codes."""
from __future__ import annotations

import numpy as np
import pytest

from mine import tools
from mine.config import load_config, merged
from mine.geology import BlockModel, decode_seed_code, encode_seed_code
from mine.world import World


def test_shareable_seed_code_roundtrip_and_validation():
    for dep, diff, sd, expected in (
        ("gold", "easy", 42, "AU-EASY-42"),
        ("gold_copper", "standard", 77, "AUCU-STD-77"),
        ("copper", "hard", 1337, "CU-HARD-1337"),
        ("iron", "easy", 9001, "FE-EASY-9001"),
    ):
        code = encode_seed_code(dep, diff, sd)
        assert code == expected
        parsed = decode_seed_code(code.lower())
        assert parsed == {"deposit": dep, "difficulty": diff, "seed": sd}

    for bad in ("AU-42", "XX-EASY-42", "AU-IMPOSSIBLE-42", "AU-EASY-notanint", "AU-EASY--5"):
        with pytest.raises(ValueError):
            decode_seed_code(bad)


def test_seeded_geology_reproducibility_and_difficulty_progression():
    # Identical seed + difficulty => bit-for-bit identical 3D grades & domains
    bm1 = BlockModel(500.0, 400.0, 100.0, seed=2026, deposit="gold", difficulty="easy")
    bm2 = BlockModel(500.0, 400.0, 100.0, seed=2026, deposit="gold", difficulty="easy")
    assert bm1.seed_code == "AU-EASY-2026"
    assert np.array_equal(bm1.grades_gt, bm2.grades_gt)
    assert np.array_equal(bm1.domains, bm2.domains)
    assert bm1.zones == bm2.zones

    # Different seed => distinct orebody
    bm_other = BlockModel(500.0, 400.0, 100.0, seed=9999, deposit="gold", difficulty="easy")
    assert not np.array_equal(bm1.grades_gt, bm_other.grades_gt)

    # Easy vs Hard: easy has compact shallower high-grade core, thinner overburden & deeper oxide
    bm_hard = BlockModel(500.0, 400.0, 100.0, seed=2026, deposit="gold", difficulty="hard")
    assert bm1.overburden_depth_m < bm_hard.overburden_depth_m
    assert bm1.oxide_depth_m > bm_hard.oxide_depth_m
    assert float(bm1.grades_gt.max()) > float(bm_hard.grades_gt.max())
    assert bm1.zones[0].depth_m < bm_hard.zones[0].depth_m
    # Shallow 0..25 m mining window has substantially more ore blocks on easy than hard
    shallow_easy_ore = int(np.sum(bm1.grades_gt[:5, :, :] >= 0.8))
    shallow_hard_ore = int(np.sum(bm_hard.grades_gt[:5, :, :] >= 0.8))
    assert shallow_easy_ore > shallow_hard_ore


def test_set_geology_seed_tool_with_shareable_code_and_drilling():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    r = tools.set_geology_seed(w, seed_code="AU-EASY-2026")
    assert r["ok"] is True
    assert r["seed_code"] == "AU-EASY-2026"
    assert w.sim.stats()["geology_seed_code"] == "AU-EASY-2026"
    assert w.sim.stats()["geology_difficulty"] == "easy"

    # Drill over the compact easy core and verify reproducible assays
    z0 = w.sim.block_model.zones[0]
    d1 = tools.drill_grid(w, x=z0.cx - 10.0, y=z0.cy - 10.0, width=20.0, length=20.0, spacing_m=20.0, depth_m=35.0)
    assert d1["ok"] and max(dh.max_grade_gt for dh in w.layout.drillholes.values()) >= 2.0

    # Invalid seed code returns ok=False cleanly
    bad = tools.set_geology_seed(w, seed_code="INVALID-CODE")
    assert bad["ok"] is False


@pytest.mark.parametrize("deposit", ("gold", "gold_copper", "copper", "iron"))
def test_easy_mode_concentrates_at_least_90pct_of_ore_in_compact_radius(deposit: str):
    """On easy mode across varied seeds and deposits, >= 90% of payable ore lies within a compact radius."""
    from mine.geology import DEPOSIT_PRESETS

    cutoff = float(DEPOSIT_PRESETS[deposit]["default_cutoff"])
    compact_radius_m = 90.0  # < 18% of 500 m map width
    seen_centroids: list[tuple[float, float]] = []
    seen_grids: list[np.ndarray] = []

    for seed in (7, 42, 101, 303, 2026):
        bm_a = BlockModel(500.0, 400.0, 100.0, seed=seed, deposit=deposit, difficulty="easy")
        bm_b = BlockModel(500.0, 400.0, 100.0, seed=seed, deposit=deposit, difficulty="easy")
        # Same seed => exact same orebody
        assert np.array_equal(bm_a.grades_gt, bm_b.grades_gt)
        assert np.array_equal(bm_a.domains, bm_b.domains)
        assert bm_a.zones == bm_b.zones

        ore_mask = bm_a.grades_gt >= cutoff
        kz, jy, ix = np.where(ore_mask)
        assert len(ix) > 0, f"Expected payable ore blocks for {deposit} easy seed={seed}"
        xs = (ix + 0.5) * bm_a.block_xy
        ys = (jy + 0.5) * bm_a.block_xy
        weights = bm_a.grades_gt[ore_mask]
        cx = float(np.sum(xs * weights) / np.sum(weights))
        cy = float(np.sum(ys * weights) / np.sum(weights))
        dist = np.hypot(xs - cx, ys - cy)

        ore_metal_frac = float(np.sum(weights[dist <= compact_radius_m]) / np.sum(weights))
        assert ore_metal_frac >= 0.90, (
            f"{deposit} easy seed={seed}: only {ore_metal_frac*100:.1f}% of ore within {compact_radius_m} m (< 90%)"
        )
        seen_centroids.append((round(cx, 1), round(cy, 1)))
        seen_grids.append(bm_a.grades_gt)

    # Varied seeds must produce distinct orebodies
    assert len(set(seen_centroids)) >= 4
    for i in range(1, len(seen_grids)):
        assert not np.array_equal(seen_grids[0], seen_grids[i])

    # Easy mode must be substantially more compact than hard mode for the same seed
    bm_hard = BlockModel(500.0, 400.0, 100.0, seed=42, deposit=deposit, difficulty="hard")
    h_mask = bm_hard.grades_gt >= cutoff
    _, hjy, hix = np.where(h_mask)
    hxs = (hix + 0.5) * bm_hard.block_xy
    hys = (hjy + 0.5) * bm_hard.block_xy
    hw = bm_hard.grades_gt[h_mask]
    hcx = float(np.sum(hxs * hw) / np.sum(hw))
    hcy = float(np.sum(hys * hw) / np.sum(hw))
    hard_frac = float(np.sum(hw[np.hypot(hxs - hcx, hys - hcy) <= compact_radius_m]) / np.sum(hw))
    assert hard_frac < 0.70, f"Expected hard mode to be dispersed (<70% within {compact_radius_m} m), got {hard_frac*100:.1f}%"
