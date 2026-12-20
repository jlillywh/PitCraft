"""Tests for Phase 11 interactive select-to-edit modifications, simulated water setpoints & embedded AI tutor."""
import pytest

from mine import save, tools
from mine.config import load_config, merged
from mine.world import World


def test_modify_pit_deepening_preserves_mined_benches_and_balances():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.propose_pit(w, x=155.0, y=150.0, width=90.0, length=80.0, depth=15.0, batter_angle_deg=70.0, berm_width_m=4.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=330.0, y=240.0, width=100.0, length=90.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, points=[[250.0, 190.0], [325.0, 280.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=1)["ok"]
    assert tools.set_fleet(w, 4)["ok"]

    w.advance(12 * 3600)
    dug_before = w.sim.dug_t
    removed_before = w.layout.pits[1].removed_bank_m3
    assert dug_before > 1000.0

    # Deepen pit from 15 m -> 25 m and flatten remaining walls to 62 deg / 5 m berm
    res = tools.modify_pit(w, pit_id=1, depth_m=25.0, batter_angle_deg=62.0, berm_width_m=5.0)
    assert res["ok"], res
    assert res["depth_m"] == pytest.approx(25.0)
    assert res["n_benches"] == 5
    assert res["delta_volume_m3"] > 0.0
    # Simulated excavation: zero instant cut on already-dug rock!
    assert w.layout.pits[1].removed_bank_m3 == pytest.approx(removed_before, abs=1e-6)
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert w.sim.mass_balance()["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-4)

    # Continue mining in simulated time -> balances remain exact
    w.advance(12 * 3600)
    assert w.sim.dug_t > dug_before
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert w.sim.mass_balance()["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-4)


def test_expand_dump_capacity_relieves_backpressure_and_roundtrips(tmp_path):
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.propose_pit(w, x=155.0, y=150.0, width=80.0, length=80.0, depth=20.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_stockpile(w, x=320.0, y=120.0, width=120.0, length=120.0, lift_height=8.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    sp = w.layout.dumps[1]

    # Fill to 100% -> halted
    fill_m3 = sp.design_capacity_m3 + 5.0
    fill_t = fill_m3 / w.sim.swell * w.sim.density
    sp.place(fill_m3, tonnes=fill_t, gold_g=fill_t * 2.0)
    assert w.sim._pad_is_halted(1, sp) is True

    # Expand +1 lift -> increases capacity, drops fill below 96%, adds CAPEX
    capex_before = w.sim.earthworks_capex_usd
    r = tools.expand_dump_capacity(w, dump_id=1, extra_lifts=1)
    assert r["ok"], r
    assert r["max_lifts"] == 4
    assert r["added_capacity_m3"] > 0.0
    assert r["fill_pct"] < 96.0
    assert w.sim._pad_is_halted(1, sp) is False
    assert w.sim.earthworks_capex_usd > capex_before

    # Save/load roundtrip preserves max_lifts
    save.save_project(w, "p11_dump", tmp_path)
    w2 = World(cfg)
    save.load_project(w2, "p11_dump", tmp_path)
    assert w2.layout.dumps[1].max_lifts == 4


def test_water_setpoints_tsf_raise_and_toggle_pump(tmp_path):
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.propose_water_pond(w, x=120.0, y=40.0, width=50.0, length=40.0, kind="contact_pond", depth_m=4.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_water_pond(w, x=220.0, y=40.0, width=50.0, length=40.0, kind="evap_pond", depth_m=4.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_water_pipe(w, points=[[170.0, 60.0], [220.0, 60.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_pump(w, x=170.0, y=60.0, capacity_m3_day=4000.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_tsf(w, x=40.0, y=260.0, width=100.0, length=80.0, dam_height_m=12.0)["ok"]
    assert tools.confirm_build(w)["ok"]

    p1 = w.layout.water_ponds[1]
    p2 = w.layout.water_ponds[2]
    # Seed pond 1 with 5,000 m3 (2.5 m depth on 2,000 m2) and register inflow so water balance closes
    p1.volume_m3 = 5000.0
    w.sim.water.runoff_in_m3 += 5000.0
    assert p1.water_depth_m == pytest.approx(2.5, abs=0.05)

    # Set target depth 1.0 m on Pond 1 -> connected pump draws it down into Pond 2 in simulated time!
    r_sp = tools.set_water_setpoint(w, target_type="pond", target_id=1, target_depth_m=1.0)
    assert r_sp["ok"], r_sp
    w.advance(24 * 3600)
    assert p1.water_depth_m < 1.3
    assert p2.volume_m3 > 2000.0
    assert w.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)

    # Toggle Pump 1 OFF and update capacity
    r_pm = tools.toggle_pump(w, pump_id=1, active=False, capacity_m3_day=6000.0)
    assert r_pm["ok"] and r_pm["active"] is False and r_pm["capacity_m3_day"] == pytest.approx(6000.0)

    # Raise TSF dam +3 m -> freeboard increases +3 m, CAPEX added, roundtrips via save/load
    fb_before = w.layout.tsfs[1].freeboard_m
    r_raise = tools.raise_tsf_dam(w, tsf_id=1, raise_m=3.0)
    assert r_raise["ok"], r_raise
    assert r_raise["dam_height_m"] == pytest.approx(15.0)
    assert w.layout.tsfs[1].freeboard_m == pytest.approx(fb_before + 3.0, abs=0.05)
    assert tools.set_water_setpoint(w, target_type="tsf", target_id=1, target_freeboard_m=4.0)["ok"]

    save.save_project(w, "p11_water", tmp_path)
    w2 = World(cfg)
    save.load_project(w2, "p11_water", tmp_path)
    assert w2.layout.water_ponds[1].target_depth_m == pytest.approx(1.0)
    assert w2.layout.tsfs[1].dam_height_m == pytest.approx(15.0)
    assert w2.layout.tsfs[1].raises_count == 1
    assert w2.layout.tsfs[1].target_freeboard_m == pytest.approx(4.0)


def test_engineering_tutor_covers_all_topics_and_focuses_camera():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.propose_pit(w, x=155.0, y=150.0, width=90.0, length=80.0, depth=25.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_tsf(w, x=45.0, y=265.0, width=100.0, length=80.0, dam_height_m=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]

    for topic in ("bottlenecks", "expansion", "water", "geotech"):
        r = tools.engineering_tutor(w, topic=topic)
        assert r["ok"] is True
        assert isinstance(r["message"], str) and len(r["message"]) > 20
    # Verify camera UI action was queued for facility focus
    snap = w.state()
    assert len(snap.get("ui_actions") or []) >= 1


def test_staged_tsf_embankment_raise_progresses_over_simulated_time():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.propose_tsf(w, x=45.0, y=265.0, width=100.0, length=80.0, dam_height_m=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    tsf = w.layout.tsfs[1]

    # Schedule staged +3 m raise (1.5 m/day -> 2.0 sim days, zero instant pop-in!)
    r = tools.raise_tsf_dam(w, tsf_id=1, raise_m=3.0, staged=True)
    assert r["ok"] and r["staged"] is True
    assert tsf.dam_height_m == pytest.approx(15.0, abs=1e-6)
    assert tsf.raise_target_height_m == pytest.approx(18.0, abs=1e-6)
    assert w.sim.expansion_actions_count >= 1

    # After 1 sim day -> halfway built (~16.5 m)
    w.advance(24 * 3600)
    assert 16.0 < tsf.dam_height_m < 17.0
    assert tsf.raise_target_height_m == pytest.approx(18.0, abs=1e-6)

    # After 2 more sim days -> completed at 18.0 m
    w.advance(2 * 24 * 3600)
    assert tsf.dam_height_m == pytest.approx(18.0, abs=1e-4)
    assert tsf.raise_target_height_m is None
    assert w.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)


@pytest.mark.parametrize(
    "scenario_id,expected_deposit,expected_route",
    [
        ("gold_heap_leach", "gold", "heap_leach"),
        ("copper_flotation", "copper", "flotation"),
        ("iron_beneficiation", "iron", "beneficiation"),
    ],
)
def test_three_commodity_starter_scenarios_run_with_exact_balances(scenario_id, expected_deposit, expected_route):
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    r = tools.load_scenario(w, scenario_id=scenario_id)
    assert r["ok"], r
    assert w.sim.active_scenario == scenario_id
    assert w.sim.block_model.deposit == expected_deposit
    assert w.layout.plants[1].route == expected_route
    assert len(w.layout.drillholes) >= 4
    assert len(w.layout.water_ponds) >= 1

    # Complete Day 1 pre-strip and run 24 h of mining + milling -> exact 0.0 balances!
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(24 * 3600)
    assert w.sim.dug_t > 5000.0
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert w.sim.mass_balance()["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-4)
    assert w.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)
