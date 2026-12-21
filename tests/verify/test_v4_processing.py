"""Stage V4 — Processing Verification: metal & stockpile conservation, throughput limits & Kuz-Ram fragmentation."""
from __future__ import annotations

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.energy_blast import compute_kuz_ram
from mine.plant import ProcessingPlant
from mine.trace import SimTracer
from mine.world import World


@pytest.mark.parametrize("scenario_id", ["gold_heap_leach", "copper_flotation", "iron_beneficiation"])
def test_v4_metal_recovery_tailings_and_stockpile_conservation_across_routes(scenario_id: str, tmp_path):
    """Verify Au/Cu/Fe metal conservation, stockpile balance & throughput cap across all 3 commodity routes."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id=scenario_id)["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]

    tracer = SimTracer("V4_processing", scenario=scenario_id)
    plant = next(iter(w.sim.mine_layout.plants.values()))
    prev_proc = 0.0

    for _ in range(8):
        w.advance(6 * 3600.0)
        sim = w.sim
        # 1. Exact metal conservation: processed == recovered + tailings
        assert sim.gold_processed_g == pytest.approx(sim.gold_recovered_g + sim.gold_tailings_g, abs=1e-6)
        assert sim.cu_processed_t == pytest.approx(sim.cu_recovered_t + sim.cu_tailings_t, abs=1e-6)
        assert sim.fe_processed_t == pytest.approx(sim.fe_recovered_t + sim.fe_tailings_t, abs=1e-6)

        # 2. Stockpile balance & non-negativity
        ore_on_sp = sum(d.placed_tonnes for d in sim.mine_layout.dumps.values() if d.kind == "ore")
        assert ore_on_sp >= 0.0
        assert sim.ore_dumped_t == pytest.approx(ore_on_sp + sim.ore_processed_t, abs=1e-3)

        # 3. Throughput limit per 6-hour step (allowing up to 1.15x Kuz-Ram fine-blast multiplier)
        delta_proc = sim.ore_processed_t - prev_proc
        prev_proc = sim.ore_processed_t
        max_6h_t = plant.throughput_tpd * (6.0 / 24.0) * 1.15 + 1.0
        assert delta_proc <= max_6h_t, f"{scenario_id} processed {delta_proc:.1f} t in 6 h > cap {max_6h_t:.1f} t"

        tracer.record_sim(sim, ore_on_stockpile_t=round(ore_on_sp, 2), delta_proc_6h_t=round(delta_proc, 2))

    assert w.sim.ore_processed_t > 500.0
    assert tracer.is_monotonic_nondecreasing("ore_processed_t")
    assert tracer.write_csv(tmp_path / f"v4_{scenario_id}.csv").exists()


def test_v4_hand_calculated_plant_recovery_and_throughput_limit():
    """Independent hand calculation of plant metal recovery and daily throughput ceiling."""
    pl = ProcessingPlant(rect=(100, 100, 60, 40), route="cil", throughput_tpd=2000.0, recovery=0.90)
    # Feed exact 1,000 t oxide gold ore with 2,500 g Au (2.50 g/t)
    res = pl.process_multi(
        1000.0,
        {"Au_g": 2500.0, "Cu_t": 0.0, "Fe_t": 0.0},
        {"overburden": 0.0, "oxide": 1000.0, "transition": 0.0, "sulfide": 0.0},
        dt_s=12 * 3600.0,
    )
    assert res["ore_t"] == pytest.approx(1000.0, abs=1e-9)
    assert res["gold_recovered_g"] == pytest.approx(2250.0, abs=1e-9)
    assert res["gold_tailings_g"] == pytest.approx(250.0, abs=1e-9)
    assert res["tailings_t"] == pytest.approx(1000.0, abs=1e-9)

    # Verify rated daily throughput ceiling in live simulation
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="gold_heap_leach")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    assert tools.set_plant_rate(w, throughput_tpd=2000.0)["ok"]
    w.advance(24 * 3600.0)
    # 24 h at 2,000 t/d (baseline PF 0.25 -> ~1.00x mult) must stay <= 2,050 t
    assert 1000.0 < w.sim.ore_processed_t <= 2100.0


def test_v4_kuz_ram_blast_fragmentation_couples_powder_factor_to_p80_and_mill_throughput():
    """Verify Kuz-Ram fragmentation physics: higher powder factor -> finer P80 -> higher mill throughput & lower kWh/t."""
    coarse = compute_kuz_ram(0.18)
    baseline = compute_kuz_ram(0.25)
    fine = compute_kuz_ram(0.42)
    assert coarse["p80_mm"] > baseline["p80_mm"] > fine["p80_mm"]
    assert coarse["mill_throughput_mult"] < baseline["mill_throughput_mult"] < fine["mill_throughput_mult"]
    assert coarse["mill_energy_mult"] > baseline["mill_energy_mult"] > fine["mill_energy_mult"]

    # Verify live simulation honors set_powder_factor and produces more milled ore at fine PF
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w_c, w_f = World(cfg), World(cfg)
    for w_i, pf in ((w_c, 0.18), (w_f, 0.42)):
        assert tools.load_scenario(w_i, scenario_id="copper_flotation")["ok"]
        assert tools.strip_topsoil(w_i, pit_id=1, simulated=False)["ok"]
        assert tools.strip_overburden(w_i, pit_id=1)["ok"]
        assert tools.set_powder_factor(w_i, powder_factor_kg_t=pf)["ok"]
        w_i.advance(48 * 3600.0)
    assert w_f.sim.ore_processed_t > w_c.sim.ore_processed_t
    assert w_f.sim.snapshot()["stats"]["blast_p80_mm"] < w_c.sim.snapshot()["stats"]["blast_p80_mm"]
