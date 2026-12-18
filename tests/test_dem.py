"""Tests for Phase 7 Task 1: real DEM loader (.asc, .npy, .npz, sample) and mining on hilly terrain."""
import base64
import json

import django
import numpy as np
import pytest

import mine.world as mw
from mine import dem, tools
from mine.commands import run_command
from mine.config import load_config, merged
from mine.world import World


def test_load_sample_valley_dem():
    grid = dem.load_dem("sample", 500, 400)
    assert grid.shape == (400, 500)
    assert np.all(np.isfinite(grid))
    assert grid.max() - grid.min() > 25.0  # genuine valley-to-ridge relief


def test_load_asc_with_nodata_and_npy(tmp_path):
    # Esri ASCII Grid (north-to-south): top row = 120, bottom row = 90, one nodata cell
    asc = tmp_path / "mini.asc"
    asc.write_text(
        "NCOLS 2\nNROWS 2\nXLLCORNER 0\nYLLCORNER 0\nCELLSIZE 10\nNODATA_VALUE -9999\n"
        "120.0 -9999\n"
        "90.0 100.0\n",
        encoding="utf-8",
    )
    g = dem.load_dem(str(asc), 2, 2)
    assert g.shape == (2, 2)
    # Row 0 (south) should be [90, 100]; row 1 (north) should be [120, median(90,100,120)=100]
    assert g[0, 0] == pytest.approx(90.0)
    assert g[0, 1] == pytest.approx(100.0)
    assert g[1, 0] == pytest.approx(120.0)
    assert g[1, 1] == pytest.approx(100.0)

    # NumPy .npy round-trip with resampling
    npy = tmp_path / "slope.npy"
    np.save(npy, np.array([[100.0, 110.0], [120.0, 130.0]], dtype=np.float64))
    g2 = dem.load_dem(str(npy), 5, 5)
    assert g2.shape == (5, 5)
    assert g2[0, 0] == pytest.approx(100.0)
    assert g2[-1, -1] == pytest.approx(130.0)
    assert g2[2, 2] == pytest.approx(115.0)


def test_mining_on_sample_dem_closes_all_balances():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}, "terrain": {"dem_path": "sample"}})
    w = World(cfg)
    assert w.sim.terrain.original.max() - w.sim.terrain.original.min() > 25.0

    # Drill, build pit, waste dump, stockpile, plant, TSF, roads, and mine 48 h on hilly terrain
    assert tools.drill(w, x=180.0, y=180.0, depth_m=50.0)["ok"]
    assert tools.propose_pit(w, cx=180.0, cy=180.0, width=80.0, length=80.0, depth=20.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=360.0, y=250.0, width=90.0, length=90.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_stockpile(w, x=360.0, y=70.0, width=80.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_plant(w, x=250.0, y=310.0, width=60.0, length=40.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_tsf(w, x=20.0, y=270.0, width=100.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, [[225.0, 180.0], [300.0, 180.0], [355.0, 295.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, [[300.0, 180.0], [355.0, 110.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, 1, 1, stockpile_id=2)["ok"]

    w.advance(48 * 3600.0)
    mb = w.sim.mass_balance()
    wb = w.sim.water_balance()
    assert mb["dug_t"] > 10000.0
    assert mb["error_t"] == pytest.approx(0.0, abs=1e-6)
    assert mb["ore_mass_error_t"] == pytest.approx(0.0, abs=1e-6)
    assert mb["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-6)
    assert mb["gold_balance_error_g"] == pytest.approx(0.0, abs=1e-6)
    assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)
    assert wb["solids_balance_error_t"] == pytest.approx(0.0, abs=1e-6)

    # Terrain volume change inside pit matches -removed_bank_m3 even on sloped ground!
    pit = w.layout.pits[1]
    assert w.sim.terrain.volume_change(pit.cells) == pytest.approx(-pit.removed_bank_m3, abs=0.05)


def test_dem_command_and_api_state_original_b64(monkeypatch):
    django.setup()
    from django.test import Client

    world = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    monkeypatch.setattr(mw, "_world", world)
    c = Client(enforce_csrf_checks=False)

    r = c.post("/api/command", json.dumps({"text": "dem sample"}), content_type="application/json").json()
    assert "loaded dem" in r["reply"].lower()
    assert r["reset"] is True

    state = c.get("/api/state").json()
    assert state["terrain"]["dem_path"] == "sample"
    orig = np.frombuffer(base64.b64decode(state["terrain"]["original_b64"]), dtype="<f4")
    assert float(orig.max() - orig.min()) > 25.0

    r_flat = c.post("/api/command", json.dumps({"text": "dem flat"}), content_type="application/json").json()
    assert "flat terrain" in r_flat["reply"].lower()
    assert r_flat["reset"] is True
    assert world.sim.terrain.original.max() == pytest.approx(100.0)
    assert world.sim.terrain.original.min() == pytest.approx(100.0)
