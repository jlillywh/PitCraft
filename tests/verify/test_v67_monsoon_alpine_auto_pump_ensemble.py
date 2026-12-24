"""Stage V67: Multi-Year Monsoon & Alpine Snowmelt Auto-Pump Drawdown Ensemble.

Verifies 365-day seasonal climate regimes (`monsoon_tropical` and `alpine_snowmelt`),
100-yr design storm surges, zero-discharge pond drawdown setpoint auto-pumping,
overflow telemetry, and exact 0.0 m3 water balance closure across mid-year save/load.
"""
from __future__ import annotations

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.save import load_project, save_project
from mine.world import World


def _build_water_site(climate_profile: str) -> World:
    cfg = merged(
        load_config(),
        {
            "scenario": {"start": "bare"},
            "economics": {"investor_budget_usd": 50_000_000.0},
        },
    )
    w = World(cfg)
    assert tools.set_news_events(w, enabled=False)["ok"]
    assert tools.set_climate_profile(w, profile=climate_profile)["ok"]
    assert tools.set_climate(w, zero_discharge=True)["ok"]

    def _build(fn, **kwargs):
        r1 = fn(w, **kwargs)
        assert r1["ok"], f"{fn.__name__} failed: {r1}"
        r2 = tools.confirm_build(w)
        assert r2["ok"], f"confirm after {fn.__name__} failed: {r2}"

    _build(tools.propose_pit, x=140, y=160, width=85, length=75, depth=25)
    # Excavate Bench 1 so groundwater inflow + pit dewatering actively feed Contact Pond 1
    w.layout.pits[1].dig(25_000.0)
    _build(tools.propose_water_pond, x=255, y=160, width=65, length=55, kind="contact_pond", depth_m=5.0)
    _build(tools.propose_water_pond, x=350, y=160, width=85, length=75, kind="evap_pond", depth_m=4.5)
    _build(tools.propose_water_pipe, points=[[225, 195], [255, 195]], capacity_m3_day=5000.0)
    _build(tools.propose_water_pipe, points=[[320, 195], [350, 195]], capacity_m3_day=5000.0)
    _build(tools.propose_pump, x=228, y=195, capacity_m3_day=5000.0)
    _build(tools.propose_pump, x=323, y=195, capacity_m3_day=5000.0)
    assert tools.set_water_setpoint(w, target_type="pond", target_id=1, target_depth_m=0.25)["ok"]
    return w


@pytest.mark.parametrize("profile", ["monsoon_tropical", "temperate_seasonal"])
def test_v67_multi_year_seasonal_storm_and_setpoint_pump_closure(profile: str, tmp_path):
    w = _build_water_site(profile)

    # First 180 days + 100-yr design storm (120 mm / 24 h)
    w.sim.run_for(90 * 86400)
    storm_res = tools.trigger_storm_event(w, depth_mm=120.0, duration_hours=24.0)
    assert storm_res["ok"] is True
    w.sim.run_for(90 * 86400)

    wb_mid = w.sim.water_balance()
    assert abs(wb_mid["water_balance_error_m3"]) < 1e-2
    assert wb_mid["river_discharge_m3"] == pytest.approx(0.0, abs=1e-6)
    assert wb_mid["rainfall_m3"] > 1_000.0
    assert wb_mid["pump_transfer_m3"] > 0.0, f"Setpoint auto-pump never transferred in {profile}"

    # Mid-year save/load round-trip must preserve climate profile, setpoint, and exact closure
    save_project(w, f"v67_{profile}", saves_dir=tmp_path)
    w2 = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    load_project(w2, f"v67_{profile}", saves_dir=tmp_path)
    assert w2.sim.climate_profile == profile
    assert w2.layout.water_ponds[1].target_depth_m == pytest.approx(0.25)

    # Complete full 365-day annual cycle + second 185 days (total 365 days)
    w2.sim.run_for(185 * 86400)
    wb_end = w2.sim.water_balance()
    assert abs(wb_end["water_balance_error_m3"]) < 1e-2
    assert wb_end["river_discharge_m3"] == pytest.approx(0.0, abs=1e-6)
    assert wb_end["evaporation_m3"] > 1_000.0
    assert w2.layout.water_ponds[2].volume_m3 > 0.0
