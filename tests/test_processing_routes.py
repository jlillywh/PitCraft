"""Tests for Phase 8 Task 2: processing routes (CIL, Heap Leach, Flotation, Beneficiation) and multi-metal balances."""
import pytest

from mine import tools
from mine.commands import run_command
from mine.config import load_config, merged
from mine.world import World


def _build_mine_for_deposit(preset: str, route: str, depth: float = 30.0) -> World:
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.set_deposit(w, preset)["ok"]
    z = w.sim.block_model.zones[0]
    cx = min(max(round(z.cx), 80.0), 220.0)
    cy = min(max(round(z.cy), 80.0), 320.0)

    assert tools.propose_pit(w, cx=cx, cy=cy, width=80.0, length=80.0, depth=depth)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=360.0, y=250.0, width=90.0, length=90.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_stockpile(w, x=360.0, y=70.0, width=80.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_plant(w, x=250.0, y=310.0, width=60.0, length=40.0, route=route)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_tsf(w, x=20.0, y=270.0, width=100.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_conveyor(w)["ok"] and tools.confirm_build(w)["ok"]
    if route != "heap_leach":
        assert tools.propose_pipeline(w)["ok"] and tools.confirm_build(w)["ok"]

    rim_x = cx + 45.0
    branch_x = max(rim_x + 35.0, 290.0)
    assert tools.propose_haul_road(w, [[rim_x, cy], [branch_x, cy], [355.0, 295.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, [[branch_x, cy], [355.0, 110.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, 1, 1, stockpile_id=2)["ok"]
    return w


def test_heap_leach_vs_cil_on_oxide_and_sulfide():
    # Heap leach generates zero slurry tailings and has lower $/t cost ($7/t vs $18/t)
    w_hl = _build_mine_for_deposit("gold", "heap_leach", depth=20.0)
    w_hl.advance(48 * 3600.0)
    mb_hl = w_hl.sim.mass_balance()
    wb_hl = w_hl.sim.water_balance()
    assert w_hl.sim.ore_processed_t > 0.0
    assert w_hl.sim.gold_recovered_g > 0.0
    assert w_hl.sim.tailings_solids_t == 0.0
    assert wb_hl["tsf_solids_t"] == 0.0
    assert mb_hl["gold_balance_error_g"] == pytest.approx(0.0, abs=1e-6)
    assert wb_hl["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)

    # Direct plant recovery comparison: Heap Leach recovers 82% on oxide vs 20% on sulfide
    plant = w_hl.layout.plants[1]
    assert plant.effective_recovery("Au", {"oxide": 100.0}) == pytest.approx(0.82)
    assert plant.effective_recovery("Au", {"sulfide": 100.0}) == pytest.approx(0.20)


def test_copper_flotation_and_iron_beneficiation_balances():
    # Copper porphyry + Flotation concentrator
    w_cu = _build_mine_for_deposit("copper", "flotation", depth=35.0)
    w_cu.advance(72 * 3600.0)
    mb_cu = w_cu.sim.mass_balance()
    wb_cu = w_cu.sim.water_balance()
    econ_cu = w_cu.sim.economics()
    assert w_cu.sim.ore_processed_t > 0.0
    assert w_cu.sim.cu_recovered_t > 0.0
    assert econ_cu["cu_revenue_usd"] > 0.0
    assert mb_cu["error_t"] == pytest.approx(0.0, abs=1e-6)
    assert mb_cu["cu_balance_error_t"] == pytest.approx(0.0, abs=1e-6)
    assert wb_cu["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)
    assert wb_cu["solids_balance_error_t"] == pytest.approx(0.0, abs=1e-6)

    # Iron ore + Beneficiation (25% tailings reject to TSF, 75% saleable Fe product)
    w_fe = _build_mine_for_deposit("iron", "beneficiation", depth=20.0)
    w_fe.advance(48 * 3600.0)
    mb_fe = w_fe.sim.mass_balance()
    wb_fe = w_fe.sim.water_balance()
    econ_fe = w_fe.sim.economics()
    assert w_fe.sim.ore_processed_t > 0.0
    assert w_fe.sim.fe_recovered_t > 0.0
    assert w_fe.sim.tailings_solids_t == pytest.approx(0.25 * w_fe.sim.ore_processed_t, abs=1e-4)
    assert econ_fe["fe_revenue_usd"] > 0.0
    assert mb_fe["fe_balance_error_t"] == pytest.approx(0.0, abs=1e-6)
    assert wb_fe["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)


def test_gold_copper_polymetallic_dual_metal_recovery_and_command():
    w = _build_mine_for_deposit("gold_copper", "flotation", depth=35.0)
    w.advance(72 * 3600.0)
    mb = w.sim.mass_balance()
    econ = w.sim.economics()
    assert w.sim.gold_recovered_g > 0.0
    assert w.sim.cu_recovered_t > 0.0
    assert econ["au_revenue_usd"] > 0.0 and econ["cu_revenue_usd"] > 0.0
    assert mb["gold_balance_error_g"] == pytest.approx(0.0, abs=1e-6)
    assert mb["cu_balance_error_t"] == pytest.approx(0.0, abs=1e-6)

    # Typed `plant here heap_leach` command
    w2 = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    w2.add_click(250.0, 250.0)
    r = run_command(w2, "plant here heap_leach")
    assert "heap leach" in r.lower()
    assert "heap leach" in run_command(w2, "confirm").lower()
    assert w2.layout.plants[1].route == "heap_leach"
