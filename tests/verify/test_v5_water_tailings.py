"""Stage V5 — Water & Tailings Verification: per-step closed water balance, TSF capacity hand-calc & seasonal hydrology."""
from __future__ import annotations

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.terrain import Terrain
from mine.trace import SimTracer
from mine.water import TailingsFacility, seasonal_rates_at_day, storm_depth_mm_in_interval
from mine.world import World


def test_v5_site_water_and_tailings_solids_balance_closes_every_step(tmp_path):
    """Verify full site water & tailings solids balance closes to < 1e-4 at EVERY 4-hour step through a 100-yr storm."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    assert tools.set_climate_profile(w, profile="monsoon_tropical")["ok"]

    tracer = SimTracer("V5_water_tailings", scenario="copper_flotation_monsoon")

    for step_idx in range(18):  # 72 hours in 4-hour steps
        if step_idx == 6:
            # Fire real 1-in-100-yr 120 mm / 24 h design storm mid-run
            assert tools.trigger_storm_event(w, depth_mm=120.0, duration_hours=24.0)["ok"]
        w.advance(4 * 3600.0)
        sim = w.sim
        wb = sim.water_balance()

        # 1. Closed site-wide water balance at EVERY step
        inflows = wb["makeup_m3"] + wb["rainfall_m3"] + wb["groundwater_m3"] + wb["runoff_in_m3"]
        outflows = wb["evaporation_m3"] + wb["seepage_m3"] + wb["entrained_m3"] + wb["river_discharge_m3"]
        storage = wb["pit_water_m3"] + wb["tsf_pond_m3"] + wb["water_ponds_m3"]
        assert (inflows - outflows - storage) == pytest.approx(0.0, abs=1e-3)
        assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)

        # 2. Closed tailings solids balance at EVERY step
        assert wb["solids_balance_error_t"] == pytest.approx(0.0, abs=1e-4)
        tsf_solids = sum(t.solids_t for t in sim.mine_layout.tsfs.values())
        assert tsf_solids == pytest.approx(sim.tailings_solids_t, abs=1e-3)

        # 3. Non-negative storage everywhere
        assert wb["pit_water_m3"] >= -1e-9
        assert wb["tsf_pond_m3"] >= -1e-9
        assert wb["water_ponds_m3"] >= -1e-9
        for tsf in sim.mine_layout.tsfs.values():
            assert tsf.freeboard_m >= -1e-6

        tracer.record_sim(sim, storm_active=bool(sim.active_storm is not None))

    assert tracer.max_abs("water_balance_error_m3") < 1e-4
    assert tracer.max_abs("solids_balance_error_t") < 1e-4
    assert tracer.write_json(tmp_path / "v5_water_trace.json").exists()
    assert tracer.write_csv(tmp_path / "v5_water_trace.csv").exists()


def test_v5_tsf_capacity_beach_volume_and_freeboard_vs_hand_calculation():
    """Independent hand calculation of TSF settled beach rise, pond depth, freeboard & remaining capacity."""
    t = Terrain(300.0, 300.0, 1.0, 100.0)
    tsf = TailingsFacility(t, x=50.0, y=50.0, width=100.0, length=80.0, dam_height_m=15.0, min_freeboard_m=2.0)
    # Area = 8,000 m2; crest = 115.0 m; initial freeboard = 15.0 m
    assert tsf.area_m2 == pytest.approx(8000.0, abs=1e-6)
    assert tsf.freeboard_m == pytest.approx(15.0, abs=1e-6)

    # Deposit exact 14,000 t tailings at 1.40 t/m3 dry settled density -> 10,000 m3 beach -> +1.25 m rise
    vol = tsf.deposit_solids(14000.0, dry_density_t_m3=1.40)
    assert vol == pytest.approx(10000.0, abs=1e-6)
    assert tsf.beach_height_m == pytest.approx(1.25, abs=1e-6)
    assert tsf.beach_elevation_m == pytest.approx(101.25, abs=1e-6)

    # Add exact 4,000 m3 supernatant pond -> +0.50 m pond depth -> pond elev 101.75 m -> freeboard 13.25 m
    tsf.pond_volume_m3 = 4000.0
    assert tsf.pond_depth_m == pytest.approx(0.50, abs=1e-6)
    assert tsf.pond_elevation_m == pytest.approx(101.75, abs=1e-6)
    assert tsf.freeboard_m == pytest.approx(13.25, abs=1e-6)

    # Max pond volume below min_freeboard (crest 115 - 2 - beach 101.25 = 11.75 m) * 8,000 = 94,000 m3
    assert tsf.max_pond_volume_m3 == pytest.approx(94000.0, abs=1e-4)


def test_v5_seasonal_hydrology_profiles_and_storm_hyetograph_hand_calculation():
    """Verify triangular storm integral == exact 120.0 mm and all 3 seasonal climate profiles close water balance."""
    storm = {"label": "100-yr", "start_s": 0.0, "duration_s": 86400.0, "depth_mm": 120.0}
    for dt in (300.0, 1800.0, 3600.0):
        total_mm = sum(storm_depth_mm_in_interval(storm, t, t + dt) for t in range(0, 86400, int(dt)))
        assert total_mm == pytest.approx(120.0, abs=1e-9)

    # Compare seasonal rainfall/evap ratios across Arid vs Monsoon profiles
    r_arid, e_arid = seasonal_rates_at_day(195.0, "arid_desert", 2.5, 4.5)
    r_mon, e_mon = seasonal_rates_at_day(195.0, "monsoon_tropical", 2.5, 4.5)
    assert e_arid > r_arid * 5.0
    assert r_mon > r_arid * 5.0

    # Verify arid_desert & temperate_seasonal close water balance to < 1e-4 m3
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    for prof in ("arid_desert", "temperate_seasonal"):
        w = World(cfg)
        assert tools.load_scenario(w, scenario_id="gold_heap_leach")["ok"]
        assert tools.set_climate_profile(w, profile=prof)["ok"]
        w.advance(2 * 86400.0)
        assert w.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)
