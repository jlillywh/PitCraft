"""Stage V13 — Save/Load Round-Trip, Day-1 Restart & 30-Day Campaign Replay Integrity.

Verifies:
1. Lossless JSON save/load across active Blueprint expansions, multi-commodity processing,
   TSF flux ledgers, water ponds, Kuz-Ram powder factor, GPS dispatch mode, campaign mission
   progress, and Phase 18A news-ticker events — plus clean post-reload continuation.
2. Exact preservation of Iron sub-spec silica dilution penalty (`iron_revenue_penalty_usd`)
   and realized cash balance across save/load.
3. Day-1 rewind (`world.restart_simulation()`) restoring pristine pre-mining terrain and
   zeroed operating ledgers while preserving infrastructure design, setpoints, climate,
   powder factor, dispatch mode, and fleet CAPEX.
4. 30-day unattended multi-system replay stability with zero mass/metal/water drift,
   zero NaN/Inf, and calm non-stacking news-ticker event progression.
"""
from __future__ import annotations

import math

import numpy as np
import pytest

from mine import tools
from mine.config import load_config, merged
from mine.save import load_project, save_project
from mine.world import World


def test_v13_save_load_lossless_state_and_post_reload_conservation(tmp_path):
    """Save/load mid-operation & mid-expansion must preserve all state and stay conserved afterwards."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]

    # Configure rich engineering state: seasonal climate, fine blasting, GPS dispatch, campaign state
    assert tools.set_climate_profile(w, profile="monsoon_tropical")["ok"]
    assert tools.set_powder_factor(w, powder_factor_kg_t=0.36)["ok"]
    assert tools.set_dispatch_mode(w, mode="queue_aware")["ok"]
    w.sim.active_mission_id = "m3_storm_zero_discharge"
    w.sim.unlocked_missions = ["m1_first_gold", "m2_copper_expansion", "m3_storm_zero_discharge"]
    w.sim.mission_best_stars = {"m1_first_gold": 3, "m2_copper_expansion": 2}

    # Draft & approve a mid-run Blueprint TSF embankment raise (+3 m)
    tsf_h_before = float(w.sim.mine_layout.tsfs[1].dam_height_m)
    res_exp = tools.draft_blueprint_expansion(w, kind="tsf_raise", target_id=1, raise_m=3.0)
    assert res_exp["ok"], res_exp
    assert tools.approve_blueprint(w)["ok"]

    # Advance 18 h so trucks are loaded/hauling, plant is milling, TSF has flux, expansion is in progress
    for _ in range(6):
        w.advance(3 * 3600.0)

    # Trigger and respond to a living-mine news event
    ev = w.sim.events.trigger(float(w.sim.env.now), kind="metal_rally")
    assert tools.respond_market_event(w, choice="a", event_id=ev.id)["ok"]
    w.advance(3600.0)

    sim_before = w.sim
    mb_before = sim_before.mass_balance()
    wb_before = sim_before.water_balance()
    econ_before = sim_before.economics()
    tsf_flux_before = dict(sim_before.mine_layout.tsfs[1].flux)
    heights_before = sim_before.terrain.heights.copy()
    orig_before = sim_before.terrain.original.copy()
    assert mb_before["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert abs(wb_before["water_balance_error_m3"]) < 1e-4

    # Save & restore into a brand-new World
    save_info = save_project(w, "v13_rich_mine", saves_dir=tmp_path)
    assert save_info["size_bytes"] > 1000

    w2 = World(cfg)
    load_info = load_project(w2, "v13_rich_mine", saves_dir=tmp_path)
    assert load_info["sim_time_s"] == pytest.approx(float(sim_before.env.now), abs=1e-6)

    sim_after = w2.sim
    assert np.array_equal(sim_after.terrain.heights, heights_before)
    assert np.array_equal(sim_after.terrain.original, orig_before)
    assert sim_after.powder_factor == pytest.approx(0.36, abs=1e-9)
    assert sim_after.dispatch_mode == "queue_aware"
    assert sim_after.climate_profile == "monsoon_tropical"
    assert sim_after.active_mission_id == "m3_storm_zero_discharge"
    assert sim_after.unlocked_missions == ["m1_first_gold", "m2_copper_expansion", "m3_storm_zero_discharge"]
    assert sim_after.mission_best_stars == {"m1_first_gold": 3, "m2_copper_expansion": 2}
    assert sim_after.dug_t == pytest.approx(sim_before.dug_t, abs=1e-6)
    assert sim_after.ore_processed_t == pytest.approx(sim_before.ore_processed_t, abs=1e-6)
    assert sim_after.cu_recovered_t == pytest.approx(sim_before.cu_recovered_t, abs=1e-6)
    assert sim_after.tailings_solids_t == pytest.approx(sim_before.tailings_solids_t, abs=1e-6)
    assert sim_after.events.to_dict()["events"] == sim_before.events.to_dict()["events"]
    for k, v in tsf_flux_before.items():
        assert sim_after.mine_layout.tsfs[1].flux[k] == pytest.approx(v, abs=1e-6)

    econ_after = sim_after.economics()
    assert econ_after["cash_balance_usd"] == pytest.approx(econ_before["cash_balance_usd"], abs=0.05)
    assert econ_after["capex_usd"] == pytest.approx(econ_before["capex_usd"], abs=0.05)

    # Continue running reloaded world for 36 more hours so mid-flight trucks & TSF raise complete
    for _ in range(9):
        w2.advance(4 * 3600.0)
        assert w2.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-4)
        assert abs(w2.sim.water_balance()["water_balance_error_m3"]) < 1e-3

    assert w2.sim.dug_t > sim_before.dug_t
    assert w2.sim.mine_layout.tsfs[1].dam_height_m == pytest.approx(tsf_h_before + 3.0, abs=1e-6)


def test_v13_save_load_preserves_iron_dilution_penalty_and_cashflow(tmp_path):
    """Iron beneficiation sub-spec dilution penalty must survive save/load without cash jump."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="iron_beneficiation")["ok"]

    # Process a sub-spec 42% Fe batch directly through the live beneficiation plant
    pl = w.sim.mine_layout.plants[1]
    res = pl.process_multi(
        5000.0,
        {"Au_g": 0.0, "Cu_t": 0.0, "Fe_t": 2100.0},
        {"overburden": 0.0, "oxide": 5000.0, "transition": 0.0, "sulfide": 0.0},
        dt_s=3600.0,
        iron_spec_fe_pct=float(cfg["feedback"]["iron_spec_fe_pct"]),
        iron_price_usd_t=float(cfg["economics"]["iron_price_usd_t"]),
        iron_penalty_max=float(cfg["feedback"]["iron_dilution_price_penalty"]),
    )
    w.sim.ore_processed_t += res["ore_t"]
    w.sim.fe_processed_t += 2100.0
    w.sim.fe_recovered_t += res["fe_recovered_t"]
    w.sim.fe_tailings_t += res["fe_tailings_t"]
    assert pl.iron_revenue_penalty_usd > 1000.0

    pen_before = pl.iron_revenue_penalty_usd
    econ_before = w.sim.economics()

    save_project(w, "v13_iron_pen", saves_dir=tmp_path)
    w2 = World(cfg)
    load_project(w2, "v13_iron_pen", saves_dir=tmp_path)

    assert w2.sim.mine_layout.plants[1].iron_revenue_penalty_usd == pytest.approx(pen_before, abs=1e-4)
    econ_after = w2.sim.economics()
    assert econ_after["fe_revenue_usd"] == pytest.approx(econ_before["fe_revenue_usd"], abs=0.02)
    assert econ_after["cash_balance_usd"] == pytest.approx(econ_before["cash_balance_usd"], abs=0.02)


def test_v13_restart_simulation_day1_rewind_preserves_design_and_clears_ledgers():
    """Day-1 rewind must reset terrain & ledgers to t=0 while keeping design, setpoints & settings."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]

    assert tools.set_climate_profile(w, profile="monsoon_tropical")["ok"]
    assert tools.set_powder_factor(w, powder_factor_kg_t=0.34)["ok"]
    assert tools.set_dispatch_mode(w, mode="queue_aware")["ok"]
    assert w.sim.buy_truck(count=1)["count"] == 1
    w.sim.mine_layout.dumps[1].max_lifts = 4
    w.sim.mine_layout.tsfs[1].target_freeboard_m = 3.0
    w.sim.active_mission_id = "m2_copper_expansion"

    trucks_before = len(w.sim.trucks)
    equip_capex_before = float(w.sim.equipment_capex_usd)
    for _ in range(6):
        w.advance(4 * 3600.0)
    assert w.sim.dug_t > 500.0

    w.restart_simulation()
    sim = w.sim

    # All operating ledgers & terrain cleanly rewound to Day 1
    assert float(sim.env.now) == 0.0
    assert sim.dug_t == 0.0
    assert sim.ore_processed_t == 0.0
    assert sim.tailings_solids_t == 0.0
    assert sim.water.pit_water_m3 == 0.0
    assert sim.mine_layout.tsfs[1].pond_volume_m3 == 0.0
    assert np.array_equal(sim.terrain.heights, sim.terrain.original)

    # Infrastructure design, setpoints, climate, blasting, dispatch & fleet CAPEX preserved
    assert len(sim.trucks) == trucks_before
    assert sim.equipment_capex_usd == pytest.approx(equip_capex_before, abs=1e-6)
    assert sim.mine_layout.dumps[1].max_lifts == 4
    assert sim.mine_layout.tsfs[1].target_freeboard_m == pytest.approx(3.0, abs=1e-9)
    assert sim.climate_profile == "monsoon_tropical"
    assert sim.powder_factor == pytest.approx(0.34, abs=1e-9)
    assert sim.dispatch_mode == "queue_aware"
    assert sim.active_mission_id == "m2_copper_expansion"

    # Mine operates cleanly after Day-1 rewind
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(12 * 3600.0)
    assert sim.dug_t > 0.0
    assert sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert abs(sim.water_balance()["water_balance_error_m3"]) < 1e-4


def test_v13_30_day_unattended_campaign_replay_stability():
    """30-day continuous multi-system replay must stay conserved with zero NaN/Inf and calm events."""
    cfg = merged(
        load_config(),
        {
            "scenario": {"start": "bare"},
            "plant": {"step_s": 3600.0},
            "water": {"step_s": 3600.0},
        },
    )
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="gold_heap_leach")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    assert tools.set_climate_profile(w, profile="monsoon_tropical")["ok"]

    events_handled = 0
    prev_t = 0.0
    for day in range(1, 31):
        w.advance(86400.0)
        sim = w.sim
        now_s = float(sim.env.now)
        assert now_s > prev_t
        prev_t = now_s

        # Auto-resolve any pending news-ticker event like an active student player
        pending = sim.events.get_event()
        if pending is not None and pending.chosen is None:
            assert tools.respond_market_event(w, choice="a", event_id=pending.id)["ok"]
            events_handled += 1

        mb = sim.mass_balance()
        wb = sim.water_balance()
        econ = sim.economics()
        assert mb["error_t"] == pytest.approx(0.0, abs=1e-4), f"Day {day} mass err: {mb['error_t']}"
        assert abs(wb["water_balance_error_m3"]) < 1e-3, f"Day {day} water err: {wb['water_balance_error_m3']}"

        # Gold conservation across trucks, waste, stockpiles, recovered & tailings
        au_on_trucks = sum(tr.gold_g for tr in sim.trucks)
        au_on_pads = sum(d.placed_gold_g for d in sim.mine_layout.dumps.values())
        au_accounted = au_on_trucks + au_on_pads + sim.gold_recovered_g + sim.gold_tailings_g
        assert abs(sim.gold_dug_g - au_accounted) < 1e-3, (
            f"Day {day} Au balance drift: dug={sim.gold_dug_g} vs accounted={au_accounted}"
        )

        # Zero NaN/Inf across economics & water storage
        for key in ("revenue_usd", "total_cost_usd", "capex_usd", "cash_balance_usd"):
            assert math.isfinite(float(econ[key])), f"Day {day} non-finite {key}"
        assert sim.water.pit_water_m3 >= -1e-6
        for wp in sim.mine_layout.water_ponds.values():
            assert wp.volume_m3 >= -1e-6

    assert float(w.sim.env.now) == pytest.approx(30.0 * 86400.0, abs=1.0)
    assert events_handled >= 1, "Expected at least one news-ticker event over 30 operating days"
    assert w.sim.gold_recovered_g > 0.0
