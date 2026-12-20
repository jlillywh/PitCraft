"""Tests for iterative Build -> Simulate -> Restart Sim (keep mine) -> Blank Slate workflows."""
from __future__ import annotations

import json
import os

import django
import numpy as np
import pytest
from django.test import Client

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pitcraft.settings")
django.setup()

from mine import commands, tools
from mine.config import load_config, merged
from mine.world import World


def _build_full_mine(w: World) -> None:
    assert tools.drill_grid(w, x=155, y=150, width=80, length=80, spacing_m=40, depth_m=50)["ok"]
    for fn, kwargs in [
        (tools.propose_pit, dict(x=155, y=150, width=90, length=80, depth=25, batter_angle_deg=70, berm_width_m=4)),
        (tools.propose_topsoil_stockpile, dict(x=50, y=155, width=70, length=60, lift_height=5)),
        (tools.propose_dump, dict(x=330, y=260, width=100, length=90, lift_height=10)),
        (tools.propose_stockpile, dict(x=330, y=140, width=80, length=80, lift_height=10)),
        (tools.propose_paf_dump, dict(x=330, y=30, width=80, length=75, lift_height=10)),
        (tools.propose_plant, dict(x=200, y=290, width=70, length=45, route="cil", throughput_tpd=4000, recovery=0.92)),
        (tools.propose_tsf, dict(x=45, y=265, width=115, length=95, dam_height_m=15)),
        (tools.propose_haul_road, dict(points=[[150, 185], [125, 185]])),
        (tools.propose_haul_road, dict(points=[[250, 190], [295, 190], [295, 305], [325, 305]])),
        (tools.propose_haul_road, dict(points=[[295, 190], [325, 180]])),
        (tools.propose_haul_road, dict(points=[[295, 190], [295, 70], [325, 70]])),
        (tools.propose_conveyor, dict(stockpile_id=3, plant_id=1, points=[[330, 210], [270, 305]])),
        (tools.propose_pipeline, dict(plant_id=1, tsf_id=1, points=[[200, 312], [160, 312]])),
        (tools.propose_water_pond, dict(x=215, y=40, width=50, length=45, kind="contact_pond", depth_m=4.0)),
        (tools.propose_channel, dict(kind="diversion", points=[[445, 365], [445, 20]])),
        (tools.propose_water_pipe, dict(points=[[160, 150], [215, 62]])),
        (tools.propose_pump, dict(x=158, y=148, capacity_m3_day=3000)),
    ]:
        assert fn(w, **kwargs)["ok"]
        assert tools.confirm_build(w)["ok"]

    assert tools.assign_excavator(w, pit_id=1, dump_id=2, stockpile_id=3, paf_dump_id=4)["ok"]
    assert tools.buy_equipment(w, kind="excavator", count=1)["ok"]
    assert tools.buy_equipment(w, kind="truck", count=3)["ok"]
    assert tools.buy_upgrade(w, kind="bucket")["ok"]
    assert tools.set_cutoff(w, 0.75)["ok"]
    assert tools.set_climate(w, rainfall_mm_day=8.0, evaporation_mm_day=3.5)["ok"]


def test_restart_simulation_preserves_infrastructure_and_supports_iterative_cycles():
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    _build_full_mine(w)

    # Cycle 1: strip topsoil, release OB, mine for 2 days
    assert tools.strip_topsoil(w, pit_id=1)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(2 * 86400)
    assert w.sim.dug_t > 50_000
    assert w.layout.pits[1].removed_bank_m3 > 10_000
    assert w.layout.plants[1].ore_processed_t > 0
    assert w.layout.tsfs[1].solids_t > 0
    assert not np.allclose(w.sim.terrain.heights, w.sim.terrain.original)

    capex_before = w.sim.economics()["capex_usd"]
    scen_before = w.scenario

    # Rewind to t=0 keeping every built component
    res = tools.restart_simulation(w)
    assert res["ok"] is True
    assert w.scenario == scen_before + 1
    assert w.running is False
    assert w.sim.env.now == pytest.approx(0.0)

    # Terrain & mining state cleanly reset
    assert np.allclose(w.sim.terrain.heights, w.sim.terrain.original)
    assert len(w.sim.terrain.blasted_cells()) == 0
    pit = w.layout.pits[1]
    assert pit.removed_bank_m3 == pytest.approx(0.0)
    assert pit.blasted_bank_m3 == pytest.approx(0.0)
    assert pit.topsoil_stripped is False
    assert pit.overburden_free_dig_done is False
    assert all(d.placed_tonnes == pytest.approx(0.0) for d in w.layout.dumps.values())
    assert w.layout.plants[1].ore_processed_t == pytest.approx(0.0)
    assert w.layout.tsfs[1].solids_t == pytest.approx(0.0)
    assert w.layout.tsfs[1].pond_volume_m3 == pytest.approx(0.0)
    assert w.layout.water_ponds[1].volume_m3 == pytest.approx(0.0)

    # All built components, drillholes, fleet upgrades, settings, and CAPEX preserved!
    assert len(w.layout.pits) == 1
    assert len(w.layout.dumps) == 4
    assert len(w.layout.plants) == 1
    assert len(w.layout.tsfs) == 1
    assert len(w.layout.water_ponds) == 1
    assert len(w.layout.conveyors) == 1
    assert len(w.layout.pipelines) == 1
    assert len(w.layout.channels) == 1
    assert len(w.layout.water_pipes) == 1
    assert len(w.layout.pumps) == 1
    assert len(w.layout.drillholes) == 9
    assert w.sim.excavator_count == 2
    assert w.sim.active_trucks == 6
    assert w.sim.bucket_upgrade_level == 1
    assert w.sim.cutoff_grade_gt == pytest.approx(0.75)
    assert w.sim.rainfall_mm_day == pytest.approx(8.0)
    assert w.sim.evaporation_mm_day == pytest.approx(3.5)
    assert w.sim.economics()["capex_usd"] == pytest.approx(capex_before)

    # Exact closed balances at t=0
    mb = w.sim.mass_balance()
    wb = w.sim.water_balance()
    assert mb["error_t"] == pytest.approx(0.0, abs=1e-6)
    assert mb["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-6)
    assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)

    # Cycle 2: tweak system (add 1 truck + change cutoff) & re-simulate cleanly
    assert tools.buy_equipment(w, kind="truck", count=1)["ok"]
    assert tools.set_cutoff(w, 1.0)["ok"]
    assert tools.strip_topsoil(w, pit_id=1)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(2 * 86400)
    assert w.sim.dug_t > 50_000
    assert w.sim.active_trucks == 7
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-6)
    assert w.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)

    # Typed command `restart` works too
    reply = commands.run_command(w, "restart")
    assert "restarted" in reply.lower()
    assert w.sim.env.now == pytest.approx(0.0)
    assert len(w.layout.pits) == 1

    # Blank slate reset wipes everything cleanly
    res_blank = tools.reset_mine(w)
    assert res_blank["ok"] is True
    assert len(w.layout.pits) == 0
    assert len(w.layout.dumps) == 0
    assert len(w.layout.plants) == 0
    assert w.sim.env.now == pytest.approx(0.0)


def test_http_endpoints_and_ui_expose_restart_and_blank_slate(monkeypatch):
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    monkeypatch.setattr("web.views.get_world", lambda: w)
    c = Client()
    html = c.get("/").content.decode("utf-8")
    assert 'id="btn-restart-sim"' in html
    assert 'id="btn-reset-blank"' in html
    assert 'id="btn-reset"' in html
    assert "Restart Sim" in html
    assert "Blank Slate" in html

    _build_full_mine(w)
    tools.strip_topsoil(w, pit_id=1)
    tools.strip_overburden(w, pit_id=1)
    w.advance(3600)
    r = c.post(
        "/api/tool",
        json.dumps({"name": "restart_simulation", "args": {}}),
        content_type="application/json",
    ).json()
    assert r["ok"] is True
    assert r["reset"] is True
    assert w.sim.env.now == pytest.approx(0.0)
    assert len(w.layout.pits) == 1
