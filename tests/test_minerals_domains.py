"""Tests for Phase 8 Task 1: mineral presets (gold, gold_copper, copper, iron) and ore domains."""
import numpy as np
import pytest

from mine import tools
from mine.commands import run_command
from mine.config import load_config, merged
from mine.geology import DEPOSIT_PRESETS, BlockModel
from mine.world import World


@pytest.mark.parametrize("preset", ["gold", "gold_copper", "copper", "iron"])
def test_all_deposit_presets_generate_localized_mineralization(preset):
    cfg = merged(load_config(), {"geology": {"deposit": preset}})
    bm = BlockModel.from_config(cfg)
    assert bm.deposit == preset
    assert bm.primary_element == DEPOSIT_PRESETS[preset]["primary_element"]

    summary = bm.true_summary()
    assert summary["max_grade_gt"] > DEPOSIT_PRESETS[preset]["default_cutoff"]
    assert 0.01 < summary["ore_fraction"] < 0.45

    # Reproducibility with same seed
    bm2 = BlockModel.from_config(cfg)
    assert np.array_equal(bm.grades_gt, bm2.grades_gt)
    assert np.array_equal(bm.domains, bm2.domains)


def test_domains_progress_with_depth_and_paf_classification():
    # Gold/Copper deposits: sulfide rock at depth is PAF, shallow overburden/oxide is NAF
    bm_au = BlockModel.from_config(merged(load_config(), {"geology": {"deposit": "gold"}}))
    assert bm_au.domain_at(200.0, 200.0, 99.0) == "overburden"
    assert bm_au.domain_at(200.0, 200.0, 90.0) == "oxide"
    assert bm_au.domain_at(200.0, 200.0, 78.0) == "transition"
    assert bm_au.domain_at(200.0, 200.0, 60.0) == "sulfide"

    assert bm_au.is_paf_at(200.0, 200.0, 99.0) is False
    assert bm_au.is_paf_at(200.0, 200.0, 90.0) is False
    assert bm_au.is_paf_at(200.0, 200.0, 60.0) is True

    # Ironstone deposit: no PAF sulfide rock
    bm_fe = BlockModel.from_config(merged(load_config(), {"geology": {"deposit": "iron"}}))
    assert bm_fe.is_paf_at(200.0, 200.0, 60.0) is False


def test_gold_copper_and_set_deposit_command():
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    r = run_command(w, "deposit copper")
    assert "copper porphyry" in r.lower()
    assert w.sim.block_model.deposit == "copper"
    assert w.sim.cutoff_grade_gt == pytest.approx(0.35)

    # Drill copper zone centre and check intervals carry domain, paf, and cu_pct
    z = w.sim.block_model.zones[0]
    dh = tools.drill(w, x=z.cx, y=z.cy, depth_m=50.0)["drillhole"]
    assert dh["primary_element"] == "Cu"
    assert dh["max_cu_pct"] > 1.0
    assert dh["has_paf"] is True
    assert all("domain" in iv and "paf" in iv for iv in dh["intervals"])

    # Switch to gold_copper polymetallic preset
    assert tools.set_deposit(w, "gold_copper")["ok"]
    assert w.sim.block_model.grades["Au"].max() > 2.5
    assert w.sim.block_model.grades["Cu"].max() > 0.8

    # Switch to iron preset
    assert tools.set_deposit(w, "iron")["ok"]
    assert w.sim.block_model.grades["Fe"].max() > 55.0
    assert w.sim.cutoff_grade_gt == pytest.approx(50.0)

    # Invalid preset rejected cleanly
    assert tools.set_deposit(w, "unobtainium")["ok"] is False
