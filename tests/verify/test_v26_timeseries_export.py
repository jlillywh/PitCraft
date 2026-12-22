"""Stage V26 — Mine-Life Time-Series CSV Export & Cashflow Reconciliation Verification.

Verifies:
1. `GET /api/export/timeseries.csv` returns HTTP 200, `text/csv`, monotonic timestamps,
   exact `day == t_h / 24`, non-decreasing production, and `project_cashflow == rev - opex - capex`
   at every recorded time-series point across a 48-hour active mine run.
2. Fresh Day-1 bare ground exports cleanly (`>= 1` row) and legacy `cashflow_history` entries
   missing optional production/TSF columns serialize without error.
"""
from __future__ import annotations

import csv
import io
import os

import django
from django.test import Client

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pitcraft.settings")
if not django.apps.apps.ready:
    django.setup()

from mine import tools
from mine.config import load_config
from mine.report import export_timeseries_csv
from mine.world import World, get_world


def test_v26_timeseries_csv_monotonicity_and_per_row_cashflow_closure():
    """Every row of /api/export/timeseries.csv must satisfy monotonic time/production and cashflow closure."""
    w = get_world()
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    for _ in range(8):
        w.advance(6 * 3600.0)
        w.sim.record_cashflow_point(force=True)

    client = Client()
    resp = client.get("/api/export/timeseries.csv")
    assert resp.status_code == 200
    assert "text/csv" in resp.headers.get("Content-Type", "")
    assert "pitcraft_timeseries.csv" in resp.headers.get("Content-Disposition", "")

    rows = list(csv.DictReader(io.StringIO(resp.content.decode("utf-8"))))
    assert len(rows) >= 8

    prev_t = -1.0
    prev_dug = -1.0
    for r in rows:
        t_h = float(r["t_h"])
        day = float(r["day"])
        rev = float(r["revenue_usd"])
        opex = float(r["opex_usd"])
        capex = float(r["capex_usd"])
        cf = float(r["project_cashflow_usd"])
        dug = float(r["tonnes_dug"])
        assert t_h >= prev_t - 1e-6
        assert abs(day - t_h / 24.0) < 1e-3
        assert dug >= prev_dug - 1e-6
        assert abs(cf - (rev - opex - capex)) <= 5.0
        if t_h > 0.0:
            assert r["min_tsf_freeboard_m"] != ""
            assert float(r["min_tsf_freeboard_m"]) > 0.0
        prev_t = t_h
        prev_dug = dug

    assert float(rows[-1]["tonnes_dug"]) > 0.0
    assert float(rows[-1]["ore_processed_t"]) > 0.0
    assert float(rows[-1]["min_tsf_freeboard_m"]) > 0.0


def test_v26_timeseries_csv_bare_ground_and_legacy_history_compatibility():
    """Fresh bare ground and legacy cashflow_history rows without optional fields export cleanly."""
    w = World(load_config())
    w.sim.cashflow_history = [{"t_h": 0.0, "cash": 25000000.0, "rev": 0.0, "opex": 0.0, "capex": 0.0, "cf": 0.0}]
    rows = list(csv.DictReader(io.StringIO(export_timeseries_csv(w.sim))))
    assert len(rows) == 1
    assert float(rows[0]["tonnes_dug"]) == 0.0
    assert rows[0]["min_tsf_freeboard_m"] == ""
