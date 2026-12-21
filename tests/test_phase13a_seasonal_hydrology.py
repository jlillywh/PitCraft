"""Tests for Phase 13A Seasonal Climate Time-Series, 1-in-100-yr Storm Surges & GoldSim-Style Water Balance Network."""
import pytest

from mine import save, tools
from mine.config import load_config, merged
from mine.water import seasonal_rates_at_day, storm_depth_mm_in_interval, storm_intensity_mm_day
from mine.world import World


def test_triangular_storm_hyetograph_exact_analytical_depth():
    storm = {"label": "100-yr 24-hr", "start_s": 3600.0, "duration_s": 86400.0, "depth_mm": 120.0}
    # Summing over fine 300 s steps, coarse 3600 s steps, or uneven partitions must equal 120.0 mm identically
    for dt in (300.0, 1800.0, 3600.0, 14400.0):
        total = 0.0
        t = 0.0
        while t < 93600.0:
            total += storm_depth_mm_in_interval(storm, t, t + dt)
            t += dt
        assert total == pytest.approx(120.0, abs=1e-9)

    # Peak intensity at midpoint (start + 12 h) equals 2 * 120 mm / 1 day = 240 mm/day
    assert storm_intensity_mm_day(storm, 3600.0 + 43200.0) == pytest.approx(240.0, abs=1e-9)
    assert storm_intensity_mm_day(storm, 3599.0) == pytest.approx(0.0, abs=1e-9)
    assert storm_intensity_mm_day(storm, 3600.0 + 86400.0) == pytest.approx(0.0, abs=1e-9)


def test_seasonal_climate_profiles_and_custom_curve_close_water_balance():
    # Verify monsoon tropical has strong dry vs wet seasonal contrast
    r_jan, e_jan = seasonal_rates_at_day(15.0, "monsoon_tropical", 2.5, 4.5)
    r_jul, e_jul = seasonal_rates_at_day(195.0, "monsoon_tropical", 2.5, 4.5)
    assert r_jul > r_jan * 10.0
    assert e_jan > e_jul

    # Run a mine with seasonal hydrology across dry -> wet season transition
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    r_prof = tools.set_climate_profile(w, profile="monsoon_tropical")
    assert r_prof["ok"], r_prof
    assert w.sim.climate_profile == "monsoon_tropical"

    # Advance 15 days -> exact 0.0 m3 water balance closure
    w.advance(15 * 86400)
    wb = w.sim.water_balance()
    assert wb["rainfall_m3"] > 0.0
    assert wb["evaporation_m3"] > 0.0
    assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)

    # Switch to a custom 12-month hydrology curve and verify validation + exact closure
    bad = tools.set_climate_profile(w, profile="custom", monthly_rain_mm_day=[1.0] * 6, monthly_evap_mm_day=[2.0] * 12)
    assert bad["ok"] is False

    custom_r = [5.0, 4.5, 3.0, 2.0, 1.0, 0.5, 0.5, 1.0, 2.0, 3.5, 4.5, 5.5]
    custom_e = [2.0, 2.5, 3.5, 4.5, 6.0, 7.5, 8.0, 7.0, 5.5, 4.0, 2.5, 2.0]
    ok_c = tools.set_climate_profile(w, profile="custom", monthly_rain_mm_day=custom_r, monthly_evap_mm_day=custom_e)
    assert ok_c["ok"], ok_c
    w.advance(5 * 86400)
    assert w.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)


def test_100yr_storm_surge_inflow_alert_and_exact_water_closure():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(24 * 3600)

    wb_before = w.sim.water_balance()
    rain_before = wb_before["rainfall_m3"]
    runoff_before = wb_before["runoff_in_m3"]

    # Trigger 1-in-100-year 24-hr design storm (120 mm)
    st_res = tools.trigger_storm_event(w, depth_mm=120.0, duration_hours=24.0)
    assert st_res["ok"], st_res
    assert st_res["peak_mm_day"] == pytest.approx(240.0, abs=1e-4)

    # Mid-storm (12 h in): storm alert active, high effective rainfall intensity, exact water closure
    w.advance(12 * 3600)
    alerts = w.sim.feedback_alerts()
    assert any(a["id"] == "storm_surge_active" for a in alerts)
    snap_mid = w.sim.snapshot()
    assert snap_mid["stats"]["storm_active"] is True
    assert snap_mid["water_network"]["climate"]["storm_active"] is True
    assert snap_mid["water_network"]["climate"]["eff_rain_mm_day"] > 100.0
    assert w.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)

    # Finish storm (+13 h -> 25 h elapsed): storm expires cleanly, huge rainfall & runoff surge recorded, 0.0 error
    w.advance(13 * 3600)
    wb_after = w.sim.water_balance()
    assert w.sim.active_storm is None
    assert wb_after["rainfall_m3"] - rain_before > 1500.0
    assert wb_after["runoff_in_m3"] - runoff_before > 500.0
    assert wb_after["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)
    assert wb_after["solids_balance_error_t"] == pytest.approx(0.0, abs=1e-4)
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)


def test_water_network_state_goldsim_nodes_links_and_save_roundtrip(tmp_path):
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    assert tools.set_climate_profile(w, profile="temperate_seasonal")["ok"]
    assert tools.trigger_storm_event(w, depth_mm=100.0, duration_hours=24.0, label="Test Storm")["ok"]
    w.advance(6 * 3600)

    wn = w.sim.water_network_state()
    wb = w.sim.water_balance()
    assert wn["climate"]["profile"] == "temperate_seasonal"
    assert wn["climate"]["storm_active"] is True
    assert len(wn["climate"]["monthly_rain"]) == 12
    assert len(wn["climate"]["monthly_evap"]) == 12

    node_kinds = {n["kind"] for n in wn["nodes"]}
    assert {"pit", "water_pond", "tsf", "plant"}.issubset(node_kinds)
    link_ids = {l["id"] for l in wn["links"]}
    assert {"rain", "runoff", "gw", "makeup", "slurry", "reclaim", "dewater", "evap", "seepage", "entrained", "river"}.issubset(link_ids)
    assert wn["totals"]["storage_m3"] == pytest.approx(wb["storage_m3"], abs=0.2)
    assert wn["totals"]["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)

    # Save/load roundtrip preserves seasonal profile & mid-storm state losslessly
    save.save_project(w, "p13a_hydro", tmp_path)
    w2 = World(cfg)
    save.load_project(w2, "p13a_hydro", tmp_path)
    assert w2.sim.climate_profile == "temperate_seasonal"
    assert w2.sim.active_storm is not None
    assert w2.sim.active_storm["label"] == "Test Storm"
    assert w2.sim.storm_events_triggered == 1
    w2.advance(20 * 3600)
    assert w2.sim.active_storm is None
    assert w2.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)
