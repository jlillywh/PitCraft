"""Phase 18A: Living Mine News Ticker (Dynamic Market & Weather Events) tests."""
import pytest

from mine import save, tools
from mine.config import load_config, merged
from mine.events import EventEngine
from mine.world import World


def test_event_engine_is_deterministic_per_seed():
    e1 = EventEngine(seed=101, deposit="gold")
    e2 = EventEngine(seed=101, deposit="gold")
    seq1 = [e1.trigger(i * 86400.0).kind for i in range(5)]
    seq2 = [e2.trigger(i * 86400.0).kind for i in range(5)]
    assert seq1 == seq2
    assert set(seq1) == {"metal_rally", "metal_dip", "fuel_spike", "cloudburst", "truck_breakdown"}


def test_metal_rally_accrues_strictly_incremental_revenue_and_save_roundtrip(tmp_path):
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="gold_heap_leach")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(2 * 86400)

    # Before rally: zero event revenue delta
    ec_pre = w.sim.economics()
    assert ec_pre["event_revenue_delta_usd"] == 0.0

    # Trigger Gold Rally (+18%) and choose Option A (Ramp Mill +15%, +$0.80/t wear)
    r_trig = tools.trigger_market_event(w, kind="metal_rally")
    assert r_trig["ok"] and r_trig["event"]["kind"] == "metal_rally"
    r_resp = tools.respond_market_event(w, event_id=r_trig["event"]["id"], choice="a")
    assert r_resp["ok"] and r_resp["event"]["chosen"] == "a"
    assert r_resp["event"]["plant_rate_mult"] == pytest.approx(1.15, abs=1e-3)

    # Advance 2 days inside rally -> positive incremental revenue & wear OPEX accrued
    w.advance(2 * 86400)
    ec_mid = w.sim.economics()
    assert ec_mid["event_revenue_delta_usd"] > 5000.0
    assert ec_mid["event_opex_delta_usd"] > 500.0
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)

    # Save & load round-trip preserves event state and banked bonus dollars
    save.save_project(w, name="p18a_test", saves_dir=tmp_path)
    w2 = World(cfg)
    save.load_project(w2, name="p18a_test", saves_dir=tmp_path)
    assert w2.sim.event_revenue_delta_usd == pytest.approx(w.sim.event_revenue_delta_usd, abs=1e-2)
    assert w2.sim.event_opex_delta_usd == pytest.approx(w.sim.event_opex_delta_usd, abs=1e-2)
    assert len(w2.sim.events.events) == len(w.sim.events.events)

    # Advance past rally end (+3 days): bonus revenue stays banked, new pours sell at base price
    w2.advance(3 * 86400)
    rev_after_expiry = w2.sim.event_revenue_delta_usd
    w2.advance(1 * 86400)
    assert w2.sim.event_revenue_delta_usd == pytest.approx(rev_after_expiry, abs=1e-2)


def test_cloudburst_fuel_dip_and_breakdown_apply_real_engineering_effects():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]

    # 1. Metal Dip Option A -> raises cutoff grade +20%
    old_cut = w.sim.cutoff_grade_gt
    e_dip = tools.trigger_market_event(w, kind="metal_dip")
    assert tools.respond_market_event(w, event_id=e_dip["event"]["id"], choice="a")["ok"]
    assert w.sim.cutoff_grade_gt == pytest.approx(round(old_cut * 1.20, 3), abs=1e-4)

    # 2. Fuel Spike Option A -> enables queue_aware dispatch
    e_fuel = tools.trigger_market_event(w, kind="fuel_spike")
    assert tools.respond_market_event(w, event_id=e_fuel["event"]["id"], choice="a")["ok"]
    assert w.sim.dispatch_mode == "queue_aware"

    # 3. Truck Breakdown Option A -> real $35,000 expedited repair OPEX
    opex_before = w.sim.event_opex_delta_usd
    e_brk = tools.trigger_market_event(w, kind="truck_breakdown")
    assert tools.respond_market_event(w, event_id=e_brk["event"]["id"], choice="a")["ok"]
    assert w.sim.event_opex_delta_usd == pytest.approx(opex_before + 35000.0, abs=1e-2)

    # 4. Cloudburst Option A -> forces dewatering_on ON and fires real 85 mm / 12 h storm with 0.0 m3 closure
    w.sim.dewatering_on = False
    e_cb = tools.trigger_market_event(w, kind="cloudburst")
    assert tools.respond_market_event(w, event_id=e_cb["event"]["id"], choice="a")["ok"]
    assert w.sim.dewatering_on is True
    assert w.sim.active_storm is not None
    w.advance(14 * 3600)
    assert w.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)


def test_event_pacing_enforces_calm_cooldown_and_mute_toggle():
    """Playtest polish: events never overlap back-to-back, keep >= 2 calm days after expiry, and honor mute."""
    eng = EventEngine(seed=101, deposit="gold", enabled=True)
    # No events during early-game runway (days 0..4)
    for d in range(5):
        assert eng.maybe_trigger(d * 86400.0, mine_operating=True) is None
    # First event arrives between day 5 and day 7
    ev1 = None
    for h in range(5 * 24, 7 * 24 + 1, 6):
        ev1 = eng.maybe_trigger(h * 3600.0, mine_operating=True)
        if ev1 is not None:
            break
    assert ev1 is not None
    # Answer immediately; no second event may fire while ev1 is active or within 2.0 calm days of ev1.end_s
    eng.pending_event_id = None
    ev1.chosen = "b"
    assert eng.maybe_trigger(ev1.end_s - 3600.0, mine_operating=True) is None
    assert eng.maybe_trigger(ev1.end_s + 1.5 * 86400.0, mine_operating=True) is None
    # Muting prevents any automatic trigger even weeks later
    eng.enabled = False
    assert eng.maybe_trigger(ev1.end_s + 30.0 * 86400.0, mine_operating=True) is None
