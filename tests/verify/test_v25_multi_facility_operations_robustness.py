"""Stage V25 — Multi-Pit, Multi-Plant & Multi-TSF Concurrent Operations Robustness.

Verifies:
1. Governing minimum pit-wall FoS across multiple pits: an unsafe Pit 2 (`FoS < 1.30`)
   governs `sim.stats()["wall_fos"]` even when Pit 1 is safe (`FoS > 1.80`), preventing
   an unsafe second pit from passing mission safety stars.
2. Concurrent 2-Plant (Heap Leach `6 kWh/t` + CIL Mill `26 kWh/t`), 2-Stockpile, 2-TSF
   operations: exact route-weighted Scope 2 electricity (`plant_kwh`), isolated slurry
   routing (only CIL sends solids to its linked TSF), and `< 1e-4` mass/metal/water closure.
3. Independent 2-TSF freeboard interlock isolation: filling TSF 1 to `< 0.5 m` halts
   Plant 1 (`tsf_full_halt`) while Plant 2 connected to healthy TSF 2 keeps `running`.
"""
from __future__ import annotations

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.energy_blast import ROUTE_BASE_KWH_T, compute_kuz_ram
from mine.missions import evaluate_mission
from mine.world import World


def test_v25_multi_pit_governing_minimum_wall_fos():
    """sim.stats()['wall_fos'] must report the governing minimum FoS across ALL pits."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.set_geology_seed(w, seed_code="AU-EASY-101")["ok"]

    # Pit 1: safe shallow pit (60 deg batter, 5 m berm, 15 m deep)
    assert tools.propose_pit(w, x=60.0, y=60.0, width=70.0, length=60.0, depth=15.0, batter_angle_deg=60.0, berm_width_m=5.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    fos_pit1_only = float(w.sim.stats()["wall_fos"])
    assert fos_pit1_only >= 1.50

    # Pit 2: unsafe steep deep pit (84 deg batter, 0.5 m berm, 40 m deep) + dewatering OFF
    assert tools.propose_pit(w, x=220.0, y=60.0, width=80.0, length=70.0, depth=40.0, batter_angle_deg=84.0, berm_width_m=0.5)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.set_dewatering(w, on=False)["ok"]

    st = w.sim.stats()
    assert float(st["wall_fos"]) < 1.30, f"Expected governing min FoS < 1.30 from Pit 2, got {st['wall_fos']}"
    # Mission Star 3 must fail when Pit 2 is unsafe!
    st_m1 = dict(st, gold_recovered_oz=300.0, cash_balance_usd=8_000_000.0, capex_usd=9_000_000.0, sim_time_s=5 * 86400.0)
    assert evaluate_mission("m1_first_gold", st_m1, persist=False)["criteria"][2]["passed"] is False

    # Flatten Pit 2 and turn dewatering ON -> governing FoS recovers >= 1.30
    w.layout.pits[2].batter_angle_deg = 58.0
    w.layout.pits[2].berm_width_m = 6.0
    assert tools.set_dewatering(w, on=True)["ok"]
    assert float(w.sim.stats()["wall_fos"]) >= 1.30


def test_v25_multi_plant_multi_tsf_route_weighted_electricity_and_conservation():
    """2 Plants (Heap Leach 6 kWh/t + CIL 26 kWh/t) + 2 TSFs must weight kWh/t by route & conserve balances."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.set_geology_seed(w, seed_code="AU-EASY-101")["ok"]

    # 2 Ore Stockpiles, 2 Plants (Heap Leach + CIL), 2 TSFs
    assert tools.propose_stockpile(w, x=40.0, y=40.0, width=60.0, length=50.0, lift_height=10.0)["ok"]
    assert tools.confirm_build(w)["ok"]  # dump id 1
    assert tools.propose_stockpile(w, x=40.0, y=130.0, width=60.0, length=50.0, lift_height=10.0)["ok"]
    assert tools.confirm_build(w)["ok"]  # dump id 2

    assert tools.propose_plant(w, x=150.0, y=40.0, width=60.0, length=40.0, route="heap_leach", throughput_tpd=4000.0)["ok"]
    assert tools.confirm_build(w)["ok"]  # plant id 1 (zero slurry)
    assert tools.propose_plant(w, x=150.0, y=130.0, width=60.0, length=40.0, route="cil", throughput_tpd=6000.0)["ok"]
    assert tools.confirm_build(w)["ok"]  # plant id 2 (slurry)

    assert tools.propose_tsf(w, x=270.0, y=120.0, width=90.0, length=80.0, dam_height_m=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]  # tsf id 1 (linked to CIL plant 2)
    assert tools.propose_tsf(w, x=270.0, y=230.0, width=90.0, length=80.0, dam_height_m=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]  # tsf id 2 (unlinked standby)

    # Dedicated conveyors & pipeline
    assert tools.propose_conveyor(w, stockpile_id=1, plant_id=1)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_conveyor(w, stockpile_id=2, plant_id=2)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_pipeline(w, plant_id=2, tsf_id=1)["ok"]
    assert tools.confirm_build(w)["ok"]

    # Seed both ore stockpiles with known oxide ore (10,000 t @ 2.0 g/t Au each)
    sim = w.sim
    for sp_id in (1, 2):
        sp = w.layout.dumps[sp_id]
        t_ore = 10_000.0
        loose_m3 = (t_ore / sim.density) * sim.swell
        sp.place(loose_m3, tonnes=t_ore, gold_g=t_ore * 2.0, domains={"oxide": t_ore})
        sim.dug_t += t_ore
        sim.dumped_t += t_ore
        sim.ore_dug_t += t_ore
        sim.ore_dumped_t += t_ore
        sim.gold_dug_g += t_ore * 2.0

    w.advance(24 * 3600.0)

    pl1 = w.layout.plants[1]
    pl2 = w.layout.plants[2]
    tsf1 = w.layout.tsfs[1]
    tsf2 = w.layout.tsfs[2]

    assert pl1.ore_processed_t > 3500.0
    assert pl2.ore_processed_t > 5500.0
    # Only CIL plant 2 sends slurry tailings to TSF 1; standby TSF 2 receives 0 solids
    assert tsf1.solids_t == pytest.approx(pl2.tailings_solids_t, abs=1e-3)
    assert tsf2.solids_t == 0.0

    # Route-weighted Scope 2 electricity MUST match (pl1*6 + pl2*26) * mill_energy_mult!
    kr = compute_kuz_ram(sim.powder_factor, density_t_m3=sim.density)
    exp_kwh = (
        pl1.ore_processed_t * ROUTE_BASE_KWH_T["heap_leach"]
        + pl2.ore_processed_t * ROUTE_BASE_KWH_T["cil"]
    ) * kr["mill_energy_mult"]
    st = sim.stats()
    assert abs(float(st["plant_kwh"]) - exp_kwh) < 1.5, f"plant_kwh {st['plant_kwh']} != weighted {exp_kwh:.1f}"

    # Exact mass, gold metal, solids, water, and cashflow closure
    assert abs(sim.mass_balance()["error_t"]) < 1e-4
    assert abs(sim.water_balance()["water_balance_error_m3"]) < 1e-3
    assert abs(sim.water_balance()["solids_balance_error_t"]) < 1e-4
    ec = sim.economics()
    exp_cash = ec["investor_budget_usd"] + ec["revenue_usd"] - ec["total_cost_usd"] - ec["capex_usd"]
    assert abs(ec["cash_balance_usd"] - exp_cash) < 0.15


def test_v25_two_tsfs_independent_freeboard_interlock_isolation():
    """TSF 1 hitting < 0.5 m freeboard must halt Plant 1 only, leaving Plant 2 -> TSF 2 running."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)

    assert tools.propose_stockpile(w, x=40.0, y=40.0, width=60.0, length=50.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_stockpile(w, x=40.0, y=130.0, width=60.0, length=50.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_plant(w, x=150.0, y=40.0, width=60.0, length=40.0, route="cil", throughput_tpd=4000.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_plant(w, x=150.0, y=130.0, width=60.0, length=40.0, route="cil", throughput_tpd=4000.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_tsf(w, x=270.0, y=30.0, width=80.0, length=70.0, dam_height_m=10.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_tsf(w, x=270.0, y=140.0, width=80.0, length=70.0, dam_height_m=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]

    assert tools.propose_conveyor(w, stockpile_id=1, plant_id=1)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_conveyor(w, stockpile_id=2, plant_id=2)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_pipeline(w, plant_id=1, tsf_id=1)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_pipeline(w, plant_id=2, tsf_id=2)["ok"]
    assert tools.confirm_build(w)["ok"]

    sim = w.sim
    for sp_id in (1, 2):
        sp = w.layout.dumps[sp_id]
        t_ore = 8_000.0
        sp.place((t_ore / sim.density) * sim.swell, tonnes=t_ore, gold_g=t_ore * 2.0, domains={"oxide": t_ore})
        sim.dug_t += t_ore
        sim.dumped_t += t_ore
        sim.ore_dug_t += t_ore
        sim.ore_dumped_t += t_ore
        sim.gold_dug_g += t_ore * 2.0

    # Fill TSF 1 basin with settled tailings solids up to 0.25 m freeboard (< 0.5 m halt limit);
    # TSF 2 stays empty (~15 m freeboard).
    tsf1 = w.layout.tsfs[1]
    beach_m3 = tsf1.area_m2 * (tsf1.dam_height_m - 0.25)
    solids_t = beach_m3 * sim.tsf_dry_density
    tsf1.beach_volume_m3 = beach_m3
    tsf1.solids_t = solids_t
    sim.tailings_solids_t += solids_t

    w.advance(6 * 3600.0)
    assert w.layout.plants[1].state == "tsf_full_halt"
    assert w.layout.plants[1].ore_processed_t == 0.0
    assert w.layout.plants[2].state == "running"
    assert w.layout.plants[2].ore_processed_t > 800.0
    assert abs(sim.water_balance()["water_balance_error_m3"]) < 1e-3
