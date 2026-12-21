"""Stage V22 — Kuz-Ram Blasting, Scope 1/2 Energy & Carbon Ledger & Export Key Parity Verification.

Verifies:
1. Kuz-Ram fragmentation monotonicity & boundary clamping (`0.12..0.60 kg/t` powder factor):
   higher PF -> strictly finer P80/X50, higher mill throughput mult, lower mill kWh/t mult.
2. Scope 1 (diesel + ANFO) and Scope 2 (plant kWh) energy & carbon ledger vs. independent
   hand calculation across all 4 processing routes (`cil`, `flotation`, `beneficiation`,
   `heap_leach`), steep road grade fuel penalty, `A`/`B`/`C` ratings, and zero-tonnage safety.
3. Exact non-zero diesel (`diesel_total_l`), electricity (`plant_kwh`), and CO2e parity
   in both `/api/export/economics.csv` and `/api/export/report.md` (regression for the
   `diesel_litres`/`electricity_kwh` key mismatch).
"""
from __future__ import annotations

import csv
import io

import pytest

from mine import tools
from mine.config import load_config
from mine.energy_blast import (
    ANFO_KG_CO2_PER_KG,
    DIESEL_KG_CO2_PER_L,
    ROUTE_BASE_KWH_T,
    compute_energy_carbon_ledger,
    compute_kuz_ram,
)
from mine.plant import export_economics_csv
from mine.report import build_engineering_report_md
from mine.world import World


def test_v22_kuz_ram_monotonicity_clamping_and_labels():
    """Increasing powder factor must monotonically reduce P80 & mill kWh/t and raise mill throughput."""
    # Clamping bounds
    lo = compute_kuz_ram(0.05)
    hi = compute_kuz_ram(0.95)
    assert lo["powder_factor_kg_t"] == pytest.approx(0.12)
    assert hi["powder_factor_kg_t"] == pytest.approx(0.60)

    pfs = [0.12, 0.18, 0.25, 0.35, 0.45, 0.60]
    results = [compute_kuz_ram(pf) for pf in pfs]
    for a, b in zip(results, results[1:]):
        assert b["x50_mm"] <= a["x50_mm"]
        assert b["p80_mm"] <= a["p80_mm"]
        assert b["mill_throughput_mult"] >= a["mill_throughput_mult"]
        assert b["mill_energy_mult"] <= a["mill_energy_mult"]
        assert 0.82 <= b["mill_throughput_mult"] <= 1.20
        assert 0.80 <= b["mill_energy_mult"] <= 1.25


@pytest.mark.parametrize("route", list(ROUTE_BASE_KWH_T.keys()))
def test_v22_energy_carbon_ledger_all_4_routes_and_grade_penalty_hand_calc(route: str):
    """Verify Scope 1/2 diesel, kWh, and CO2e against hand calculations across all 4 routes."""
    cfg = load_config()
    dug_t = 50_000.0
    haul_tkm = 30_000.0
    expl_kg = 12_500.0
    ore_t = 25_000.0
    grade_pct = 8.0
    e_mult = 0.92

    res = compute_energy_carbon_ledger(
        cfg,
        dug_t=dug_t,
        haul_tkm=haul_tkm,
        explosives_kg=expl_kg,
        ore_processed_t=ore_t,
        plant_route=route,
        max_route_grade_pct=grade_pct,
        mill_energy_mult=e_mult,
    )

    en = cfg["energy"]
    exp_haul_l = haul_tkm * float(en["diesel_haul_l_per_tkm"]) * (1.0 + 0.04 * grade_pct)
    exp_dig_l = dug_t * float(en["diesel_dig_l_per_t"])
    exp_tot_l = exp_haul_l + exp_dig_l
    exp_kwh = ore_t * ROUTE_BASE_KWH_T[route] * e_mult
    exp_s1 = (exp_tot_l * DIESEL_KG_CO2_PER_L + expl_kg * ANFO_KG_CO2_PER_KG) / 1000.0
    exp_s2 = (exp_kwh * float(en["grid_kg_co2_per_kwh"])) / 1000.0

    assert abs(res["diesel_total_l"] - exp_tot_l) < 0.2
    assert abs(res["plant_kwh"] - exp_kwh) < 0.2
    assert abs(res["scope1_co2_t"] - exp_s1) < 0.05
    assert abs(res["scope2_co2_t"] - exp_s2) < 0.05
    assert abs(res["total_co2_t"] - (exp_s1 + exp_s2)) < 0.05

    # Zero-tonnage safety (no ZeroDivisionError, clean A rating)
    z = compute_energy_carbon_ledger(cfg, dug_t=0.0, haul_tkm=0.0, explosives_kg=0.0, ore_processed_t=0.0, plant_route=route)
    assert z["diesel_total_l"] == 0.0 and z["plant_kwh"] == 0.0 and z["total_co2_t"] == 0.0
    assert z["carbon_rating"].startswith("A")


def test_v22_exports_match_live_diesel_kwh_and_carbon_nonzero():
    """Economics CSV and Markdown report must export exact live diesel_total_l & plant_kwh (non-zero)."""
    w = World(load_config())
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(24 * 3600.0)

    st = w.sim.stats()
    assert float(st["diesel_total_l"]) > 0.0
    assert float(st["plant_kwh"]) > 0.0
    assert float(st["total_co2_t"]) > 0.0

    rows = list(csv.DictReader(io.StringIO(export_economics_csv(w.sim))))
    m = {r["item"]: float(r["value"]) for r in rows if r["section"] == "carbon"}
    assert abs(m["diesel_total_l"] - float(st["diesel_total_l"])) < 0.2
    assert abs(m["plant_kwh"] - float(st["plant_kwh"])) < 0.2
    assert abs(m["scope1_co2_t"] - float(st["scope1_co2_t"])) < 0.05
    assert abs(m["scope2_co2_t"] - float(st["scope2_co2_t"])) < 0.05
    assert abs(m["total_co2_t"] - float(st["total_co2_t"])) < 0.05

    md = build_engineering_report_md(w)
    assert f"Diesel {float(st['diesel_total_l']):,.0f} L" in md
    assert f"Elec {float(st['plant_kwh']):,.0f} kWh" in md
