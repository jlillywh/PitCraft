"""Stage V52 — Non-Disruptive Mid-Run New-Facility Blueprint Expansions & Dashboard Mill-Expansion Gate.

Verifies:
1. Initial greenfield Blueprint still blocks excavation strictly until Stage 1-3 finish
   building the active Pit, Dump, Stockpile, and connecting Haul Roads.
2. On an already-built running mine, re-entering 2D Blueprint Mode to draft new expansion
   facilities (e.g., an Evaporation Pond + 2nd Waste Dump) does NOT freeze active Pit 1
   haulage — Pit 1 keeps mining while the new facilities remain gated (`planned`, `$0` CAPEX,
   `0 m3` water) until `approve_blueprint()` builds them progressively alongside operations.
3. Dashboard `#btn-buy-plant-exp` in `web/static/web/js/app.js` routes through
   `draft_blueprint_expansion` (`kind: 'plant_expansion'`, `approve_now: false`) so every
   UI plant expansion goes through Blueprint approval.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.world import World


def test_v52_midrun_new_facility_blueprint_expansion_does_not_freeze_running_mine():
    """Drafting & building a new pond + 2nd dump in Blueprint Mode must not halt active Pit 1 mining."""
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert tools.set_blueprint_mode(w, enabled=True)["ok"]
    for fn, kwargs in [
        (tools.propose_pit, dict(x=155, y=150, width=85, length=75, depth=20, batter_angle_deg=70, berm_width_m=4)),
        (tools.propose_topsoil_stockpile, dict(x=45, y=155, width=65, length=55, lift_height=5)),
        (tools.propose_dump, dict(x=325, y=245, width=90, length=80, lift_height=10)),
        (tools.propose_stockpile, dict(x=325, y=135, width=75, length=70, lift_height=10)),
        (tools.propose_haul_road, dict(points=[[150, 185], [115, 185]])),
        (tools.propose_haul_road, dict(points=[[245, 185], [320, 280]])),
        (tools.propose_haul_road, dict(points=[[245, 185], [320, 170]])),
    ]:
        r = fn(w, **kwargs)
        assert r["ok"], r
        assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=2, stockpile_id=3)["ok"]
    w.sim.auto_blast = False

    # 1. Greenfield pre-approval gate: nothing dug before approval
    w.advance(24 * 3600.0)
    assert w.sim.dug_t == pytest.approx(0.0, abs=1e-6)
    assert w.sim.blueprint.snapshot()["built_tasks"] == 0

    # Approve & build initial mine
    assert tools.approve_blueprint(w, start_sim=False)["ok"]
    tot_s = (w.sim.blueprint.snapshot()["total_hours"] + 4.0) * 3600.0
    w.advance(tot_s)
    assert w.sim.blueprint.snapshot()["built_tasks"] == w.sim.blueprint.snapshot()["total_tasks"]
    assert w.sim.blueprint.core_commissioned is True

    # Start mining operations
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.sim.auto_blast = True
    w.advance(12 * 3600.0)
    dug_t0 = w.sim.dug_t
    assert dug_t0 > 2000.0
    capex_before_exp = w.sim.economics()["capex_usd"]

    # 2. Mid-run expansion: re-enter Blueprint 2D and draft a new Evap Pond + 2nd Waste Dump
    assert tools.set_blueprint_mode(w, enabled=True)["ok"]
    assert tools.propose_water_pond(w, x=200, y=40, width=50, length=45, kind="evap_pond", depth_m=3.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=325, y=35, width=85, length=75, lift_height=10)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.set_climate(w, rainfall_mm_day=30.0, evaporation_mm_day=2.0)["ok"]

    # Before approval: new pond/dump stay planned ($0 extra CAPEX, 0 m3 water in unbuilt pond),
    # YET existing Pit 1 keeps digging uninterrupted!
    w.advance(12 * 3600.0)
    dug_t1 = w.sim.dug_t
    assert dug_t1 > dug_t0 + 2000.0, "Existing built Pit 1 must NOT freeze when drafting mid-run expansion"
    assert w.sim.blueprint.get_status("pond:1") == "planned"
    assert w.sim.blueprint.get_status("dump:4") == "planned"
    assert w.layout.water_ponds[1].volume_m3 == pytest.approx(0.0, abs=1e-6)
    assert w.sim.economics()["capex_usd"] == pytest.approx(capex_before_exp, abs=1.0)

    # 3. Approve expansion: builds concurrently with live mining and activates cleanly at 100%
    assert tools.approve_blueprint(w, start_sim=False)["ok"]
    rem_s = (w.sim.blueprint.snapshot()["remaining_hours"] + 6.0) * 3600.0
    w.advance(rem_s)
    assert w.sim.dug_t > dug_t1 + 2000.0
    assert w.sim.blueprint.get_status("pond:1") == "built"
    assert w.sim.blueprint.get_status("dump:4") == "built"
    assert w.layout.water_ponds[1].volume_m3 > 10.0
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-4)
    assert abs(w.sim.water_balance()["water_balance_error_m3"]) < 1e-3


def test_v52_dashboard_expand_plant_button_routes_through_blueprint():
    """Dashboard #btn-buy-plant-exp must draft a Stage 5 Blueprint expansion (no instant teleport)."""
    app_js = Path("web/static/web/js/app.js").read_text(encoding="utf-8")
    idx = app_js.index("$('btn-buy-plant-exp')?.addEventListener")
    snippet = app_js[idx : idx + 320]
    assert "draft_blueprint_expansion" in snippet
    assert "kind: 'plant_expansion'" in snippet
    assert "approve_now: false" in snippet
