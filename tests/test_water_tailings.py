"""Tests for Phase 6 Task 1: TSF beach settling, pond level, reclaim, dewatering, river discharge, and closed balances."""
import pytest

from mine import tools
from mine.commands import run_command
from mine.config import load_config, merged
from mine.world import World


def test_hand_calculated_slurry_settling_and_reclaim():
    # Turn off rain/evap/seepage so we can hand-check slurry + entrained + reclaim exactly
    cfg = merged(
        load_config(),
        {
            "scenario": {"start": "bare"},
            "water": {"rainfall_mm_day": 0.0, "evaporation_mm_day": 0.0, "tsf_seepage_m3_day": 0.0},
        },
    )
    w = World(cfg)
    assert tools.propose_stockpile(w, x=320.0, y=50.0, width=80.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_plant(w, x=220.0, y=50.0, width=60.0, length=40.0, throughput_tpd=4000.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_tsf(w, x=50.0, y=220.0, width=120.0, length=100.0, dam_height_m=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_conveyor(w)["ok"] and tools.confirm_build(w)["ok"]
    assert tools.propose_pipeline(w)["ok"] and tools.confirm_build(w)["ok"]

    sp = w.layout.dumps[1]
    sp.place(12000.0 / w.sim.density * w.sim.swell, tonnes=12000.0, gold_g=24000.0)
    w.sim.dug_t = w.sim.dumped_t = w.sim.ore_dumped_t = 12000.0
    w.sim.gold_dug_g = w.sim.gold_ore_g = 24000.0

    # Day 1: 4,000 t solids processed at 45% solids -> slurry water = 4000 * 0.55 / 0.45 = 4888.8889 m3
    # Settled beach volume = 4000 / 1.40 = 2857.1429 m3; porosity = 1 - 1.40/2.70 = 0.4814815
    # Entrained pore water = 4000 * (1/1.40 - 1/2.70) = 1375.6614 m3
    w.advance(86400.0)
    tsf = w.layout.tsfs[1]
    wb = w.sim.water_balance()

    expected_beach = 4000.0 / 1.40
    expected_entrained = 4000.0 * (1.0 / 1.40 - 1.0 / 2.70)

    assert tsf.solids_t == pytest.approx(4000.0, abs=1e-6)
    assert tsf.beach_volume_m3 == pytest.approx(expected_beach, abs=1e-6)
    assert w.sim.terrain.volume_change(tsf.cells) == pytest.approx(expected_beach, abs=0.05)
    assert wb["entrained_m3"] == pytest.approx(expected_entrained, abs=1e-4)
    # Reclaim pumped supernatant back to the plant, reducing fresh makeup below total slurry water
    total_slurry_w = 4000.0 * 0.55 / 0.45
    assert wb["reclaim_m3"] > 0.0
    assert wb["makeup_m3"] < total_slurry_w
    assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)
    assert wb["solids_balance_error_t"] == pytest.approx(0.0, abs=1e-6)


def test_pit_dewatering_on_vs_off_and_freeboard_river_discharge():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}, "water": {"zero_discharge": False}})
    w = World(cfg)
    assert tools.propose_pit(w, cx=120.0, cy=120.0, width=80.0, length=80.0, depth=20.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=320.0, y=120.0, width=100.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_tsf(w, x=200.0, y=260.0, width=60.0, length=60.0, dam_height_m=4.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, [[165.0, 120.0], [315.0, 120.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, 1, 1)["ok"]

    # Dewatering off: pit accumulates groundwater + rain
    assert "disabled" in run_command(w, "dewater off").lower()
    w.advance(2 * 86400.0)
    wb_off = w.sim.water_balance()
    assert wb_off["pit_water_m3"] > 50.0
    assert wb_off["dewater_to_tsf_m3"] == 0.0
    assert wb_off["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)

    # Dewatering on: pit pumps out into TSF pond
    assert "enabled" in run_command(w, "dewater on").lower()
    w.advance(2 * 86400.0)
    wb_on = w.sim.water_balance()
    assert wb_on["dewater_to_tsf_m3"] > 0.0
    assert wb_on["pit_water_m3"] < wb_off["pit_water_m3"]
    assert wb_on["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)

    # Push pond above freeboard limit -> controlled river discharge keeps freeboard >= min_freeboard_m
    tsf = w.layout.tsfs[1]
    extra = tsf.max_pond_volume_m3 + 5000.0
    tsf.pond_volume_m3 += extra
    w.sim.water.rainfall_m3 += extra
    w.advance(3600.0)
    wb_ovf = w.sim.water_balance()
    assert wb_ovf["river_discharge_m3"] >= 4900.0
    assert tsf.freeboard_m >= tsf.min_freeboard_m - 1e-6
    assert wb_ovf["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)


def test_full_integrated_mine_7_day_water_solids_mass_gold_balances():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.propose_pit(w, cx=180.0, cy=180.0, width=90.0, length=90.0, depth=25.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=360.0, y=250.0, width=100.0, length=100.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_stockpile(w, x=360.0, y=70.0, width=80.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_plant(w, x=250.0, y=310.0, width=60.0, length=40.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    w.add_click(70.0, 310.0)
    assert "proposed tsf" in run_command(w, "tsf here 100 80 15").lower()
    assert "built tsf 1" in run_command(w, "confirm").lower()
    assert tools.propose_conveyor(w)["ok"] and tools.confirm_build(w)["ok"]
    assert tools.propose_pipeline(w)["ok"] and tools.confirm_build(w)["ok"]

    assert tools.propose_haul_road(w, [[230.0, 180.0], [300.0, 180.0], [355.0, 300.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, [[300.0, 180.0], [355.0, 110.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, 1, 1, stockpile_id=2)["ok"]

    for _ in range(7):
        w.advance(86400.0)
        mb = w.sim.mass_balance()
        wb = w.sim.water_balance()
        assert mb["error_t"] == pytest.approx(0.0, abs=1e-6)
        assert mb["ore_mass_error_t"] == pytest.approx(0.0, abs=1e-6)
        assert mb["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-6)
        assert mb["gold_balance_error_g"] == pytest.approx(0.0, abs=1e-6)
        assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)
        assert wb["solids_balance_error_t"] == pytest.approx(0.0, abs=1e-6)

    wb_final = w.sim.water_balance()
    assert wb_final["tsf_solids_t"] > 10000.0
    assert wb_final["reclaim_m3"] > 0.0
    assert wb_final["tsf_pond_m3"] > 0.0
    assert "water balance:" in run_command(w, "water").lower()
