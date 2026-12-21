"""Tests for Phase 13D: Grade-Limited Real DEM Haulage, Road/Pipe Rerouting & Hardened DEM Upload."""
from __future__ import annotations

import io
import os

import django
import numpy as np
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pitcraft.settings")
django.setup()

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client

from mine import tools
from mine.config import load_config, merged
from mine.route import Route
from mine.terrain import Terrain
from mine.world import World


def test_flat_vs_sloped_dem_rimpull_travel_time_and_exact_balances():
    # 1. Flat terrain: travel_profile equals exact length / v_base (0% grade penalty)
    t_flat = Terrain(200.0, 200.0, 1.0, 100.0)
    r = Route([[20.0, 100.0], [180.0, 100.0]])
    p_flat = r.travel_profile(t_flat, v_base=20.0 / 3.6, k_up=10.0, k_dn=4.0)
    assert p_flat["grade_penalty_pct"] == 0.0
    assert p_flat["max_grade_pct"] == 0.0
    assert p_flat["travel_time_s"] == pytest.approx(r.length / (20.0 / 3.6), rel=1e-9)

    # 2. Constant +10% uphill slope: loaded speed halves (20 -> 10 km/h => 100% penalty)
    xs = (np.arange(200, dtype=np.float64) + 0.5)
    t_slope = Terrain(200.0, 200.0, 1.0, 100.0)
    t_slope.heights = np.tile(100.0 + 0.10 * xs, (200, 1))
    t_slope.original = t_slope.heights.copy()
    p_up = r.travel_profile(t_slope, v_base=20.0 / 3.6, k_up=10.0, k_dn=4.0, reverse=False)
    assert p_up["max_grade_pct"] == pytest.approx(10.0, abs=0.2)
    assert p_up["grade_penalty_pct"] == pytest.approx(100.0, abs=2.0)
    assert p_up["travel_time_s"] == pytest.approx(2.0 * p_flat["travel_time_s"], rel=0.02)

    # 3. Full MineSim on bundled real valley DEM ('sample') runs with grade penalty > 0 & 0.0 balances
    cfg = merged(load_config(), {"scenario": {"start": "bare"}, "terrain": {"mode": "dem", "dem_path": "sample"}})
    w = World(cfg)
    assert tools.propose_pit(w, x=150.0, y=150.0, width=70.0, length=60.0, depth=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=320.0, y=220.0, width=80.0, length=70.0, lift_height=10.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, points=[[225.0, 180.0], [315.0, 250.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=1)["ok"]
    assert tools.set_fleet(w, 3)["ok"]
    w.sim.auto_blast = True
    w.advance(6 * 3600)

    st = w.sim.stats()
    assert st["max_route_grade_pct"] > 0.5
    assert st["haul_grade_penalty_pct"] > 0.0
    assert st["tonnes_dug"] > 0.0
    assert st["mass_balance_error_t"] == pytest.approx(0.0, abs=1e-5)
    assert st["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)

    # 4. Reroute haul road + water pipe through Blueprint flow (staged -> approved -> built)
    rr = tools.reroute_haul_road(w, road_id=1, points=[[225.0, 180.0], [270.0, 200.0], [315.0, 250.0]])
    assert rr["ok"] and rr["staged"] is True, rr
    assert tools.propose_water_pond(w, x=240.0, y=60.0, width=40.0, length=40.0, kind="contact_pond")["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_water_pipe(w, points=[[185.0, 150.0], [250.0, 100.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    old_pipe_pts = list(w.layout.water_pipes[1]["points"])
    rp = tools.reroute_water_pipe(w, pipe_id=1, points=[[185.0, 150.0], [220.0, 125.0], [250.0, 100.0]])
    assert rp["ok"] and rp["staged"] is True, rp
    assert w.layout.water_pipes[1]["points"] == old_pipe_pts, "Pipe mutated before Blueprint approval!"

    assert tools.approve_blueprint(w, start_sim=False)["ok"]
    w.advance(24 * 3600)
    assert len(w.layout.water_pipes[1]["points"]) == 3
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert w.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)


def test_dem_upload_validates_magic_bytes_extension_and_loads_asc_and_npy():
    client = Client()

    # Valid Esri ASCII Grid (.asc)
    asc_body = (
        "ncols 4\nnrows 4\nxllcorner 0\nyllcorner 0\ncellsize 50\nnodata_value -9999\n"
        "100 105 110 115\n102 107 112 118\n104 109 114 120\n106 111 116 122\n"
    ).encode("utf-8")
    r_asc = client.post("/api/dem/upload", {"file": SimpleUploadedFile("valley.asc", asc_body)})
    assert r_asc.status_code == 200, r_asc.content
    d_asc = r_asc.json()
    assert d_asc["ok"] is True
    assert d_asc["relief_m"] == pytest.approx(22.0, abs=0.5)

    # Valid NumPy (.npy)
    buf = io.BytesIO()
    np.save(buf, np.linspace(90.0, 130.0, 16, dtype=np.float64).reshape(4, 4))
    r_npy = client.post("/api/dem/upload", {"file": SimpleUploadedFile("ridge.npy", buf.getvalue())})
    assert r_npy.status_code == 200, r_npy.content
    assert r_npy.json()["ok"] is True

    # Reject spoofed magic bytes (.tif with plain text)
    r_bad_tif = client.post("/api/dem/upload", {"file": SimpleUploadedFile("fake.tif", b"NOT_A_TIFF_FILE")})
    assert r_bad_tif.status_code == 400

    # Reject disallowed extension
    r_bad_ext = client.post("/api/dem/upload", {"file": SimpleUploadedFile("evil.exe", b"MZ\x90\x00")})
    assert r_bad_ext.status_code == 400
