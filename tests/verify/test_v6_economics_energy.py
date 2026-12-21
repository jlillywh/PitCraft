"""Stage V6 — Economics, Energy & Carbon Verification: cashflow, DCF NPV/IRR & Scope 1/2 ledger reconciliation."""
from __future__ import annotations

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.energy_blast import (
    ANFO_KG_CO2_PER_KG,
    DIESEL_KG_CO2_PER_L,
    ROUTE_BASE_KWH_T,
    compute_energy_carbon_ledger,
)
from mine.geology import TROY_OZ_G
from mine.plant import compute_lifecycle_economics
from mine.trace import SimTracer
from mine.world import World


@pytest.mark.parametrize("scenario_id", ["gold_heap_leach", "copper_flotation"])
def test_v6_cashflow_and_unit_costs_reconcile_with_physical_quantities(scenario_id: str, tmp_path):
    """Independent hand calculation of every revenue & cost line item vs sim.economics() at every 12 h step."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id=scenario_id)["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]

    ec_cfg = cfg["economics"]
    tracer = SimTracer("V6_economics", scenario=scenario_id)

    for _ in range(4):  # 48 h in 12 h steps
        w.advance(12 * 3600.0)
        sim = w.sim
        ec = sim.economics()

        hand_au_rev = (sim.gold_recovered_g / TROY_OZ_G) * float(ec_cfg["gold_price_usd_oz"])
        hand_cu_rev = sim.cu_recovered_t * float(ec_cfg.get("copper_price_usd_t", 9000.0))
        hand_mining = (sim.dug_t + sim.topsoil_stripped_t) * float(ec_cfg["mining_cost_usd_t"])
        hand_haul = sim.haul_tkm * float(ec_cfg["haul_cost_usd_tkm"])
        hand_blast = sim.explosives_kg * float(ec_cfg["explosives_cost_usd_kg"])
        hand_ga = (sim.env.now / 86400.0) * float(ec_cfg["ga_cost_usd_day"])

        assert ec["au_revenue_usd"] == pytest.approx(hand_au_rev, abs=0.10)
        assert ec["cu_revenue_usd"] == pytest.approx(hand_cu_rev, abs=0.10)
        assert ec["mining_cost_usd"] == pytest.approx(hand_mining, abs=0.10)
        assert ec["haul_cost_usd"] == pytest.approx(hand_haul, abs=0.10)
        assert ec["blasting_cost_usd"] == pytest.approx(hand_blast, abs=0.10)
        assert ec["ga_cost_usd"] == pytest.approx(hand_ga, abs=0.10)

        # Cash balance identity: budget + revenue - total_cost - capex == cash_balance
        hand_cash = ec["investor_budget_usd"] + ec["revenue_usd"] - ec["total_cost_usd"] - ec["capex_usd"]
        assert ec["cash_balance_usd"] == pytest.approx(hand_cash, abs=0.10)
        assert ec["project_cashflow_usd"] == pytest.approx(
            ec["revenue_usd"] - ec["total_cost_usd"] - ec["capex_usd"], abs=0.10
        )

        tracer.record_sim(sim, cash_err_usd=round(abs(ec["cash_balance_usd"] - hand_cash), 4))

    assert tracer.max_abs("cash_err_usd") < 0.10
    assert tracer.write_csv(tmp_path / f"v6_{scenario_id}.csv").exists()


def test_v6_npv_irr_and_payback_match_independent_dcf_hand_calculation():
    """Independent 1-year DCF hand calculation of NPV (@8%), IRR, and simple payback."""
    cfg = load_config()
    # Controlled case: CAPEX = $10M, 100 sim days, net_op_cf = $5M -> $50k/day;
    # remaining pit bank volume yields exact 265 remaining days -> total 365 days = 1.00 operating year!
    # At dug_t = 100,000 t over 100 d -> mine_tpd = 1,000 t/d -> 265 d remaining = 265,000 t = 265,000/2.7 bank m3.
    # Disturbed = 25,000 m2 @ $4/m2 -> closure_bond = $100,000.
    bank_dens = float(cfg["material"]["bank_density_t_m3"])
    econ = {"capex_usd": 10_000_000.0, "drilling_cost_usd": 0.0, "net_cashflow_usd": 5_000_000.0}
    lc = compute_lifecycle_economics(
        cfg,
        econ=econ,
        sim_time_s=100.0 * 86400.0,
        disturbed_area_m2=25_000.0,
        rehab_area_m2=0.0,
        rehab_cost_usd=0.0,
        remaining_pit_bank_m3=265_000.0 / bank_dens,
        dug_t=100_000.0,
        ore_stockpile_t=0.0,
        plant_tpd=0.0,
    )
    # Hand DCF: CF_0 = -10,000,000; CF_1 = +50,000 * 365 - 100,000 = +18,150,000
    hand_npv = -10_000_000.0 + 18_150_000.0 / 1.08
    hand_irr_pct = ((18_150_000.0 / 10_000_000.0) - 1.0) * 100.0
    hand_payback_d = 10_000_000.0 / 50_000.0

    assert lc["closure_bond_usd"] == pytest.approx(100_000.0, abs=1.0)
    assert lc["npv_usd"] == pytest.approx(hand_npv, abs=50.0)
    assert lc["irr_pct"] == pytest.approx(hand_irr_pct, abs=0.2)
    assert lc["payback_days"] == pytest.approx(hand_payback_d, abs=0.2)


def test_v6_energy_and_carbon_ledger_reconciles_with_physical_quantities():
    """Independent hand calculation of Scope 1 (diesel + ANFO) and Scope 2 (plant electricity) CO2e."""
    cfg = load_config()
    en = cfg.get("energy", {})
    res = compute_energy_carbon_ledger(
        cfg,
        dug_t=100_000.0,
        haul_tkm=50_000.0,
        explosives_kg=25_000.0,
        ore_processed_t=40_000.0,
        plant_route="cil",
        max_route_grade_pct=5.0,
        mill_energy_mult=1.0,
    )
    grade_mult = 1.0 + 0.04 * 5.0  # 1.20
    hand_diesel = 100_000.0 * float(en["diesel_dig_l_per_t"]) + 50_000.0 * float(en["diesel_haul_l_per_tkm"]) * grade_mult
    hand_kwh = 40_000.0 * float(ROUTE_BASE_KWH_T["cil"])
    hand_s1 = (hand_diesel * DIESEL_KG_CO2_PER_L + 25_000.0 * ANFO_KG_CO2_PER_KG) / 1000.0
    hand_s2 = (hand_kwh * float(en["grid_kg_co2_per_kwh"])) / 1000.0

    assert res["diesel_total_l"] == pytest.approx(hand_diesel, abs=0.5)
    assert res["plant_kwh"] == pytest.approx(hand_kwh, abs=0.5)
    assert res["scope1_co2_t"] == pytest.approx(hand_s1, abs=0.05)
    assert res["scope2_co2_t"] == pytest.approx(hand_s2, abs=0.05)
    assert res["total_co2_t"] == pytest.approx(hand_s1 + hand_s2, abs=0.05)
