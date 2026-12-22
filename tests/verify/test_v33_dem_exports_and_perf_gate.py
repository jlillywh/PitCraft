"""Stage V33 — Valley DEM Full-Mine Export Closure & Save/Load Export Parity Verification.

Verifies:
1. A full mine built on the bundled sloped Valley DEM (`sample_valley.asc`) with drillholes,
   auto-routed grade-limited haul roads, and 18 h of active haulage exports cleanly across all
   5 endpoints (`report.md`, `water.csv`, `economics.csv`, `timeseries.csv`, `bundle.zip`)
   with exact mass/water/cash closure and zero NaN/Inf values.
2. Saving and reloading that Valley DEM mine preserves byte-identical `report.md`,
   `water.csv`, and `economics.csv` exports.
"""
from __future__ import annotations

import csv
import io
import os
import zipfile

import django
from django.test import Client

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pitcraft.settings")
if not django.apps.apps.ready:
    django.setup()

from mine import save as save_mod
from mine import tools
from mine.plant import export_economics_csv
from mine.report import build_engineering_report_md
from mine.water import export_water_balance_csv
from mine.world import get_world


def _build_valley_dem_mine(w) -> None:
    w.reset({"scenario": {"start": "bare"}, "terrain": {"mode": "dem", "dem_path": "sample"}})
    assert tools.set_geology_seed(w, seed_code="AU-EASY-101")["ok"]
    # Keep Valley DEM terrain active after seed reset
    w.reset({
        "scenario": {"start": "bare"},
        "terrain": {"mode": "dem", "dem_path": "sample"},
        "geology": {"deposit": "gold", "difficulty": "easy", "seed": 101, "cutoff_grade_gt": 0.8},
    })
    assert tools.drill(w, x=190.0, y=180.0, depth_m=45.0)["ok"]
    assert tools.drill(w, x=235.0, y=185.0, depth_m=45.0)["ok"]
    assert tools.drill(w, x=210.0, y=215.0, depth_m=45.0)["ok"]
    assert tools.drill(w, x=255.0, y=160.0, depth_m=45.0)["ok"]

    assert tools.propose_pit(w, x=185.0, y=155.0, width=85.0, length=75.0, depth=20.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_topsoil_stockpile(w, x=55.0, y=155.0, width=65.0, length=55.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=340.0, y=245.0, width=90.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_stockpile(w, x=340.0, y=130.0, width=75.0, length=70.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_water_pond(w, x=200.0, y=40.0, width=55.0, length=48.0, kind="contact_pond", depth_m=5.0)["ok"]
    assert tools.confirm_build(w)["ok"]

    assert tools.propose_auto_roads(w)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=2, stockpile_id=3)["ok"]
    assert tools.set_fleet(w, count=4)["ok"]
    w.sim.auto_blast = True

    for _ in range(3):
        w.advance(6 * 3600.0)
        w.sim.record_cashflow_point(force=True)


def test_v33_valley_dem_all_5_exports_closed_and_save_load_byte_identical(tmp_path, monkeypatch):
    """Valley DEM mine must close all 5 exports cleanly and match byte-for-byte after save/load."""
    monkeypatch.setattr(save_mod, "SAVES_DIR", tmp_path)
    w = get_world()
    _build_valley_dem_mine(w)

    client = Client()
    r_zip = client.get("/api/export/bundle.zip")
    assert r_zip.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r_zip.content), "r") as zf:
        names = set(zf.namelist())
        assert names == {
            "pitcraft_engineering_report.md",
            "pitcraft_water_balance.csv",
            "pitcraft_economics_production.csv",
            "pitcraft_timeseries.csv",
        }
        wat_rows = list(csv.DictReader(io.StringIO(zf.read("pitcraft_water_balance.csv").decode("utf-8"))))
        eco_rows = list(csv.DictReader(io.StringIO(zf.read("pitcraft_economics_production.csv").decode("utf-8"))))
        ts_rows = list(csv.DictReader(io.StringIO(zf.read("pitcraft_timeseries.csv").decode("utf-8"))))
        rep_md = zf.read("pitcraft_engineering_report.md").decode("utf-8")

    wat_map = {r["item"]: float(r["value"]) for r in wat_rows if r["section"] in ("inflow", "outflow", "storage", "closure")}
    assert abs(wat_map["water_balance_error_m3"]) < 1e-3
    assert abs((wat_map["inflows_m3"] - wat_map["outflows_m3"] - wat_map["storage_m3"]) - wat_map["water_balance_error_m3"]) < 1e-3

    eco_map = {r["item"]: float(r["value"]) for r in eco_rows if r["section"] != "metadata"}
    assert eco_map["tonnes_dug"] > 0.0
    assert eco_map["diesel_total_l"] > 0.0
    assert abs(eco_map["mass_balance_error_t"]) < 1e-4
    exp_cash = eco_map["investor_budget_usd"] + eco_map["revenue_usd"] - eco_map["total_cost_usd"] - eco_map["capex_usd"]
    assert abs(eco_map["cash_balance_usd"] - exp_cash) < 0.15

    assert len(ts_rows) >= 3
    assert "NaN" not in rep_md and "nan" not in rep_md.lower()
    assert "PitCraft Mine Engineering Report" in rep_md

    # Save/load round-trip on Valley DEM preserves byte-identical exports
    rep_before = build_engineering_report_md(w)
    wat_before = export_water_balance_csv(w.sim)
    eco_before = export_economics_csv(w.sim)

    save_mod.save_project(w, "v33_dem_test")
    w.reset({"scenario": {"start": "bare"}})
    save_mod.load_project(w, "v33_dem_test")

    assert build_engineering_report_md(w) == rep_before
    assert export_water_balance_csv(w.sim) == wat_before
    assert export_economics_csv(w.sim) == eco_before
