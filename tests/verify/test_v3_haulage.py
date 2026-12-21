"""Stage V3 — Mining & Haulage Verification: mass/ore/waste/volume closure, grade-limited DEM cycle times & dispatch KPIs."""
from __future__ import annotations

import numpy as np
import pytest

from mine import tools
from mine.config import kmh_to_ms, load_config, merged
from mine.route import Route
from mine.terrain import Terrain
from mine.trace import SimTracer
from mine.world import World


@pytest.mark.parametrize("scenario_id", ["gold_heap_leach", "copper_flotation", "iron_beneficiation"])
def test_v3_mass_ore_waste_and_pit_volume_conservation_across_starters(scenario_id: str, tmp_path):
    """Step every 4 hours for 48 h across Gold, Copper & Iron starters verifying exact mass/ore/waste/volume closure."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id=scenario_id)["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]

    tracer = SimTracer("V3_haulage", scenario=scenario_id)
    bank_density = float(cfg["material"]["bank_density_t_m3"])

    for _ in range(12):
        w.advance(4 * 3600.0)
        sim = w.sim
        mb = sim.mass_balance()
        # 1. Tonnes dug == tonnes on trucks + tonnes delivered to dumps/stockpiles
        assert mb["error_t"] == pytest.approx(0.0, abs=1e-5)
        loading_t = sum(tr.payload_t for tr in sim.trucks if tr.state == "load")
        assert sim.dug_t == pytest.approx(sim.ore_dug_t + sim.waste_dug_t + loading_t, abs=1e-4)

        # 2. Ore delivered == ore currently on ore stockpiles + ore reclaimed/milled by plant
        ore_on_pads = sum(d.placed_tonnes for d in sim.mine_layout.dumps.values() if d.kind == "ore")
        waste_on_pads = sum(d.placed_tonnes for d in sim.mine_layout.dumps.values() if d.kind == "waste")
        assert ore_on_pads >= 0.0 and waste_on_pads >= 0.0
        assert sim.ore_dumped_t == pytest.approx(ore_on_pads + sim.ore_processed_t, abs=1e-3)
        assert sim.waste_dumped_t == pytest.approx(waste_on_pads, abs=1e-3)

        # 3. Pit bank-volume conservation: removed_bank_m3 * density == dug_t
        pit = sim.mine_layout.pits[1]
        assert pit.removed_bank_m3 * bank_density == pytest.approx(sim.dug_t, abs=1e-2)
        assert (
            pit.in_situ_m3 + pit.blasted_in_place_m3 + pit.removed_bank_m3 + pit.topsoil_stripped_m3
        ) == pytest.approx(pit.design_volume_m3, abs=1e-2)

        tracer.record_sim(sim, ore_on_pads_t=round(ore_on_pads, 2), waste_on_pads_t=round(waste_on_pads, 2))

    assert w.sim.dug_t > 10000.0
    assert tracer.is_monotonic_nondecreasing("dug_t")
    assert tracer.max_abs("mass_balance_error_t") < 1e-5
    assert tracer.write_csv(tmp_path / f"v3_{scenario_id}.csv").exists()


def test_v3_grade_limited_dem_truck_cycle_time_matches_hand_calculation():
    """Independent hand calculation of flat vs 8% uphill DEM rimpull/retarder travel times."""
    cfg = load_config()
    v_haul = kmh_to_ms(float(cfg["trucks"]["speed_loaded_kmh"]))
    v_ret = kmh_to_ms(float(cfg["trucks"]["speed_empty_kmh"]))
    hg = cfg.get("haul_grade", {})
    k_up_ld = float(hg.get("uphill_loaded_factor", 18.0))
    k_dn_em = float(hg.get("downhill_empty_factor", 4.0))

    # 1. Flat 200 m route -> exact distance / speed
    t_flat = Terrain(400.0, 200.0, 1.0, 100.0)
    r_flat = Route([(100.0, 100.0), (300.0, 100.0)])
    pf_flat_h = r_flat.travel_profile(t_flat, v_haul, k_up=k_up_ld, k_dn=4.0, reverse=False)
    pf_flat_r = r_flat.travel_profile(t_flat, v_ret, k_up=6.0, k_dn=k_dn_em, reverse=True)
    assert pf_flat_h["travel_time_s"] == pytest.approx(200.0 / v_haul, abs=1e-6)
    assert pf_flat_r["travel_time_s"] == pytest.approx(200.0 / v_ret, abs=1e-6)
    assert pf_flat_h["max_grade_pct"] == pytest.approx(0.0, abs=1e-6)

    # 2. Constant 8% uphill DEM: z(x) = 100 + 0.08 * (x - 100) over 200 m -> +16.0 m climb
    t_slope = Terrain(400.0, 200.0, 1.0, 100.0)
    xs = (np.arange(t_slope.nx, dtype=float) + 0.5)
    t_slope.heights[:, :] = 100.0 + 0.08 * np.maximum(0.0, xs - 100.0)[None, :]
    t_slope.original[:, :] = t_slope.heights
    pf_slope_h = r_flat.travel_profile(t_slope, v_haul, k_up=k_up_ld, k_dn=4.0, reverse=False)
    pf_slope_r = r_flat.travel_profile(t_slope, v_ret, k_up=6.0, k_dn=k_dn_em, reverse=True)
    # Independent hand calc: slope distance = hypot(200, 16) = 200.638979 m, grade = 0.08
    slope_dist = float(np.hypot(200.0, 16.0))
    hand_v_up = v_haul / (1.0 + k_up_ld * 0.08)
    hand_v_dn = v_ret / (1.0 + k_dn_em * 0.08)
    hand_haul_s = slope_dist / hand_v_up
    hand_ret_s = slope_dist / hand_v_dn

    assert pf_slope_h["elev_gain_m"] == pytest.approx(16.0, abs=0.25)
    assert pf_slope_h["max_grade_pct"] == pytest.approx(8.0, abs=0.25)
    assert pf_slope_h["travel_time_s"] == pytest.approx(hand_haul_s, rel=0.02)
    assert pf_slope_r["travel_time_s"] == pytest.approx(hand_ret_s, rel=0.02)
    assert pf_slope_h["travel_time_s"] > pf_flat_h["travel_time_s"] * 2.0  # 8% loaded climb slows trucks > 2x!


def test_v3_queue_aware_dispatch_kpis_vs_fixed_assignment():
    """Compare fixed vs queue-aware GPS dispatch on Iron Ore fleet with exact mass closure."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})

    def _run_mode(mode: str) -> dict:
        w = World(cfg)
        assert tools.load_scenario(w, scenario_id="iron_beneficiation")["ok"]
        assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
        assert tools.strip_overburden(w, pit_id=1)["ok"]
        assert tools.buy_equipment(w, kind="excavator", count=1)["ok"]
        assert tools.set_fleet(w, count=6)["ok"]
        assert tools.set_dispatch_mode(w, mode=mode)["ok"]
        w.advance(24 * 3600.0)
        assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)
        snap = w.sim.snapshot()["stats"]
        return {
            "dug_t": snap["tonnes_dug"],
            "tph": snap["productivity_tph"],
            "queue_min": snap["avg_queue_min_per_load"],
            "cmp": snap["dispatch_comparison"],
        }

    fixed = _run_mode("fixed")
    qaware = _run_mode("queue_aware")
    assert fixed["tph"] > 0.0 and qaware["tph"] > 0.0
    assert qaware["dug_t"] >= fixed["dug_t"]
    assert qaware["cmp"]["dispatch_mode"] == "queue_aware"
    assert qaware["cmp"]["productivity_tph"] >= fixed["cmp"]["productivity_tph"]
    assert qaware["cmp"]["estimated_gain_pct"] > 0.0
