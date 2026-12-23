"""Stage V29 — Complete Engineering Lab Bundle ZIP & Export Link Integrity Verification.

Verifies:
1. `GET /api/export/bundle.zip` returns HTTP 200, `application/zip`, and a valid deterministic
   ZIP containing all 4 engineering files matching their standalone endpoints byte-for-byte.
2. Every `/api/export/...` href referenced in rendered `/` HTML resolves cleanly to HTTP 200.
"""
from __future__ import annotations

import io
import os
import re
import zipfile

import django
from django.test import Client

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pitcraft.settings")
if not django.apps.apps.ready:
    django.setup()

from mine import tools
from mine.world import get_world


def test_v29_engineering_bundle_zip_matches_all_4_standalone_exports_byte_for_byte():
    """ZIP bundle must contain all 4 files byte-identical to standalone endpoints and be deterministic."""
    w = get_world()
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(18 * 3600.0)
    w.sim.record_cashflow_point(force=True)

    client = Client()
    r_zip1 = client.get("/api/export/bundle.zip")
    r_zip2 = client.get("/api/export/bundle.zip")
    assert r_zip1.status_code == 200
    assert "application/zip" in r_zip1.headers.get("Content-Type", "")
    assert "pitcraft_engineering_bundle.zip" in r_zip1.headers.get("Content-Disposition", "")
    # Deterministic fixed ZipInfo timestamp -> identical bytes
    assert r_zip1.content == r_zip2.content

    expected_map = {
        "pitcraft_engineering_report.md": "/api/export/report.md",
        "pitcraft_water_balance.csv": "/api/export/water.csv",
        "pitcraft_economics_production.csv": "/api/export/economics.csv",
        "pitcraft_timeseries.csv": "/api/export/timeseries.csv",
    }
    with zipfile.ZipFile(io.BytesIO(r_zip1.content), "r") as zf:
        assert set(zf.namelist()) == set(expected_map.keys())
        for fname, url in expected_map.items():
            standalone = client.get(url)
            assert standalone.status_code == 200
            assert zf.read(fname) == standalone.content


def test_v29_all_export_links_in_index_html_resolve_200():
    """Every /api/export/... link in rendered / HTML must return HTTP 200 on fresh bare ground (no pits)."""
    get_world().reset({"scenario": {"start": "bare"}})
    client = Client()
    html = client.get("/").content.decode("utf-8")
    export_urls = sorted(set(re.findall(r'href="(/api/export/[^"]+)"', html)))
    assert len(export_urls) >= 5, f"Expected >= 5 export links, got {export_urls}"
    for url in export_urls:
        r = client.get(url)
        assert r.status_code == 200, f"Export link {url} returned {r.status_code}"
        assert len(r.content) > 50
