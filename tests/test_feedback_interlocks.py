"""Tests for Phase 10.2 & 10.3 operational safety interlocks: pit flooding, wall FoS hold & TSF freeboard."""
import pytest

from mine import tools
from mine.config import load_config, merged
from mine.world import World


def _build_coupled_mine(w: World, batter: float = 70.0, berm: float = 4.0, depth: float = 25.0):
    z1 = w.sim.block_model.zones[0]
    cx = min(max(round(z1.cx), 90.0), 210.0)
    cy = min(max(round(z1.cy), 90.0), 290.0)
    assert tools.propose_pit(
        w, cx=cx, cy=cy, width=80.0, length=80.0, depth=depth,
        batter_angle_deg=batter, berm_width_m=berm,
    )["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=350.0, y=240.0, width=100.0, length=100.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_stockpile(w, x=350.0, y=60.0, width=80.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_plant(w, x=240.0, y=310.0, width=60.0, length=40.0, throughput_tpd=4000.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_tsf(w, x=20.0, y=270.0, width=90.0, length=80.0, dam_height_m=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_conveyor(w)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_pipeline(w)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_auto_roads(w)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=1, stockpile_id=2)["ok"]


def test_pit_sump_flooding_halts_and_resumes_after_dewatering():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    _build_coupled_mine(w)

    # Flood pit sump above 1.0 m threshold (80x80 = 6400 m2 -> 1.5 m = 9600 m3) and disable dewatering
    w.sim.set_dewatering(False)
    w.sim.water.pit_water_m3 = 9600.0
    w.sim.water.rainfall_m3 += 9600.0  # keep water balance closed

    assert w.sim._pit_safety_hold_reason(w.sim.pit) == "bench_flooded"
    alerts = w.sim.feedback_alerts()
    assert any(a["id"] == "pit_bench_flooded" and a["severity"] == "halt" for a in alerts)

    dug_before = w.sim.dug_t
    w.advance(2 * 3600)
    # Excavation must stay halted while sump is flooded
    assert w.sim.dug_t == pytest.approx(dug_before, abs=1e-3)

    # Drain sump below 0.5 m resume threshold and re-enable dewatering -> excavation resumes
    w.sim.water.pit_water_m3 = 1200.0  # 0.19 m depth
    w.sim.set_dewatering(True)
    assert w.sim._pit_safety_hold_reason(w.sim.pit) is None
    w.advance(2 * 3600)
    assert w.sim.dug_t > dug_before + 1000.0
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)


def test_wall_stability_critical_fos_halts_excavation():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    # Steep 82 deg batter, 1 m berm, 45 m deep pit with dewatering OFF -> critical FoS < 1.10
    _build_coupled_mine(w, batter=82.0, berm=1.0, depth=45.0)
    w.sim.set_dewatering(False)
    w.sim.water.pit_water_m3 = 3500.0  # 0.55 m depth (not flooded, but saturates pit walls!)

    reason = w.sim._pit_safety_hold_reason(w.sim.pit)
    assert reason == "wall_stability_hold"
    alerts = w.sim.feedback_alerts()
    assert any(a["id"] == "pit_wall_fos_hold" and a["severity"] == "halt" for a in alerts)

    dug_before = w.sim.dug_t
    w.advance(2 * 3600)
    assert w.sim.dug_t == pytest.approx(dug_before, abs=1e-3)


def test_tsf_freeboard_throttles_and_halts_slurry_plant():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    _build_coupled_mine(w)

    # Seed ore stockpile so plant has abundant ore to process
    sp = w.layout.dumps[2]
    sp.place(15000.0, tonnes=30000.0, gold_g=60000.0)
    tsf = w.layout.tsfs[1]
    plant = w.layout.plants[1]

    # 1. Normal freeboard (> 2.0 m): full throughput (~166.7 t/h for 4000 t/d)
    w.advance(3600)
    full_rate_t = w.sim.ore_processed_t
    assert full_rate_t == pytest.approx(4000.0 / 24.0, rel=0.05)

    # 2. Fill TSF beach solids so freeboard drops to ~1.2 m (< 2.0 m, > 0.5 m) -> 50% throttle!
    add_solids_m3 = max(0.0, (tsf.freeboard_m - 1.2) * tsf.area_m2)
    add_solids_t = add_solids_m3 * w.sim.tsf_dry_density
    tsf.deposit_solids(add_solids_t, w.sim.tsf_dry_density)
    assert 0.5 < tsf.freeboard_m < 2.0
    assert any(a["severity"] == "throttle" and "TSF 1" in a["source"] for a in w.sim.feedback_alerts())

    before_thr = w.sim.ore_processed_t
    w.advance(3600)
    throttled_t = w.sim.ore_processed_t - before_thr
    assert throttled_t == pytest.approx(full_rate_t * 0.5, rel=0.10)
    assert plant.state == "tsf_freeboard_throttle"

    # 3. Raise TSF beach so freeboard drops below 0.5 m (~0.2 m) -> full slurry halt!
    add_solids_m3_2 = max(0.0, (tsf.freeboard_m - 0.2) * tsf.area_m2)
    add_solids_t_2 = add_solids_m3_2 * w.sim.tsf_dry_density
    tsf.deposit_solids(add_solids_t_2, w.sim.tsf_dry_density)
    assert tsf.freeboard_m < 0.5
    assert any(a["severity"] == "halt" and "TSF 1" in a["source"] for a in w.sim.feedback_alerts())

    before_halt = w.sim.ore_processed_t
    w.advance(3600)
    assert w.sim.ore_processed_t == pytest.approx(before_halt, abs=1e-3)
    assert plant.state == "tsf_full_halt"
    assert w.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)
