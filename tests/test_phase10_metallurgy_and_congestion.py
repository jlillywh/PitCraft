"""Tests for Phase 10.4 (Gold/Copper/Iron metallurgy & mill starvation) and Phase 10.5 (dump congestion & fleet advisor)."""
import pytest

from mine import tools
from mine.config import load_config, merged
from mine.world import World


def _build_plant_mine(deposit: str, route: str, tpd: float = 4000.0, with_tsf: bool = True):
    cfg = merged(load_config(), {"scenario": {"start": "bare"}, "geology": {"deposit": deposit}})
    w = World(cfg)
    assert tools.propose_pit(w, x=155.0, y=150.0, width=80.0, length=80.0, depth=20.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=350.0, y=240.0, width=100.0, length=90.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_stockpile(w, x=350.0, y=110.0, width=80.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_plant(w, x=220.0, y=300.0, width=60.0, length=40.0, route=route, throughput_tpd=tpd)["ok"]
    assert tools.confirm_build(w)["ok"]
    if with_tsf:
        assert tools.propose_tsf(w, x=40.0, y=270.0, width=110.0, length=90.0, dam_height_m=15.0)["ok"]
        assert tools.confirm_build(w)["ok"]
        assert tools.propose_pipeline(w)["ok"]
        assert tools.confirm_build(w)["ok"]
    assert tools.propose_conveyor(w)["ok"]
    assert tools.confirm_build(w)["ok"]
    return w, w.layout.dumps[2], w.layout.plants[1]


def test_gold_sulfide_on_heap_leach_mismatch_and_cashflow_impact():
    w_hl, sp_hl, pl_hl = _build_plant_mine("gold", "heap_leach", tpd=4000.0, with_tsf=False)
    w_cil, sp_cil, pl_cil = _build_plant_mine("gold", "cil", tpd=4000.0, with_tsf=True)

    # Feed identical 1,500 t of 2.5 g/t refractory sulfide gold ore to Heap Leach vs CIL
    vol = 1500.0 / w_hl.sim.density * w_hl.sim.swell
    doms = {"overburden": 0.0, "oxide": 100.0, "transition": 100.0, "sulfide": 1300.0}
    sp_hl.place(vol, tonnes=1500.0, gold_g=1500.0 * 2.5, domains=doms)
    sp_cil.place(vol, tonnes=1500.0, gold_g=1500.0 * 2.5, domains=doms)
    w_hl.sim.dug_t = w_hl.sim.dumped_t = w_hl.sim.ore_dug_t = w_hl.sim.ore_dumped_t = 1500.0
    w_hl.sim.gold_dug_g = w_hl.sim.gold_ore_g = 1500.0 * 2.5
    w_cil.sim.dug_t = w_cil.sim.dumped_t = w_cil.sim.ore_dug_t = w_cil.sim.ore_dumped_t = 1500.0
    w_cil.sim.gold_dug_g = w_cil.sim.gold_ore_g = 1500.0 * 2.5

    w_hl.advance(3 * 3600)
    w_cil.advance(3 * 3600)

    assert pl_hl.last_mismatch_kind == "gold_sulfide_on_heap"
    assert pl_hl.last_eff_recovery < 0.35
    assert w_hl.sim.economics()["au_revenue_usd"] < w_cil.sim.economics()["au_revenue_usd"] * 0.5
    alerts = w_hl.sim.feedback_alerts()
    a = next((x for x in alerts if x["id"] == "met_mismatch_1"), None)
    assert a is not None and a["cause"] and a["effect"] and a["fix"]
    assert w_hl.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert w_hl.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-5)


def test_copper_oxide_on_flotation_mismatch():
    w, sp, pl = _build_plant_mine("copper", "flotation", tpd=6000.0, with_tsf=True)
    vol = 2000.0 / w.sim.density * w.sim.swell
    doms = {"overburden": 200.0, "oxide": 1600.0, "transition": 100.0, "sulfide": 100.0}
    sp.place(vol, tonnes=2000.0, cu_t=2000.0 * 0.012, domains=doms)
    w.sim.dug_t = w.sim.dumped_t = w.sim.ore_dug_t = w.sim.ore_dumped_t = 2000.0
    w.sim.cu_dug_t = w.sim.cu_ore_t = 2000.0 * 0.012

    w.advance(2 * 3600)
    assert pl.last_mismatch_kind == "copper_oxide_on_flotation"
    assert pl.last_eff_recovery < 0.45
    alerts = w.sim.feedback_alerts()
    assert any(a["id"] == "met_mismatch_1" and "Oxidized" in a["cause"] for a in alerts)
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert w.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-5)


def test_iron_dilution_increases_tailings_and_reduces_realized_revenue():
    w_dil, sp_dil, pl_dil = _build_plant_mine("iron", "beneficiation", tpd=12000.0, with_tsf=True)
    w_hi, sp_hi, pl_hi = _build_plant_mine("iron", "beneficiation", tpd=12000.0, with_tsf=True)

    # Diluted 42% Fe (< 52% spec) vs high-grade 60% Fe
    vol = 4000.0 / w_dil.sim.density * w_dil.sim.swell
    doms = {"overburden": 0.0, "oxide": 4000.0, "transition": 0.0, "sulfide": 0.0}
    sp_dil.place(vol, tonnes=4000.0, fe_t=4000.0 * 0.42, domains=doms)
    sp_hi.place(vol, tonnes=4000.0, fe_t=4000.0 * 0.60, domains=doms)
    for w_i, fe_frac in [(w_dil, 0.42), (w_hi, 0.60)]:
        w_i.sim.dug_t = w_i.sim.dumped_t = w_i.sim.ore_dug_t = w_i.sim.ore_dumped_t = 4000.0
        w_i.sim.fe_dug_t = w_i.sim.fe_ore_t = 4000.0 * fe_frac

    w_dil.advance(2 * 3600)
    w_hi.advance(2 * 3600)

    assert pl_dil.last_mismatch_kind == "iron_low_grade_dilution"
    assert pl_hi.last_mismatch_kind == ""
    assert pl_dil.iron_revenue_penalty_usd > 0.0
    # Diluted feed rejects a higher tailings fraction than baseline 25%
    assert pl_dil.tailings_solids_t > pl_hi.tailings_solids_t
    # Penalty reduces realized Fe revenue directly
    econ_dil = w_dil.sim.economics()
    gross_fe_rev = econ_dil["fe_recovered_t"] * w_dil.cfg["economics"]["iron_price_usd_t"]
    assert econ_dil["fe_revenue_usd"] == pytest.approx(gross_fe_rev - pl_dil.iron_revenue_penalty_usd, abs=0.5)
    assert any(a["id"] == "met_mismatch_1" and "Diluted iron" in a["cause"] for a in w_dil.sim.feedback_alerts())
    assert w_dil.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert w_dil.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-5)
    assert w_dil.sim.water_balance()["solids_balance_error_t"] == pytest.approx(0.0, abs=1e-4)


def test_mill_low_feed_turndown_and_starvation_alerts():
    w, sp, pl = _build_plant_mine("gold", "cil", tpd=4800.0, with_tsf=True)  # 200 t/h
    # Place 400 t -> 2.0 h buffer (< 4.0 h low_feed threshold)
    vol = 400.0 / w.sim.density * w.sim.swell
    sp.place(vol, tonnes=400.0, gold_g=800.0, domains={"overburden": 0.0, "oxide": 400.0, "transition": 0.0, "sulfide": 0.0})
    w.sim.dug_t = w.sim.dumped_t = w.sim.ore_dug_t = w.sim.ore_dumped_t = 400.0
    w.sim.gold_dug_g = w.sim.gold_ore_g = 800.0

    w.advance(300)  # 1 plant step (5 min)
    assert pl.state == "running" and pl.low_feed is True
    assert pl.rom_buffer_hours < 4.0
    alerts_low = w.sim.feedback_alerts()
    assert any(a["id"] == "mill_low_feed_1" and a["severity"] == "throttle" for a in alerts_low)

    # Advance 6 h so ROM drains completely -> starved HALT alert
    w.advance(6 * 3600)
    assert pl.state == "starved"
    alerts_starved = w.sim.feedback_alerts()
    assert any(a["id"] == "mill_starved_1" and a["severity"] == "halt" for a in alerts_starved)
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)


def test_dump_crest_congestion_and_fleet_advisor():
    # Compact dump (25x25 m -> 1 tipping bay) + 10 trucks on 1 excavator -> triggers dump congestion & over-trucked advisor
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.propose_pit(w, x=155.0, y=150.0, width=80.0, length=80.0, depth=20.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=320.0, y=150.0, width=25.0, length=25.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, points=[[240.0, 190.0], [315.0, 162.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=1)["ok"]
    assert tools.set_fleet(w, 10)["ok"]

    assert w.sim._dump_bay_capacity(w.layout.dumps[1]) == 1
    w.advance(2 * 3600)
    assert w.sim.loads_dumped >= 6
    alerts = w.sim.feedback_alerts()
    assert any(a["id"] == "fleet_overtrucked" and a["cause"] and a["effect"] and a["fix"] for a in alerts)
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert w.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-5)
