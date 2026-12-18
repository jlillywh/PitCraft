"""Tests for Phase 8 Task 3: PAF/ARD waste rock segregation, cover efficiency, lime neutralization, and closed balances."""
import pytest

from mine import tools
from mine.commands import run_command
from mine.config import load_config, merged
from mine.world import World


def _build_deep_sulfide_mine(with_paf_dump: bool) -> World:
    # Make sulfide start shallower (10 m) so a 20 m pit mines substantial PAF sulfide waste quickly in tests
    cfg = merged(
        load_config(),
        {
            "scenario": {"start": "bare"},
            "geology": {
                "deposit": "gold",
                "overburden_depth_m": 2.0,
                "oxide_depth_m": 6.0,
                "transition_depth_m": 10.0,
            },
        },
    )
    w = World(cfg)
    # Pit in barren host rock (SW corner away from main ore zone) so rock is waste (NAF shallow, PAF deep)
    assert tools.propose_pit(w, x=20.0, y=20.0, width=70.0, length=70.0, depth=20.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    # NAF Waste dump 1
    assert tools.propose_dump(w, x=240.0, y=40.0, width=90.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    # Road pit 1 -> dump 1
    assert tools.propose_haul_road(w, [[95.0, 55.0], [180.0, 55.0], [235.0, 80.0]])["ok"]
    assert tools.confirm_build(w)["ok"]

    if with_paf_dump:
        w.add_click(285.0, 210.0)
        assert "proposed paf waste dump" in run_command(w, "paf dump here 90 80").lower()
        assert "built paf waste dump 2" in run_command(w, "confirm").lower()
        assert tools.propose_haul_road(w, [[180.0, 55.0], [235.0, 210.0]])["ok"]
        assert tools.confirm_build(w)["ok"]
        assert "paf dump 2" in run_command(w, "assign 1 1 none 2").lower()
    else:
        assert tools.assign_excavator(w, 1, 1)["ok"]
    return w


def test_paf_segregation_reduces_ard_and_closes_all_balances():
    w_unseg = _build_deep_sulfide_mine(with_paf_dump=False)
    w_seg = _build_deep_sulfide_mine(with_paf_dump=True)

    # Mine the pit out + run 5 days so ARD accumulates clearly
    w_unseg.advance(12 * 86400.0)
    w_seg.advance(12 * 86400.0)

    wb_u = w_unseg.sim.water_balance()
    wb_s = w_seg.sim.water_balance()

    # Unsegregated: all PAF ends up in standard dump, generating much higher ARD acidity & lime cost
    assert wb_u["paf_waste_unsegregated_t"] > 10000.0
    assert wb_u["paf_waste_segregated_t"] == 0.0
    assert wb_u["ard_acidity_kg"] > 0.0

    # Segregated: almost all PAF goes to engineered PAF dump 2 -> ~90% lower ARD acidity!
    assert wb_s["paf_waste_segregated_t"] > 10000.0
    assert wb_s["paf_waste_unsegregated_t"] < wb_u["paf_waste_unsegregated_t"] * 0.1
    assert wb_s["ard_acidity_kg"] < wb_u["ard_acidity_kg"] * 0.25

    # Lime stoichiometry & economics check
    assert wb_u["lime_consumed_kg"] == pytest.approx(wb_u["ard_neutralized_kg"] * 0.74, abs=1e-4)
    econ_u = w_unseg.sim.economics()
    econ_s = w_seg.sim.economics()
    assert econ_u["ard_treatment_cost_usd"] == pytest.approx(wb_u["lime_consumed_kg"] * 0.25, abs=0.05)
    assert econ_s["ard_treatment_cost_usd"] < econ_u["ard_treatment_cost_usd"] * 0.25

    # All balances close to < 1e-6 on both runs
    for w in (w_unseg, w_seg):
        mb = w.sim.mass_balance()
        wb = w.sim.water_balance()
        assert mb["error_t"] == pytest.approx(0.0, abs=1e-6)
        assert mb["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-6)
        assert mb["gold_balance_error_g"] == pytest.approx(0.0, abs=1e-6)
        assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)
        assert wb["waste_split_error_t"] == pytest.approx(0.0, abs=1e-6)
        assert wb["acidity_balance_error_kg"] == pytest.approx(0.0, abs=1e-6)


def test_ard_treatment_toggle_controls_lime_and_untreated_acidity():
    w = _build_deep_sulfide_mine(with_paf_dump=False)
    assert "disabled" in run_command(w, "ard treat off").lower()
    w.advance(8 * 86400.0)

    wb_off = w.sim.water_balance()
    assert wb_off["ard_acidity_kg"] > 0.0
    assert wb_off["ard_untreated_kg"] == pytest.approx(wb_off["ard_acidity_kg"], abs=1e-6)
    assert wb_off["ard_neutralized_kg"] == 0.0
    assert wb_off["lime_consumed_kg"] == 0.0
    assert w.sim.economics()["ard_treatment_cost_usd"] == 0.0

    # Turn lime treatment on and advance 2 more days
    assert "enabled" in run_command(w, "ard treat on").lower()
    w.advance(2 * 86400.0)
    wb_on = w.sim.water_balance()
    assert wb_on["ard_neutralized_kg"] > 0.0
    assert wb_on["lime_consumed_kg"] > 0.0
    assert wb_on["acidity_balance_error_kg"] == pytest.approx(0.0, abs=1e-6)
