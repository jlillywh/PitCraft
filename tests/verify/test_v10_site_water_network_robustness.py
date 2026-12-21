"""Stage V10 — Physical TSF Wet-Pool vs. Beach Evaporation & Multi-Year Interconnected Site Water Network Robustness.

Verifies:
  1. Wet-pool vs. moist-beach TSF evaporation law against independent hand calculations
     (dry TSF = 0, shallow 25%-vol pool = 62.5% pan area, full pool = 100% pan area).
  2. Multi-year (5-year = 1,825-day) full interconnected site water network robustness
     (Pit Sump + Dewatering + Contact Pond w/ setpoint + Evap Pond + Water Pipe +
      Diversion Channel + Drainage Channel + TSF + PAF/ARD Lime Neutralization).
  3. Independent hand calculation of Diversion Channel runoff reduction (50%) and
     multi-day PAF/ARD acidity & hydrated lime stoichiometry.
"""
from __future__ import annotations

import math

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.terrain import Terrain
from mine.trace import SimTracer
from mine.water import TailingsFacility
from mine.world import World
from tests.verify.tsf_reference_model import ReferenceTSFState


def test_v10_tsf_wet_pool_vs_beach_evaporation_matches_hand_calculation():
    """Verify conical wet-pool + moist-beach TSF evaporation area vs. independent hand calculations."""
    t = Terrain(300.0, 300.0, 1.0, 100.0)
    tsf = TailingsFacility(t, x=50.0, y=50.0, width=100.0, length=80.0, dam_height_m=15.0)
    area = 8000.0
    full_vol = area * 1.6  # 12,800 m3

    # 1. Dry TSF -> 0% wet pool, 0 m2 effective evap area
    tsf.pond_volume_m3 = 0.0
    assert tsf.wet_pool_fraction(1.6) == 0.0
    assert tsf.effective_evap_area_m2(0.25, 1.6) == 0.0

    # 2. Quarter-full reference pond (3,200 m3) -> wet_frac = sqrt(0.25) = 0.50
    #    Effective evap area = 8,000 * (0.50 * 1.0 + 0.50 * 0.25) = 5,000.0 m2 (62.5% of full pan!)
    tsf.pond_volume_m3 = 0.25 * full_vol
    assert tsf.wet_pool_fraction(1.6) == pytest.approx(0.50, abs=1e-9)
    assert tsf.effective_evap_area_m2(0.25, 1.6) == pytest.approx(5000.0, abs=1e-6)

    # 3. Full pool (>= 12,800 m3) -> 100% wet pool -> full 8,000 m2 pan area
    tsf.pond_volume_m3 = full_vol
    assert tsf.wet_pool_fraction(1.6) == pytest.approx(1.0, abs=1e-9)
    assert tsf.effective_evap_area_m2(0.25, 1.6) == pytest.approx(area, abs=1e-6)

    # 4. Live single-day check with 0 rain, 10 mm/day pan evap, 0 seepage on quarter-full pond:
    #    Expected evap = 0.010 m * 5,000 m2 = 50.0 m3 (vs old naive full-basin 80.0 m3!)
    cfg = merged(
        load_config(),
        {
            "scenario": {"start": "bare"},
            "water": {
                "rainfall_mm_day": 0.0,
                "evaporation_mm_day": 10.0,
                "tsf_seepage_m3_day": 0.0,
                "tsf_beach_evap_factor": 0.25,
                "tsf_full_pool_depth_m": 1.6,
                "step_s": 86400.0,
            },
        },
    )
    w = World(cfg)
    assert tools.propose_tsf(w, x=50.0, y=50.0, width=100.0, length=80.0, dam_height_m=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    tsf_live = w.sim.mine_layout.tsfs[1]
    tsf_live.pond_volume_m3 = 0.25 * full_vol
    w.sim.water.makeup_m3 += 0.25 * full_vol
    # Single-step exact check (1.0 day step -> exact 50.0 m3 vs naive 80.0 m3 full-basin pan!)
    w.sim.run_for(86400.0)
    assert tsf_live.flux["evap_out_m3"] == pytest.approx(50.0, abs=1e-6)
    assert w.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)


def test_v10_five_year_interconnected_site_water_network_robustness(tmp_path):
    """5-year (1,825-day) full site-wide water network stress: pit + contact pond setpoint + evap pond + pipes + channels + TSF."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}, "water": {"step_s": 21600.0}, "plant": {"step_s": 21600.0}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]

    # Add dedicated Evaporation Pond in free SW corner + Pressurized Transfer Pipe from Contact Pond -> Evap Pond + Diversion Channel
    assert tools.propose_water_pond(w, x=15, y=15, width=50, length=45, kind="evap_pond", depth_m=5.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    evap_pond_id = max(w.sim.mine_layout.water_ponds.keys())
    contact_pond_id = min(w.sim.mine_layout.water_ponds.keys())
    cp = w.sim.mine_layout.water_ponds[contact_pond_id]
    ep = w.sim.mine_layout.water_ponds[evap_pond_id]
    assert tools.propose_water_pipe(
        w,
        points=[[cp.rect[0] + cp.rect[2] / 2, cp.rect[1] + cp.rect[3] / 2], [ep.rect[0] + ep.rect[2] / 2, ep.rect[1] + ep.rect[3] / 2]],
        capacity_m3_day=3000.0,
    )["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_channel(w, kind="diversion", points=[[20, 380], [460, 380]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.set_water_setpoint(w, target_type="pond", target_id=contact_pond_id, target_depth_m=2.0)["ok"]
    assert tools.set_climate_profile(w, profile="monsoon_tropical")["ok"]

    w.sim.auto_blast = False  # isolate 5-year interconnected water network from pit truck loop
    tsf = w.sim.mine_layout.tsfs[1]
    ref = ReferenceTSFState(
        area_m2=tsf.area_m2,
        base_elevation_m=tsf.base_elevation_m,
        dam_height_m=tsf.dam_height_m,
        min_freeboard_m=tsf.min_freeboard_m,
        dry_density_t_m3=w.sim.tsf_dry_density,
        solids_sg_t_m3=w.sim.density,
        slurry_solids_pct=w.sim.slurry_solids_pct,
        solids_t=tsf.solids_t,
        beach_volume_m3=tsf.beach_volume_m3,
        pond_volume_m3=tsf.pond_volume_m3,
    )
    prev_flux = dict(tsf.flux)
    tracer = SimTracer("V10_site_water_network", scenario="copper_5yr_full_network")

    # 5 years in 30-day steps (61 steps = 1,830 days)
    for step_i in range(61):
        # Continuous 40 t/day tailings stream + proactive raise before 3 m freeboard
        solids_step = 40.0 * 30.0
        if tsf.freeboard_m < 3.0 and tsf.dam_height_m <= 36.0:
            tsf.raise_embankment(3.0, staged=False)
        w.sim.tailings_solids_t += solids_step
        w.sim._on_tailings_generated(solids_step, 30.0 * 86400.0, tsf_id=1)

        if step_i == 20:
            assert tools.trigger_storm_event(w, depth_mm=120.0, duration_hours=24.0)["ok"]
        if step_i == 36:
            assert tools.set_climate_profile(w, profile="arid_desert")["ok"]
        if step_i == 48:
            assert tools.set_climate_profile(w, profile="monsoon_tropical")["ok"]

        w.advance(30.0 * 86400.0)
        wb = w.sim.water_balance()

        # Zero-discharge site conservation invariants at EVERY step
        assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-3)
        assert wb["solids_balance_error_t"] == pytest.approx(0.0, abs=1e-3)
        assert wb["river_discharge_m3"] == pytest.approx(0.0, abs=1e-6)
        assert math.isfinite(tsf.pond_volume_m3) and tsf.pond_volume_m3 >= 0.0
        assert math.isfinite(cp.volume_m3) and cp.volume_m3 >= 0.0
        assert math.isfinite(ep.volume_m3) and ep.volume_m3 >= 0.0

        # Reconcile TSF against independent reference model using per-TSF flux ledger
        df = {k: tsf.flux[k] - prev_flux[k] for k in tsf.flux}
        rec = ref.step(
            d_solids_t=solids_step,
            d_slurry_water_in_m3=df["slurry_water_in_m3"],
            d_rain_in_m3=df["rain_in_m3"],
            d_runoff_in_m3=df["runoff_in_m3"],
            d_dewater_in_m3=df["dewater_in_m3"],
            d_transfer_in_m3=df["transfer_in_m3"],
            d_entrained_out_m3=df["entrained_out_m3"],
            d_evap_out_m3=df["evap_out_m3"],
            d_seepage_out_m3=df["seepage_out_m3"],
            d_reclaim_out_m3=df["reclaim_out_m3"],
            d_transfer_out_m3=df["transfer_out_m3"],
            d_overflow_out_m3=df["overflow_out_m3"],
            d_discharge_out_m3=df["discharge_out_m3"],
            dam_height_m=tsf.dam_height_m,
        )
        assert abs(tsf.solids_t - ref.solids_t) < 1e-3
        assert abs(tsf.pond_volume_m3 - ref.pond_volume_m3) < 1e-2
        assert abs(tsf.freeboard_m - ref.freeboard_m) < 1e-4
        prev_flux = dict(tsf.flux)
        tracer.record_sim(w.sim, cp_vol_m3=round(cp.volume_m3, 1), ep_vol_m3=round(ep.volume_m3, 1), tsf_wet_pct=round(tsf.wet_pool_fraction() * 100.0, 1))

    assert wb["diverted_runoff_m3"] > 0.0
    assert tracer.max_abs("water_balance_error_m3") < 1e-3
    assert tracer.write_csv(tmp_path / "v10_5yr_network.csv").exists()


def test_v10_diversion_channel_reduction_and_ard_lime_stoichiometry_hand_calc():
    """Independent hand calculation of 50% diversion channel runoff cut & PAF/ARD hydrated lime dosing."""
    cfg = merged(
        load_config(),
        {
            "scenario": {"start": "bare"},
            "water": {"rainfall_mm_day": 10.0, "evaporation_mm_day": 0.0, "step_s": 3600.0},
        },
    )
    # 1. Diversion channel: 100x80 m waste pad (8,000 m2), runoff_coeff=0.45, rain=10 mm/d for 2 days
    #    Gross runoff = 8,000 * 0.010 * 0.45 * 2 = 72.0 m3 -> 50% diverted (36.0 m3) + 50% site runoff (36.0 m3)
    w = World(cfg)
    assert tools.propose_dump(w, x=100, y=100, width=100, length=80, lift_height=10)["ok"] and tools.confirm_build(w)["ok"]
    assert tools.propose_channel(w, kind="diversion", points=[[20, 350], [450, 350]])["ok"] and tools.confirm_build(w)["ok"]
    w.advance(2 * 86400.0)
    wb = w.sim.water_balance()
    assert wb["diverted_runoff_m3"] == pytest.approx(36.0, abs=1e-4)
    assert wb["runoff_in_m3"] == pytest.approx(36.0, abs=1e-4)
    assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)

    # 2. PAF/ARD lime stoichiometry hand calc:
    #    10,000 t segregated PAF (cover eff 0.90) + 2,000 t unsegregated PAF for 5 days at rain 2.5 mm/d (rain_factor=1.0)
    #    ard_rate = 0.004 kg/t/d, lime_stoich = 0.74
    #    Hand acid = (2,000 * 1.0 + 10,000 * 0.10) * 0.004 * 5.0 = 3,000 * 0.02 = 60.0 kg CaCO3 eq
    #    Hand lime = 60.0 * 0.74 = 44.4 kg Ca(OH)2
    cfg_ard = merged(
        load_config(),
        {"scenario": {"start": "bare"}, "water": {"rainfall_mm_day": 2.5, "evaporation_mm_day": 0.0, "step_s": 3600.0}},
    )
    w_ard = World(cfg_ard)
    assert tools.propose_dump(w_ard, x=100, y=100, width=60, length=60, lift_height=10)["ok"] and tools.confirm_build(w_ard)["ok"]
    w_ard.sim.water.paf_waste_unsegregated_t = 2000.0
    w_ard.sim.water.paf_waste_segregated_t = 10000.0
    w_ard.sim.ard_treatment_on = True
    w_ard.advance(5 * 86400.0)
    wb_ard = w_ard.sim.water_balance()
    assert wb_ard["ard_acidity_kg"] == pytest.approx(60.0, abs=1e-3)
    assert wb_ard["ard_neutralized_kg"] == pytest.approx(60.0, abs=1e-3)
    assert wb_ard["lime_consumed_kg"] == pytest.approx(44.4, abs=1e-3)
