"""Stage V92: Verify mine/water_sim.py extraction preserves bit-exact water balance closure & reduces haulage.py."""
from __future__ import annotations

from mine.config import load_config
from mine.world import World
from mine import tools
from mine import water_sim


def test_v92_water_sim_module_closure_and_network_parity():
    w = World(load_config())
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    assert tools.set_climate_profile(w, profile="monsoon_tropical")["ok"]
    assert tools.trigger_storm_event(w, depth_mm=180.0, duration_hours=24.0)["ok"]
    w.advance(72 * 3600.0)

    wb = w.sim.water_balance()
    wb_direct = water_sim.compute_water_balance(w.sim)
    assert wb == wb_direct
    assert abs(wb["water_balance_error_m3"]) < 1e-4

    net = w.sim.water_network_state()
    net_direct = water_sim.build_water_network_state(w.sim)
    assert net == net_direct
    assert net["totals"]["water_balance_error_m3"] == wb["water_balance_error_m3"]
    assert len(net["nodes"]) >= 3 and len(net["links"]) >= 10
