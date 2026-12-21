"""Tests for Phase 16c (Kuz-Ram Fragmentation) & Phase 16d (Fuel, Energy & Carbon Ledger)."""
from __future__ import annotations

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.energy_blast import compute_energy_carbon_ledger, compute_kuz_ram
from mine.world import World


def test_kuz_ram_higher_powder_factor_reduces_p80_and_boosts_mill_efficiency():
    low = compute_kuz_ram(0.16)
    base = compute_kuz_ram(0.25)
    high = compute_kuz_ram(0.42)
    assert high["p80_mm"] < base["p80_mm"] < low["p80_mm"]
    assert high["mill_throughput_mult"] > base["mill_throughput_mult"] > low["mill_throughput_mult"]
    assert high["mill_energy_mult"] < base["mill_energy_mult"] < low["mill_energy_mult"]


def test_energy_carbon_ledger_and_set_powder_factor_tool():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="gold_heap_leach")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(24 * 3600)

    st = w.sim.stats()
    assert st["diesel_total_l"] > 0.0
    assert st["scope1_co2_t"] > 0.0
    assert st["total_co2_t"] == pytest.approx(st["scope1_co2_t"] + st["scope2_co2_t"], abs=0.02)
    assert st["blast_p80_mm"] > 50.0

    r = tools.set_powder_factor(w, powder_factor_kg_t=0.40)
    assert r["ok"] is True
    assert r["p80_mm"] < st["blast_p80_mm"]
    assert tools.set_powder_factor(w, powder_factor_kg_t=1.5)["ok"] is False

    # Grade penalty increases haul diesel burn
    flat_en = compute_energy_carbon_ledger(cfg, dug_t=10000, haul_tkm=5000, explosives_kg=2500, ore_processed_t=5000, max_route_grade_pct=0.0)
    steep_en = compute_energy_carbon_ledger(cfg, dug_t=10000, haul_tkm=5000, explosives_kg=2500, ore_processed_t=5000, max_route_grade_pct=10.0)
    assert steep_en["diesel_haul_l"] > flat_en["diesel_haul_l"]
    assert steep_en["scope1_co2_t"] > flat_en["scope1_co2_t"]
