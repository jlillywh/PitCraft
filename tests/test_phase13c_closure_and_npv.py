"""Tests for Phase 13C: Mine Closure, Progressive Rehabilitation, Shift Availability & NPV/IRR Economics."""
import pytest

from mine import save, tools
from mine.config import load_config, merged
from mine.world import World


def test_progressive_rehabilitation_respreads_topsoil_reduces_bond_and_closes_balances(tmp_path):
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="gold_heap_leach")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(24 * 3600)

    lc_before = w.sim.lifecycle_economics()
    assert lc_before["disturbed_area_m2"] > 10000.0
    assert lc_before["rehab_pct"] == 0.0
    assert lc_before["closure_bond_usd"] > 0.0

    # Waste dump is id=2 in gold_heap_leach; Topsoil Pile is id=1
    ts_before = w.layout.dumps[1].placed_tonnes
    assert ts_before > 1000.0

    r = tools.rehabilitate_dump(w, dump_id=2, fraction=1.0)
    assert r["ok"], r
    assert r["rehab_frac"] == pytest.approx(1.0)
    assert r["topsoil_used_t"] > 0.0
    assert w.layout.dumps[1].placed_tonnes < ts_before
    assert r["rehab_cost_usd"] > 0.0
    assert r["closure_bond_usd"] < lc_before["closure_bond_usd"]
    assert r["rehab_pct"] > 0.0

    # Exact mass, topsoil, pit volume, and water balance closure!
    mb = w.sim.mass_balance()
    assert mb["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert mb["topsoil_balance_error_t"] == pytest.approx(0.0, abs=1e-5)
    assert mb["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-4)
    assert w.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)

    # Save/load roundtrip preserves dump rehab state and exact topsoil closure
    save.save_project(w, "p13c_rehab", tmp_path)
    w2 = World(cfg)
    save.load_project(w2, "p13c_rehab", tmp_path)
    assert w2.layout.dumps[2].rehab_frac == pytest.approx(1.0)
    assert w2.layout.dumps[2].rehab_area_m2 == pytest.approx(w.layout.dumps[2].rehab_area_m2)
    assert w2.sim.mass_balance()["topsoil_balance_error_t"] == pytest.approx(0.0, abs=1e-5)
    assert w2.sim.rehab_cost_usd == pytest.approx(w.sim.rehab_cost_usd)


def test_npv_irr_and_shift_availability_tools():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="gold_heap_leach")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(3 * 24 * 3600)

    r_sum = tools.closure_economics_summary(w)
    assert r_sum["ok"] is True
    assert "npv_usd" in r_sum and "closure_bond_usd" in r_sum
    assert r_sum["disturbed_area_m2"] > 0.0

    base_pass = w.sim._effective_pass_time_s()
    r_av = tools.set_shift_availability(w, availability=0.80)
    assert r_av["ok"] and r_av["availability_factor"] == pytest.approx(0.80)
    assert w.sim._effective_pass_time_s() == pytest.approx(base_pass / 0.80, rel=1e-3)
    assert tools.set_shift_availability(w, availability=0.20)["ok"] is False


def test_rehabilitate_disturbed_zero_tonne_waste_pad_for_low_strip_easy_deposits():
    """Bug-bash regression: students on low-strip easy deposits can rehabilitate a cleared waste pad."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.propose_pit(w, x=150.0, y=150.0, width=70.0, length=60.0, depth=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_topsoil_stockpile(w, x=50.0, y=150.0, width=60.0, length=50.0, lift_height=5.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=320.0, y=150.0, width=70.0, length=60.0, lift_height=10.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, points=[[145.0, 180.0], [115.0, 180.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert w.layout.dumps[2].placed_tonnes == 0.0

    r = tools.rehabilitate_dump(w, dump_id=2, fraction=1.0)
    assert r["ok"], r
    assert r["rehab_frac"] == pytest.approx(1.0)
    assert w.sim.mass_balance()["topsoil_balance_error_t"] == pytest.approx(0.0, abs=1e-5)
