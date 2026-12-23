"""Stage V21 — Engineering Report Export & Bit-for-Bit Export Determinism Verification.

Verifies:
1. `GET /api/export/report.md` returns HTTP 200, `text/markdown`, and all 5 engineering
   sections (Site Summary, Material/Mining, Water/Tailings, Economics/Carbon, Geotech/Mentor)
   with exact numbers matching live simulation telemetry.
2. Two independent identically-seeded runs produce bit-for-bit identical Engineering Reports,
   Water Balance CSVs, and Production/Economics CSVs.
"""
from __future__ import annotations

import os

import django
from django.test import Client

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pitcraft.settings")
if not django.apps.apps.ready:
    django.setup()

from mine import tools
from mine.config import load_config
from mine.plant import export_economics_csv
from mine.report import build_engineering_report_md
from mine.water import export_water_balance_csv
from mine.world import World, get_world


def test_v21_engineering_report_endpoint_and_live_telemetry_parity():
    """GET /api/export/report.md must include all 3 pillars + geotech/mentor matching live state."""
    w = get_world()
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(24 * 3600.0)

    client = Client()
    resp = client.get("/api/export/report.md")
    assert resp.status_code == 200
    assert "text/markdown" in resp.headers.get("Content-Type", "")
    assert "pitcraft_engineering_report.md" in resp.headers.get("Content-Disposition", "")

    md = resp.content.decode("utf-8")
    for heading in (
        "# PitCraft Mine Engineering Report",
        "## 1. Site & Scenario Summary",
        "## 2. Pillar 1 — Material, Mining & Processing",
        "## 3. Pillar 2 — Site Water & Tailings Balance",
        "## 4. Pillar 3 — Economics, Closure & Carbon",
        "## 5. Geotechnical & Blueprint Mentor Review",
    ):
        assert heading in md

    st = w.sim.stats()
    ec = w.sim.economics()
    assert f"{float(st['tonnes_dug']):,.1f} t" in md
    assert f"${float(ec['cash_balance_usd']):,.2f}" in md
    assert f"FoS `{float(st['wall_fos']):.2f}`" in md
    assert "0.000000 t" in md
    assert "0.000000 m³" in md


def test_v21_exports_are_bit_for_bit_deterministic_across_independent_runs():
    """Two identically seeded runs must emit byte-identical Markdown reports and Water/Economics CSVs."""
    def _run_once() -> tuple[str, str, str]:
        w = World(load_config())
        assert tools.load_scenario(w, scenario_id="gold_heap_leach")["ok"]
        assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
        assert tools.strip_overburden(w, pit_id=1)["ok"]
        w.advance(18 * 3600.0)
        return (
            build_engineering_report_md(w),
            export_water_balance_csv(w.sim),
            export_economics_csv(w.sim),
        )

    rep1, wat1, eco1 = _run_once()
    rep2, wat2, eco2 = _run_once()
    assert rep1 == rep2
    assert wat1 == wat2
    assert eco1 == eco2
