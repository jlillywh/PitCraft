"""Tests for Phase 5 Task 1: processing plant reclaim, gold recovery, mass/metal balance, and economics."""
import pytest

from mine import tools
from mine.commands import run_command
from mine.config import load_config, merged
from mine.geology import TROY_OZ_G
from mine.world import World


def _setup_mine_with_stockpile_and_plant(world: World):
    # Pit 1 over main ore zone (seed=42: Zone 1 near (203, 189))
    assert tools.propose_pit(world, cx=180.0, cy=180.0, width=90.0, length=90.0, depth=25.0)["ok"]
    assert tools.confirm_build(world)["ok"]
    # Waste dump 1
    assert tools.propose_dump(world, x=360.0, y=250.0, width=100.0, length=100.0)["ok"]
    assert tools.confirm_build(world)["ok"]
    # Ore stockpile 2
    assert tools.propose_stockpile(world, x=360.0, y=70.0, width=80.0, length=80.0)["ok"]
    assert tools.confirm_build(world)["ok"]
    # Processing plant 1 + TSF 1 + Ore Conveyor + Slurry Pipeline
    assert tools.propose_plant(world, x=250.0, y=310.0, width=60.0, length=40.0)["ok"]
    assert tools.confirm_build(world)["ok"]
    assert tools.propose_tsf(world, x=20.0, y=270.0, width=100.0, length=80.0)["ok"]
    assert tools.confirm_build(world)["ok"]
    assert tools.propose_conveyor(world)["ok"] and tools.confirm_build(world)["ok"]
    assert tools.propose_pipeline(world)["ok"] and tools.confirm_build(world)["ok"]
    # Roads
    assert tools.propose_haul_road(world, [[230.0, 180.0], [300.0, 180.0], [355.0, 300.0]])["ok"]
    assert tools.confirm_build(world)["ok"]
    assert tools.propose_haul_road(world, [[300.0, 180.0], [355.0, 110.0]])["ok"]
    assert tools.confirm_build(world)["ok"]
    assert tools.assign_excavator(world, 1, 1, stockpile_id=2)["ok"]


def test_plant_hand_calculated_reclaim_recovery_and_terrain_volume():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    # Build an ore stockpile, 4,000 t/day CIL plant, TSF, conveyor, and slurry pipeline
    assert tools.propose_stockpile(w, x=300.0, y=100.0, width=80.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_plant(w, x=200.0, y=100.0, width=60.0, length=40.0, throughput_tpd=4000.0, recovery=0.92)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_tsf(w, x=40.0, y=100.0, width=100.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_conveyor(w)["ok"] and tools.confirm_build(w)["ok"]
    assert tools.propose_pipeline(w)["ok"] and tools.confirm_build(w)["ok"]

    sp = w.layout.dumps[1]
    # Seed stockpile with 10,000 t of 2.0 g/t ore (= 20,000 g Au)
    loose_m3 = 10000.0 / w.sim.density * w.sim.swell
    sp.place(loose_m3, tonnes=10000.0, gold_g=20000.0)
    w.sim.dug_t = 10000.0
    w.sim.dumped_t = 10000.0
    w.sim.ore_dumped_t = 10000.0
    w.sim.gold_dug_g = 20000.0
    w.sim.gold_ore_g = 20000.0

    # Run exactly 24 hours: 4,000 t processed at 2.0 g/t = 8,000 g feed -> 7,360 g recovered, 640 g tailings
    w.advance(86400.0)
    assert w.sim.ore_processed_t == pytest.approx(4000.0, abs=1e-6)
    assert sp.placed_tonnes == pytest.approx(6000.0, abs=1e-6)
    assert w.sim.gold_recovered_g == pytest.approx(7360.0, abs=1e-6)
    assert w.sim.gold_tailings_g == pytest.approx(640.0, abs=1e-6)
    assert w.sim.tailings_solids_t == pytest.approx(4000.0, abs=1e-6)

    # Stockpile terrain volume matches remaining 6,000 t loose volume
    expected_vol = 6000.0 / w.sim.density * w.sim.swell
    assert sp.placed_loose_m3 == pytest.approx(expected_vol, abs=0.05)
    assert w.sim.terrain.volume_change(sp.cells) == pytest.approx(expected_vol, abs=0.05)

    mb = w.sim.mass_balance()
    assert mb["ore_mass_error_t"] == pytest.approx(0.0, abs=1e-6)
    assert mb["gold_balance_error_g"] == pytest.approx(0.0, abs=1e-6)

    # Run 3 more days -> stockpile empties cleanly and plant enters "starved"
    w.advance(3 * 86400.0)
    assert sp.placed_tonnes == pytest.approx(0.0, abs=1e-6)
    assert w.sim.terrain.volume_change(sp.cells) == pytest.approx(0.0, abs=0.05)
    assert w.sim.ore_processed_t == pytest.approx(10000.0, abs=1e-6)
    assert w.layout.plants[1].state == "starved"


def test_full_mine_plant_and_economics_balances():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    _setup_mine_with_stockpile_and_plant(w)

    # Drill 1 hole so drilling cost is exercised too
    tools.drill(w, x=180.0, y=180.0, depth_m=50.0)

    # Check mass, ore, pit volume, and gold balances at intermediate times and at completion
    for hours in (12, 36, 72):
        w.advance(hours * 3600)
        mb = w.sim.mass_balance()
        assert mb["error_t"] == pytest.approx(0.0, abs=1e-6)
        assert mb["ore_mass_error_t"] == pytest.approx(0.0, abs=1e-6)
        assert mb["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-6)
        assert mb["gold_balance_error_g"] == pytest.approx(0.0, abs=1e-6)

    assert w.sim.ore_processed_t > 0.0
    assert w.sim.gold_recovered_g > 0.0

    # Hand-check economics components
    econ = w.sim.economics()
    ec = cfg["economics"]
    expected_rev = (w.sim.gold_recovered_g / TROY_OZ_G) * ec["gold_price_usd_oz"]
    assert econ["revenue_usd"] == pytest.approx(expected_rev, abs=0.05)
    assert econ["drilling_cost_usd"] == pytest.approx(50.0 * ec["drilling_cost_usd_m"], abs=0.01)
    assert econ["mining_cost_usd"] == pytest.approx(w.sim.dug_t * ec["mining_cost_usd_t"], abs=0.05)
    assert econ["blasting_cost_usd"] == pytest.approx(w.sim.explosives_kg * ec["explosives_cost_usd_kg"], abs=0.05)
    assert econ["processing_cost_usd"] == pytest.approx(w.sim.ore_processed_t * ec["processing_cost_usd_t"], abs=0.05)
    expected_total = (
        econ["mining_cost_usd"]
        + econ["haul_cost_usd"]
        + econ["blasting_cost_usd"]
        + econ["processing_cost_usd"]
        + econ["drilling_cost_usd"]
        + econ["ga_cost_usd"]
    )
    assert econ["total_cost_usd"] == pytest.approx(expected_total, abs=0.05)
    assert econ["net_cashflow_usd"] == pytest.approx(econ["revenue_usd"] - econ["total_cost_usd"], abs=0.05)
    assert econ["cost_per_oz_usd"] == pytest.approx(econ["total_cost_usd"] / econ["gold_recovered_oz"], abs=0.5)


def test_plant_typed_commands_and_overlap_check():
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    w.add_click(250.0, 250.0)
    r = run_command(w, "plant here")
    assert "proposed processing plant 60 x 40 m" in r.lower()
    assert "built processing plant 1" in run_command(w, "confirm").lower()

    # Overlap with plant rejected
    assert tools.propose_pit(w, cx=250.0, cy=250.0, width=50.0, length=50.0, depth=15.0)["ok"] is False

    assert "6,000 t/day" in run_command(w, "plant rate 6000")
    assert w.layout.plants[1].throughput_tpd == pytest.approx(6000.0)
    assert "economics:" in run_command(w, "economics").lower()
