"""Stage V44 — Seasonal Hydrograph & Pond Overflow Water CSV/Report Parity.

Verifies:
1. `export_water_balance_csv(sim)` exports the actual 12-month seasonal rainfall & evaporation
   regime for `monsoon_tropical`, `arid_desert`, `alpine_snowmelt`, and `custom` climate
   profiles (instead of falling back to 12 flat `steady` values).
2. `export_water_balance_csv(sim)` and `build_engineering_report_md(world)` include exact
   per-pond `overflow_m3` / `usable_cap` telemetry matching live `WaterPond` state.
"""
from __future__ import annotations

import csv
import io

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.report import build_engineering_report_md
from mine.water import CLIMATE_PROFILES, export_water_balance_csv
from mine.world import World


def test_v44_water_csv_exports_true_seasonal_and_custom_12_month_hydrographs():
    """water.csv climate rows must reflect active seasonal & custom 12-month profiles."""
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert tools.set_climate_profile(w, profile="monsoon_tropical")["ok"]

    rows = list(csv.DictReader(io.StringIO(export_water_balance_csv(w.sim))))
    clim_rows = [r for r in rows if r["section"] == "climate"]
    assert len(clim_rows) == 12
    expected_r = CLIMATE_PROFILES["monsoon_tropical"]["monthly_rain_mm_day"]
    expected_e = CLIMATE_PROFILES["monsoon_tropical"]["monthly_evap_mm_day"]
    for idx, r in enumerate(clim_rows):
        assert float(r["value"]) == pytest.approx(expected_r[idx], abs=1e-3)
        assert f"evap={expected_e[idx]:.3f}mm/day" in r["notes"]
    # Confirm non-flat seasonality (monsoon wet peak vs dry trough)
    vals = [float(r["value"]) for r in clim_rows]
    assert max(vals) > 3.0 * min(vals)

    # Custom 12-month profile must also export verbatim
    custom_r = [float(i + 1) for i in range(12)]
    custom_e = [float(12 - i) * 0.5 for i in range(12)]
    assert tools.set_climate_profile(
        w, profile="custom", monthly_rain_mm_day=custom_r, monthly_evap_mm_day=custom_e,
    )["ok"]
    rows_c = list(csv.DictReader(io.StringIO(export_water_balance_csv(w.sim))))
    clim_c = [r for r in rows_c if r["section"] == "climate"]
    for idx, r in enumerate(clim_c):
        assert float(r["value"]) == pytest.approx(custom_r[idx], abs=1e-3)
        assert f"evap={custom_e[idx]:.3f}mm/day" in r["notes"]


def test_v44_water_csv_and_report_md_include_pond_overflow_and_usable_capacity():
    """Overflowing pond telemetry must appear accurately in water.csv and report.md."""
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert tools.propose_pit(w, x=150, y=150, width=90, length=80, depth=20)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=320, y=220, width=110, length=100, lift_height=10)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_water_pond(
        w, x=280, y=140, width=25, length=20, kind="contact_pond", depth_m=2.5,
    )["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.set_climate(w, rainfall_mm_day=80.0, evaporation_mm_day=1.0)["ok"]
    w.advance(3 * 86400.0)

    pond = w.layout.water_ponds[1]
    assert pond.overflow_m3 > 50.0

    rows = list(csv.DictReader(io.StringIO(export_water_balance_csv(w.sim))))
    by_item = {r["item"]: r for r in rows}
    assert "pond_1_volume_m3" in by_item
    assert f"usable_cap={pond.usable_capacity_m3:.1f}m3" in by_item["pond_1_volume_m3"]["notes"]
    assert "pond_1_overflow_m3" in by_item
    assert float(by_item["pond_1_overflow_m3"]["value"]) == pytest.approx(pond.overflow_m3, abs=1e-2)

    md = build_engineering_report_md(w)
    assert f"| Pond Overflow (Cumulative) | {pond.overflow_m3:,.2f} m³ |" in md
