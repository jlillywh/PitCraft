"""Tests for 3D subsurface orebody modelling, IDW drillhole interpolation, HTTP API, and browser UI."""
import base64
import json
import shutil
import subprocess
from pathlib import Path

import django
import numpy as np
import pytest

import mine.world as mw
from mine import tools
from mine.config import load_config, merged
from mine.geology import DEPOSIT_PRESETS
from mine.subsurface import (
    build_orebody_payload,
    in_place_block_mask,
    interpolate_drillholes_idw,
)
from mine.world import World

ROOT = Path(__file__).resolve().parent.parent
APP_JS = ROOT / "web" / "static" / "web" / "js" / "app.js"
APP_CSS = ROOT / "web" / "static" / "web" / "css" / "app.css"


@pytest.fixture
def bare_client(monkeypatch):
    django.setup()
    from django.test import Client

    world = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    monkeypatch.setattr(mw, "_world", world)
    return Client(enforce_csrf_checks=False), world


def test_in_place_mask_carves_out_mined_pit():
    cfg = merged(load_config(), {"scenario": {"start": "demo"}})
    world = World(cfg)
    bm = world.sim.block_model

    before = in_place_block_mask(bm, world.sim.terrain)
    assert int((~before).sum()) == 0

    # Dig the entire Phase 1 demo pit (80x60x15 m = 16x12x3 = 576 blocks)
    world.sim.run_for(10 * 24 * 3600)
    assert world.sim.pit.complete

    after = in_place_block_mask(bm, world.sim.terrain)
    mined_count = int((~after).sum())
    assert mined_count == 16 * 12 * 3

    p_in_place = build_orebody_payload(world.sim, source="true", include_mined=False)
    p_all = build_orebody_payload(world.sim, source="true", include_mined=True)
    assert p_in_place["summary"]["mined_blocks"] == mined_count
    assert p_all["summary"]["in_place_blocks"] >= p_in_place["summary"]["in_place_blocks"]


def test_idw_interpolation_zero_leak_and_converges_near_drillholes():
    world = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    bm = world.sim.block_model

    # Before drilling: zero grade and zero support everywhere
    g0, d0, p0, sup0 = interpolate_drillholes_idw(bm, [])
    assert float(g0.max()) == 0.0
    assert int(sup0.sum()) == 0

    # Drill straight through Zone 1 centre
    z1 = bm.zones[0]
    res = tools.drill(world, x=z1.cx, y=z1.cy, depth_m=60.0)
    assert res["ok"] is True

    g1, d1, p1, sup1 = interpolate_drillholes_idw(bm, list(world.layout.drillholes.values()))
    assert int(sup1.sum()) > 0

    # Check interpolated grade at the zone centre closely tracks true sampled grade
    ix = min(max(int(z1.cx / bm.block_xy), 0), bm.nx - 1)
    jy = min(max(int(z1.cy / bm.block_xy), 0), bm.ny - 1)
    kz = min(max(int(z1.depth_m / bm.block_z), 0), bm.nz - 1)
    true_g = float(bm.grades_gt[kz, jy, ix])
    assert sup1[kz, jy, ix]
    assert g1[kz, jy, ix] == pytest.approx(true_g, rel=0.15)

    # Blocks far outside search radius remain unsupported & zero (no wild extrapolation)
    far_ix = bm.nx - 1 if ix < bm.nx // 2 else 0
    far_jy = bm.ny - 1 if jy < bm.ny // 2 else 0
    assert not sup1[kz, far_jy, far_ix]
    assert float(g1[kz, far_jy, far_ix]) == 0.0


@pytest.mark.parametrize("deposit", list(DEPOSIT_PRESETS.keys()))
def test_orebody_payload_shapes_and_grade_tonnage_monotonicity(deposit):
    cfg = merged(load_config(), {"scenario": {"start": "bare"}, "geology": {"deposit": deposit}})
    world = World(cfg)
    co = float(DEPOSIT_PRESETS[deposit]["default_cutoff"])

    p_low = build_orebody_payload(world.sim, source="true", cutoff=co)
    p_high = build_orebody_payload(world.sim, source="true", cutoff=co * 1.2)

    n = p_low["nx"] * p_low["ny"] * p_low["nz"]
    grades = np.frombuffer(base64.b64decode(p_low["grade_b64"]), dtype="<f4")
    domains = np.frombuffer(base64.b64decode(p_low["domain_b64"]), dtype=np.uint8)
    flags = np.frombuffer(base64.b64decode(p_low["flags_b64"]), dtype=np.uint8)
    assert grades.size == n
    assert domains.size == n
    assert flags.size == n

    assert p_low["summary"]["in_place_blocks"] > 0
    assert p_low["summary"]["in_place_tonnes"] > 0.0
    assert p_low["summary"]["in_place_metal"] > 0.0

    # Higher cutoff -> fewer or equal tonnes, higher or equal average grade
    assert p_high["summary"]["in_place_tonnes"] <= p_low["summary"]["in_place_tonnes"]
    if p_high["summary"]["in_place_blocks"] > 0:
        assert p_high["summary"]["in_place_avg_grade"] >= p_low["summary"]["in_place_avg_grade"]


def test_http_api_orebody_and_state_secrecy(bare_client):
    c, world = bare_client

    # /api/state still never leaks hidden block model
    st = c.get("/api/state").json()
    assert "block_model" not in st
    assert "grades_gt" not in st
    assert "zones" not in st

    # Default /api/orebody is drill-first and gated until min_holes_for_3d (4) holes exist
    r_def = c.get("/api/orebody")
    assert r_def.status_code == 200
    d0 = r_def.json()
    assert d0["source"] == "drilled"
    assert d0["min_holes_for_3d"] == 4
    assert d0["ready"] is False
    assert d0["holes_needed"] == 4
    assert d0["resource_class"] == "Insufficient data"
    assert d0["summary"]["in_place_blocks"] == 0

    # Drilling 1..3 holes keeps the 3D model gated (teaches why sufficient drilling is needed)
    z1 = world.sim.block_model.zones[0]
    for dx, dy in [(0.0, 0.0), (25.0, 0.0), (0.0, 25.0)]:
        r = tools.drill(world, x=z1.cx + dx, y=z1.cy + dy, depth_m=55.0)
        assert r["ok"] is True
        assert "Strata:" in r["message"]

    d3 = c.get("/api/orebody?source=drilled").json()
    assert d3["drillhole_count"] == 3
    assert d3["ready"] is False
    assert d3["holes_needed"] == 1
    assert d3["summary"]["in_place_blocks"] == 0

    # 4th hole unlocks the 3D IDW orebody model as Inferred
    tools.drill(world, x=z1.cx - 25.0, y=z1.cy - 25.0, depth_m=55.0)
    d4 = c.get("/api/orebody?source=drilled").json()
    assert d4["drillhole_count"] == 4
    assert d4["ready"] is True
    assert d4["holes_needed"] == 0
    assert "Inferred" in d4["resource_class"]
    assert d4["summary"]["in_place_blocks"] > 0

    # Infill drilling to >= 9 holes upgrades classification to Indicated
    tools.drill_grid(
        world,
        x=max(10.0, z1.cx - 40.0),
        y=max(10.0, z1.cy - 40.0),
        width=80.0,
        length=80.0,
        spacing_m=40.0,
        depth_m=55.0,
    )
    d_infill = c.get("/api/orebody?source=drilled").json()
    assert d_infill["drillhole_count"] >= 9
    assert "Indicated" in d_infill["resource_class"]

    # Explicit spoiler mode (?source=true) still works for comparison
    r_true = c.get("/api/orebody?source=true")
    assert r_true.status_code == 200
    d_true = r_true.json()
    assert d_true["source"] == "true"
    assert d_true["ready"] is True
    assert d_true["summary"]["in_place_blocks"] > 0

    # Bad query params return 400
    assert c.get("/api/orebody?source=bogus").status_code == 400
    assert c.get("/api/orebody?cutoff=notanumber").status_code == 400


@pytest.mark.parametrize("deposit", list(DEPOSIT_PRESETS.keys()))
def test_drillhole_strata_lithology_and_rqd_across_deposits(deposit):
    cfg = merged(load_config(), {"scenario": {"start": "bare"}, "geology": {"deposit": deposit}})
    world = World(cfg)
    z1 = world.sim.block_model.zones[0]
    res = tools.drill(world, x=z1.cx, y=z1.cy, depth_m=50.0)
    assert res["ok"] is True
    dh = res["drillhole"]

    # Every 5 m interval includes educational strata / lithology / RQD / geochem metadata
    assert len(dh["intervals"]) == 10
    for iv in dh["intervals"]:
        assert iv["rock_code"] in ("OVB", "OXD", "TRN", "SUL")
        assert isinstance(iv["lithology"], str) and len(iv["lithology"]) > 3
        assert isinstance(iv["alteration"], str) and len(iv["alteration"]) > 3
        assert 15 <= iv["rqd_pct"] <= 96
        assert iv["geochem"] in ("NAF", "PAF")
        assert (iv["geochem"] == "PAF") == bool(iv["paf"])

    # Contiguous strata summary spans 0 -> depth_m cleanly
    strata = dh["strata"]
    assert len(strata) >= 2
    assert strata[0]["from_m"] == 0.0
    assert strata[-1]["to_m"] == 50.0
    for prev, nxt in zip(strata, strata[1:]):
        assert prev["to_m"] == pytest.approx(nxt["from_m"])
        assert prev["domain"] != nxt["domain"]

    if deposit == "iron":
        assert dh["has_paf"] is False
    else:
        assert dh["has_paf"] is True


def test_browser_subsurface_ui_and_js_syntax(bare_client):
    c, _ = bare_client
    html = c.get("/").content.decode("utf-8")
    for elem_id in (
        "btn-corelog",
        "corelog-panel",
        "sel-core-hole",
        "core-strata-layers",
        "core-intervals",
        "core-notes",
        "btn-subsurface",
        "subsurface-panel",
        "sub-readiness",
        "chk-sub-spoiler",
        "sel-sub-mode",
        "sel-sub-color",
        "rng-sub-cutoff",
        "rng-sub-opacity",
        "rng-sub-slice-x",
        "rng-sub-slice-y",
        "rng-sub-slice-z",
        "chk-sub-traces",
        "chk-sub-wire",
        "chk-sub-mined",
        "sub-legend",
        "sub-summary",
    ):
        assert f'id="{elem_id}"' in html

    css = APP_CSS.read_text(encoding="utf-8")
    assert "#subsurface-panel" in css
    assert "#corelog-panel" in css
    assert "#btn-subsurface" in css
    assert "#btn-corelog" in css

    js = APP_JS.read_text(encoding="utf-8")
    for token in (
        "MarchingCubes",
        "InstancedMesh",
        "localClippingEnabled",
        "/api/orebody",
        "buildMarchingCubesShell",
        "buildSubsurfaceBlocks",
        "setSubsurfaceOpen",
        "renderCoreLog",
        "buildGeologistNotes",
        "setCoreLogOpen",
    ):
        assert token in js

    node = shutil.which("node")
    if node is not None:
        proc = subprocess.run(
            [node, "--input-type=module", "--check"],
            stdin=APP_JS.open("rb"),
            capture_output=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
