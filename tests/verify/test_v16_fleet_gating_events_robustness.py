"""Stage V16 — Multi-Excavator Fleet Stress, Conveyor/Pipeline Gating & Living-Mine Feedback Robustness.

Verifies:
1. Physical plant connection gating: `needs_conveyor` -> `needs_pipeline` -> `running`
   with zero premature processing and exact mass/metal/solids/water closure.
2. Multi-excavator (4 EX) + 12-truck high-concurrency fleet stress, capital-improvement CAPEX
   reconciliation (excavators, trucks, bucket upgrades), dump-bay queueing, and Phase 10.5
   `fleet_overtrucked` Cause -> Effect -> Fix feedback telemetry.
3. Stockpile throttle/halt hysteresis (80% throttle, 100% halt, <96% resume) and Phase 10.4
   ROM `< 4 h` low-feed 75% turndown & starvation alerts.
4. All 5 Phase 18A Living Mine news-ticker event kinds (`metal_rally`, `metal_dip`,
   `fuel_spike`, `cloudburst`, `truck_breakdown`): exact economic deltas, cutoff/dispatch/
   dewatering actions, storm water conservation, exact expiration, and cash reconciliation.
"""
from __future__ import annotations

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.world import World


def _build(w: World, fn, **kwargs) -> dict:
    r1 = fn(w, **kwargs)
    assert r1["ok"], f"Propose failed: {r1}"
    r2 = tools.confirm_build(w)
    assert r2["ok"], f"Confirm failed: {r2}"
    return r2


def test_v16_conveyor_and_pipeline_physical_gating_and_unlock():
    """Slurry CIL plant must stay gated at needs_conveyor -> needs_pipeline until both links are built."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.set_geology_seed(w, seed_code="AU-EASY-101")["ok"]
    z0 = w.sim.block_model.zones[0]

    px = max(30.0, min(360.0, round(z0.cx - 45.0, 1)))
    py = max(30.0, min(280.0, round(z0.cy - 40.0, 1)))
    _build(w, tools.propose_pit, x=px, y=py, width=90.0, length=80.0, depth=20.0)
    _build(w, tools.propose_topsoil_stockpile, x=20.0, y=20.0, width=55.0, length=50.0, lift_height=5.0)
    _build(w, tools.propose_dump, x=350.0, y=30.0, width=95.0, length=80.0, lift_height=10.0)
    _build(w, tools.propose_stockpile, x=350.0, y=140.0, width=80.0, length=70.0, lift_height=8.0)
    _build(w, tools.propose_plant, x=350.0, y=250.0, width=65.0, length=45.0, route="cil", throughput_tpd=4000.0)
    _build(w, tools.propose_tsf, x=200.0, y=280.0, width=105.0, length=85.0, dam_height_m=15.0)
    _build(w, tools.propose_auto_roads)

    assert tools.assign_excavator(w, pit_id=1, dump_id=2, stockpile_id=3)["ok"]
    assert tools.set_cutoff(w, grade_gt=0.3)["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.sim.auto_blast = True

    # Stage 1: No conveyor -> plant gated in needs_conveyor with zero milling
    w.advance(8 * 3600.0)
    pl = w.layout.plants[1]
    assert w.layout.dumps[3].placed_tonnes > 500.0, "Expected ore delivered to stockpile"
    assert pl.state == "needs_conveyor"
    assert pl.ore_processed_t == 0.0
    assert pl.gold_recovered_g == 0.0

    # Stage 2: Build conveyor (stockpile 3 -> plant 1), still no slurry pipeline -> needs_pipeline
    _build(w, tools.propose_conveyor, points=[[390.0, 210.0], [385.0, 250.0]])
    w.advance(4 * 3600.0)
    assert pl.state == "needs_pipeline"
    assert pl.ore_processed_t == 0.0
    assert w.sim.tailings_solids_t == 0.0

    # Stage 3: Build slurry pipeline (plant 1 -> TSF 1) -> plant unlocks and mills cleanly
    _build(w, tools.propose_pipeline, points=[[350.0, 275.0], [305.0, 315.0]])
    w.advance(8 * 3600.0)
    assert pl.state == "running"
    assert pl.ore_processed_t > 500.0
    assert pl.gold_recovered_g > 0.0
    assert w.sim.tailings_solids_t > 500.0

    mb = w.sim.mass_balance()
    wb = w.sim.water_balance()
    assert mb["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert mb["gold_balance_error_g"] == pytest.approx(0.0, abs=1e-4)
    assert wb["solids_balance_error_t"] == pytest.approx(0.0, abs=1e-4)
    assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)


def test_v16_multi_excavator_12_truck_fleet_stress_capex_and_queue_advisor():
    """4 EX + 12 trucks must conserve mass/water/CAPEX, and over-trucking 1 EX triggers Fleet Advisor."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="iron_beneficiation")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.sim.auto_blast = True

    ec = cfg["economics"]
    cap0 = w.sim.equipment_capex_usd
    ex0 = w.sim.excavator_count
    # Purchase 2 additional excavators + 1 bucket upgrade + expand fleet to 12 trucks
    assert tools.buy_equipment(w, kind="excavator", count=2)["ok"]
    assert tools.buy_upgrade(w, kind="bucket")["ok"]
    assert w.sim.excavator_count == ex0 + 2
    expected_delta = 2 * float(ec["excavator_capex_usd"]) + float(ec["bucket_upgrade_capex_usd"])
    assert w.sim.equipment_capex_usd == pytest.approx(cap0 + expected_delta, abs=1.0)

    assert tools.set_fleet(w, 12)["ok"]
    assert tools.set_dispatch_mode(w, mode="queue_aware")["ok"]
    for _ in range(4):
        w.advance(3 * 3600.0)
        mb = w.sim.mass_balance()
        wb = w.sim.water_balance()
        assert mb["error_t"] == pytest.approx(0.0, abs=1e-5)
        assert mb["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-2)
        assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)
    assert w.sim.loads_dumped >= 40
    assert all(tr.queue_time_s >= 0.0 for tr in w.sim.trucks)

    # Separate clean 1-excavator + 10-truck over-trucked mine -> triggers Phase 10.5 fleet_overtrucked alert
    w_ov = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert tools.load_scenario(w_ov, scenario_id="gold_heap_leach")["ok"]
    assert tools.strip_topsoil(w_ov, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w_ov, pit_id=1)["ok"]
    w_ov.sim.auto_blast = True
    assert tools.set_fleet(w_ov, 10)["ok"]
    w_ov.advance(4 * 3600.0)
    alerts = w_ov.sim.feedback_alerts()
    ov_alerts = [a for a in alerts if a["id"] == "fleet_overtrucked"]
    assert ov_alerts, f"Expected fleet_overtrucked alert with 1 EX & 10 trucks; got {[a['id'] for a in alerts]}"
    a0 = ov_alerts[0]
    assert a0["cause"] and a0["effect"] and a0["fix"]


def test_v16_stockpile_hysteresis_and_mill_low_feed_starvation_feedback():
    """Verify 80% throttle, 100% halt / <96% resume hysteresis, and <4 h low-feed & starvation alerts."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    sim = w.sim
    sp = next(d for d in w.layout.dumps.values() if d.kind == "ore")
    pl = w.layout.plants[1]
    sp_id = next(did for did, d in w.layout.dumps.items() if d is sp)

    # 1. Fill ore stockpile to 85% -> triggers dump_high throttle (not halted)
    cap_m3 = sp.design_capacity_m3
    fill_85_m3 = cap_m3 * 0.85
    fill_85_t = fill_85_m3 / sim.swell * sim.density
    sp.place(fill_85_m3, tonnes=fill_85_t, cu_t=fill_85_t * 0.008, domains={"sulfide": fill_85_t})
    sim.ore_dug_t += fill_85_t
    sim.ore_dumped_t += fill_85_t
    sim.dug_t += fill_85_t
    sim.dumped_t += fill_85_t
    sim.cu_dug_t += fill_85_t * 0.008

    fb_85 = {a["id"]: a for a in sim.feedback_alerts()}
    assert f"dump_high_{sp_id}" in fb_85
    assert f"dump_full_{sp_id}" not in fb_85

    # 2. Fill remaining to 100% -> triggers dump_full halt and latches hysteresis
    rem_m3 = max(0.0, cap_m3 - sp.placed_loose_m3 + 5.0)
    rem_t = rem_m3 / sim.swell * sim.density
    sp.place(rem_m3, tonnes=rem_t, cu_t=rem_t * 0.008, domains={"sulfide": rem_t})
    sim.ore_dug_t += rem_t
    sim.ore_dumped_t += rem_t
    sim.dug_t += rem_t
    sim.dumped_t += rem_t
    sim.cu_dug_t += rem_t * 0.008

    assert sim._pad_is_halted(sp_id, sp) is True
    fb_100 = {a["id"]: a for a in sim.feedback_alerts()}
    assert f"dump_full_{sp_id}" in fb_100

    # 3. Reclaim 2% (now at ~98% >= 96% resume threshold) -> hysteresis must STILL hold!
    reclaim_2_t = (cap_m3 * 0.02) / sim.swell * sim.density
    sp.reclaim_multi(reclaim_2_t, density=sim.density, swell=sim.swell)
    assert sim._pad_is_halted(sp_id, sp) is True, "Hysteresis failed: resumed above 96% threshold"

    # 4. Reclaim another 6% (now ~92% < 96%) -> halt clears!
    reclaim_6_t = (cap_m3 * 0.06) / sim.swell * sim.density
    sp.reclaim_multi(reclaim_6_t, density=sim.density, swell=sim.swell)
    assert sim._pad_is_halted(sp_id, sp) is False, "Hysteresis failed: stayed halted below 96%"

    # 5. Drain down to ~2 hours of ROM buffer (< 4 h low_feed threshold) -> mill enters low_feed 75% turndown
    target_2h_t = (pl.throughput_tpd / 24.0) * 2.0
    drain_t = max(0.0, sp.placed_tonnes - target_2h_t)
    sp.reclaim_multi(drain_t, density=sim.density, swell=sim.swell)
    # Pause trucks so stockpile isn't refilled while checking plant low_feed & starvation
    for tr in sim.trucks:
        tr.retire = True
    sim._advance_plant(600.0)
    assert pl.low_feed is True
    assert any(a["id"] == "mill_low_feed_1" for a in sim.feedback_alerts())

    # Drain completely to 0 t -> plant becomes starved and raises mill_starved_1
    sp.reclaim_multi(sp.placed_tonnes + 100.0, density=sim.density, swell=sim.swell)
    sim._advance_plant(600.0)
    assert pl.state == "starved"
    assert any(a["id"] == "mill_starved_1" for a in sim.feedback_alerts())


def test_v16_living_mine_all_5_events_economics_water_and_expiration():
    """All 5 Phase 18A Living Mine events must apply honest economics/water effects and expire cleanly."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="gold_heap_leach")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.sim.auto_blast = True
    w.advance(12 * 3600.0)  # seed stockpile & active operations

    # 1. Metal Rally (Option A: +18% price, +15% mill throughput, +$0.80/t wear OPEX for 4 d)
    r_tr = tools.trigger_market_event(w, kind="metal_rally")
    assert r_tr["ok"]
    ev_id = r_tr["event"]["id"]
    assert tools.respond_market_event(w, choice="a", event_id=ev_id)["ok"]
    now = float(w.sim.env.now)
    assert w.sim.events.price_mult(now) == pytest.approx(1.18, abs=1e-6)
    assert w.sim.events.plant_rate_mult(now) == pytest.approx(1.15, abs=1e-6)
    assert w.sim.events.plant_wear_usd_t(now) == pytest.approx(0.80, abs=1e-6)
    w.advance(12 * 3600.0)
    assert w.sim.event_revenue_delta_usd > 0.0
    assert w.sim.event_opex_delta_usd > 0.0
    # Advance past 4 d expiration
    w.advance(4 * 86400.0)
    now2 = float(w.sim.env.now)
    assert w.sim.events.price_mult(now2) == pytest.approx(1.0, abs=1e-6)
    assert w.sim.events.plant_rate_mult(now2) == pytest.approx(1.0, abs=1e-6)
    assert w.sim.events.plant_wear_usd_t(now2) == pytest.approx(0.0, abs=1e-6)

    # 2. Metal Dip (Option A: raises cutoff grade by +20%)
    co_before = w.sim.cutoff_grade_gt
    r_dip = tools.trigger_market_event(w, kind="metal_dip")
    assert tools.respond_market_event(w, choice="a", event_id=r_dip["event"]["id"])["ok"]
    assert w.sim.cutoff_grade_gt == pytest.approx(round(co_before * 1.20, 2), abs=0.02)

    # 3. Fuel Spike (Option A: enables queue_aware GPS dispatch + accrues fuel OPEX delta)
    assert tools.set_dispatch_mode(w, mode="fixed")["ok"]
    opex_before_fuel = w.sim.event_opex_delta_usd
    r_fuel = tools.trigger_market_event(w, kind="fuel_spike")
    assert tools.respond_market_event(w, choice="a", event_id=r_fuel["event"]["id"])["ok"]
    assert w.sim.dispatch_mode == "queue_aware"
    w.advance(6 * 3600.0)
    assert w.sim.event_opex_delta_usd > opex_before_fuel

    # 4. Cloudburst (Option A: forces dewatering ON + runs real 85 mm / 12 h storm with 0.0 m3 error)
    assert tools.set_dewatering(w, on=False)["ok"]
    r_st = tools.trigger_market_event(w, kind="cloudburst")
    assert tools.respond_market_event(w, choice="a", event_id=r_st["event"]["id"])["ok"]
    assert w.sim.dewatering_on is True
    w.advance(14 * 3600.0)
    assert w.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)

    # 5. Truck Breakdown (Option A: $35,000 expedited repair, 2 h downtime -> expires cleanly)
    opex_before_rep = w.sim.event_opex_delta_usd
    r_brk = tools.trigger_market_event(w, kind="truck_breakdown")
    assert tools.respond_market_event(w, choice="a", event_id=r_brk["event"]["id"])["ok"]
    assert w.sim.event_opex_delta_usd == pytest.approx(opex_before_rep + 35_000.0, abs=1.0)
    assert w.sim.events.availability_mult(float(w.sim.env.now)) == pytest.approx(0.85, abs=1e-6)
    w.advance(2.5 * 3600.0)
    assert w.sim.events.availability_mult(float(w.sim.env.now)) == pytest.approx(1.0, abs=1e-6)

    # Full economic cashflow reconciliation after all 5 events
    ec_d = w.sim.economics()
    expected_cash = ec_d["investor_budget_usd"] + ec_d["revenue_usd"] - ec_d["total_cost_usd"] - ec_d["capex_usd"]
    assert abs(ec_d["cash_balance_usd"] - expected_cash) < 0.10
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert w.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)
