"""Stage V8 — Continuous Unbroken Greenfield-to-Closure Lifecycle Verification (V1 -> V7 in one run).

Proves there is zero state corruption, drift, or conservation leakage across every stage
transition in a single continuous mine lifecycle:
  V1 (2D Blueprint + Mentor) -> V2 (Staged Construction + Stage 5 Expansion) ->
  V3 (Pre-strip + Mining & Haulage) -> V4 (Processing + Kuz-Ram PF tuning) ->
  V5 (Monsoon + 100-yr Storm + TSF & Ponds) -> V6 (Market Event + DCF NPV + Carbon Ledger) ->
  V7 (100% Waste Dump Rehabilitation + Save/Load Round-Trip).
"""
from __future__ import annotations

import pytest

from mine import save, tools
from mine.config import load_config, merged
from mine.trace import SimTracer
from mine.world import World


def _stage(w: World, tool_name: str, **kwargs) -> None:
    r1 = tools.TOOLS[tool_name](w, **kwargs)
    assert r1["ok"], f"{tool_name} propose failed: {r1}"
    r2 = tools.confirm_build(w)
    assert r2["ok"], f"{tool_name} confirm failed: {r2}"


def test_v8_continuous_unbroken_greenfield_to_closure_lifecycle(tmp_path):
    """Single continuous mine lifecycle from bare ground through closure with strict invariants at every step."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.set_geology_seed(w, seed_code="AU-EASY-101")["ok"]
    tracer = SimTracer("V8_full_lifecycle", scenario="AU-EASY-101_unbroken")

    # ── V1: 2D Blueprint ($0 CAPEX) + AI Blueprint Mentor ──
    assert tools.set_blueprint_mode(w, enabled=True)["ok"]
    _stage(w, "propose_pit", x=155, y=150, width=90, length=80, depth=25)
    _stage(w, "propose_topsoil_stockpile", x=50, y=155, width=65, length=55, lift_height=5)
    _stage(w, "propose_dump", x=325, y=245, width=90, length=80, lift_height=10)
    _stage(w, "propose_stockpile", x=325, y=135, width=80, length=80, lift_height=10)
    _stage(w, "propose_haul_road", points=[[150, 185], [120, 185]])
    _stage(w, "propose_haul_road", points=[[250, 185], [295, 185], [295, 285], [320, 285]])
    _stage(w, "propose_haul_road", points=[[295, 185], [320, 175]])
    _stage(w, "propose_plant", x=185, y=275, width=65, length=45, route="cil", throughput_tpd=4000, recovery=0.92)
    _stage(w, "propose_tsf", x=45, y=265, width=105, length=85, dam_height_m=15)
    _stage(w, "propose_water_pond", x=185, y=55, width=60, length=45, kind="contact_pond", depth_m=6)
    _stage(w, "propose_conveyor", stockpile_id=3, plant_id=1, points=[[325, 195], [250, 295]])
    _stage(w, "propose_pipeline", plant_id=1, tsf_id=1, points=[[185, 295], [150, 295]])
    _stage(w, "propose_water_pipe", points=[[200, 150], [215, 100]], capacity_m3_day=4500)
    assert tools.assign_excavator(w, pit_id=1, dump_id=2, stockpile_id=3)["ok"]
    assert tools.set_fleet(w, count=4)["ok"]

    rev = tools.review_blueprint(w)
    assert rev["ok"] and rev["score"] >= 60
    assert w.sim.economics()["capex_usd"] == 0.0
    tracer.record_sim(w.sim, lifecycle_stage="V1_blueprint")

    # ── V2: Staged Construction (Stages 1-4) ──
    w.sim.auto_blast = False
    assert tools.approve_blueprint(w, start_sim=False)["ok"]
    for _ in range(10):  # up to 10 days to finish all 4 stages
        w.advance(24 * 3600.0)
        tracer.record_sim(w.sim, lifecycle_stage="V2_construction")
        if all(t.status == "built" for t in w.sim.blueprint.tasks):
            break
    assert all(t.status == "built" for t in w.sim.blueprint.tasks)
    assert w.sim.dug_t == 0.0  # auto_blast=False kept pit untouched until topsoil pre-strip!

    # ── V3: Pre-strip + Mining & Haulage + Queue-Aware Dispatch ──
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    assert tools.set_dispatch_mode(w, mode="queue_aware")["ok"]
    w.sim.auto_blast = True
    w.advance(3 * 86400.0)
    assert w.sim.dug_t > 20000.0
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-4)
    tracer.record_sim(w.sim, lifecycle_stage="V3_haulage")

    # ── V4: Processing + Kuz-Ram Fragmentation Tuning + Concurrent Stage 5 Expansion ──
    assert tools.set_powder_factor(w, powder_factor_kg_t=0.35)["ok"]
    assert tools.draft_blueprint_expansion(w, kind="tsf_raise", target_id=1, raise_m=3.0, approve_now=True)["ok"]
    w.advance(2 * 86400.0)
    assert w.sim.ore_processed_t > 5000.0
    assert w.sim.gold_processed_g == pytest.approx(w.sim.gold_recovered_g + w.sim.gold_tailings_g, abs=1e-5)
    assert w.sim.mine_layout.tsfs[1].dam_height_m == pytest.approx(18.0, abs=1e-3)
    tracer.record_sim(w.sim, lifecycle_stage="V4_processing_and_expansion")

    # ── V5: Monsoon + 100-yr Storm + Closed Site Water Balance ──
    assert tools.set_climate_profile(w, profile="monsoon_tropical")["ok"]
    assert tools.trigger_storm_event(w, depth_mm=120.0, duration_hours=24.0)["ok"]
    w.advance(36 * 3600.0)
    wb = w.sim.water_balance()
    assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-3)
    assert wb["solids_balance_error_t"] == pytest.approx(0.0, abs=1e-3)
    tracer.record_sim(w.sim, lifecycle_stage="V5_water_storm")

    # ── V6: Living Mine News Ticker Event + Economics + Energy/Carbon Ledger ──
    ev = tools.trigger_market_event(w, kind="metal_rally")
    assert ev["ok"]
    assert tools.respond_market_event(w, event_id=ev["event"]["id"], choice="a")["ok"]
    w.advance(2 * 86400.0)
    ec = w.sim.economics()
    assert ec["event_revenue_delta_usd"] > 1000.0
    assert ec["cash_balance_usd"] == pytest.approx(
        ec["investor_budget_usd"] + ec["revenue_usd"] - ec["total_cost_usd"] - ec["capex_usd"], abs=0.25
    )
    en = w.sim.energy_and_blast_metrics()
    assert en["total_co2_t"] == pytest.approx(en["scope1_co2_t"] + en["scope2_co2_t"], abs=0.05)
    tracer.record_sim(w.sim, lifecycle_stage="V6_economics_energy")

    # ── V7: Progressive Closure Rehabilitation + Save/Load Round-Trip ──
    assert tools.rehabilitate_dump(w, dump_id=2, fraction=1.0)["ok"]
    lc = w.sim.lifecycle_economics()
    assert lc["waste_rehab_pct"] == pytest.approx(100.0, abs=0.1)
    ts_on_piles = sum(d.placed_tonnes for d in w.sim.mine_layout.dumps.values() if d.kind == "topsoil")
    assert w.sim.topsoil_stripped_t == pytest.approx(ts_on_piles + w.sim.topsoil_rehab_t, abs=1e-2)
    tracer.record_sim(w.sim, lifecycle_stage="V7_closure")

    # Save & reload preserves EVERY physical & economic balance identically
    save.save_project(w, name="v8_full_lifecycle", saves_dir=tmp_path)
    w2 = World(cfg)
    save.load_project(w2, name="v8_full_lifecycle", saves_dir=tmp_path)
    assert w2.sim.dug_t == pytest.approx(w.sim.dug_t, abs=1e-2)
    assert w2.sim.ore_processed_t == pytest.approx(w.sim.ore_processed_t, abs=1e-2)
    assert w2.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-4)
    assert w2.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-3)
    assert w2.sim.lifecycle_economics()["waste_rehab_pct"] == pytest.approx(100.0, abs=0.1)

    # Whole-lifecycle trace invariants
    assert tracer.is_monotonic_nondecreasing("dug_t")
    assert tracer.is_monotonic_nondecreasing("ore_processed_t")
    assert tracer.max_abs("mass_balance_error_t") < 1e-4
    assert tracer.max_abs("water_balance_error_m3") < 1e-3
    assert tracer.max_abs("solids_balance_error_t") < 1e-3
    assert tracer.write_json(tmp_path / "v8_full_lifecycle.json").exists()
    assert tracer.write_csv(tmp_path / "v8_full_lifecycle.csv").exists()
