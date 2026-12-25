"""Stage V107: WT1 dust-suppression water cart drawdown & exact 0.0 m3 Site Water Balance ledger closure."""
from __future__ import annotations

import pytest

from mine.config import load_config
from mine.water import export_water_balance_csv
from mine.world import World
from mine import tools


def test_v107_wt1_dust_suppression_draws_pond_and_makeup_with_exact_water_closure():
    w = World(load_config())
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    # Pre-fill the scenario's Contact Pond to confirm WT1 prioritizes site contact-water reuse
    contact_ponds = [p for p in w.layout.water_ponds.values() if p.kind == "contact_pond"]
    assert contact_ponds, "Expected copper_flotation scenario to include a Contact Pond"
    pond = contact_ponds[0]
    start_vol = pond.volume_m3 + 50.0
    pond.volume_m3 = start_vol
    w.sim.water.rainfall_m3 += 50.0  # keep ledger balanced before advancing

    # Run 2 days under dry weather -> WT1 sprays haul roads, draws down contact pond + make-up, 0.0 m3 closure error
    assert tools.set_climate(w, rainfall_mm_day=0.0, evaporation_mm_day=2.0, zero_discharge=True)["ok"]
    w.advance(48 * 3600.0)

    wb = w.sim.water_balance()
    assert wb["dust_suppression_m3"] > 20.0, f"Expected active WT1 dust suppression > 20 m3, got {wb['dust_suppression_m3']}"
    assert wb["evaporation_m3"] >= wb["dust_suppression_m3"] - 1e-6
    assert abs(wb["water_balance_error_m3"]) < 1e-6, f"Water balance failed to close: {wb['water_balance_error_m3']}"
    assert wb["inflows_m3"] - wb["outflows_m3"] == pytest.approx(wb["storage_m3"], abs=1e-6)
    assert pond.volume_m3 < start_vol, "WT1 should prioritize reusing site Contact Pond water"

    # Water Network Diagram & CSV export both report WT1 dust suppression link/row cleanly
    net = w.sim.water_network_state()
    dust_links = [lk for lk in net["links"] if lk["id"] == "dust"]
    assert len(dust_links) == 1 and dust_links[0]["cumulative_m3"] > 20.0
    assert dust_links[0]["flow_m3_day"] > 0.0
    csv_txt = export_water_balance_csv(w.sim)
    assert "dust_suppression_m3" in csv_txt

    # Heavy rain (>= 10 mm/day) suspends WT1 dust spraying automatically while maintaining 0.0 m3 closure
    dust_before_rain = wb["dust_suppression_m3"]
    assert tools.set_climate(w, rainfall_mm_day=25.0, evaporation_mm_day=1.0, zero_discharge=True)["ok"]
    w.advance(24 * 3600.0)
    wb_rain = w.sim.water_balance()
    assert wb_rain["dust_suppression_m3"] == pytest.approx(dust_before_rain, abs=1e-6)
    assert abs(wb_rain["water_balance_error_m3"]) < 1e-6
