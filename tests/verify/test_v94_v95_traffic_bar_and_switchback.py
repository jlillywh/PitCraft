"""Stages V94 & V95: Fleet Traffic Telemetry Bar & Tall Waste-Dump Switchback Ramp Alignment."""
from __future__ import annotations

from pathlib import Path

from mine.config import load_config
from mine.terrain import Dump, Terrain
from mine.world import World
from mine import tools


def test_v94_fleet_traffic_telemetry_in_snapshot_and_ui():
    w = World(load_config())
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    w.advance(4 * 3600.0)
    snap = w.sim.snapshot()
    ft = snap["stats"]["fleet_traffic"]
    assert ft["total_trucks"] == len(snap["trucks"]) and ft["total_trucks"] >= 4
    assert 0.0 <= ft["queue_ratio_pct"] <= 100.0
    assert ft["avg_haul_kmh"] >= 0.0
    assert ft["yielding_trucks"] >= 0

    html = Path("web/templates/web/index.html").read_text(encoding="utf-8")
    js = Path("web/static/web/js/app.js").read_text(encoding="utf-8")
    assert 'id="fleet-traffic-bar"' in html
    for el_id in ("s-fleet-speed", "s-fleet-queue", "s-fleet-yield"):
        assert el_id in html and el_id in js


def test_v95_tall_waste_dump_generates_switchback_ramp_under_10pct_grade():
    t = Terrain(260.0, 260.0, 1.0, 100.0)
    # 3-lift dump stays direct (no switchback)
    d3 = Dump(t, x=40.0, y=40.0, width=120.0, length=110.0, lift_height=6.0, tip_xy=(35.0, 95.0), kind="waste", repose_deg=37.0, max_lifts=3)
    rg3 = d3.ramp_geometry(tip_xy=(35.0, 95.0), max_grade=0.10)
    assert rg3["switchback"] is False

    # 5-lift tall waste dump automatically switches to a 2-leg mid-slope switchback <= 10.0% grade
    d5 = Dump(t, x=40.0, y=40.0, width=140.0, length=130.0, lift_height=6.0, tip_xy=(35.0, 105.0), kind="waste", repose_deg=37.0, max_lifts=5)
    d5.place(30000.0, tonnes=30000.0)
    rg5 = d5.ramp_geometry(tip_xy=(35.0, 105.0), max_grade=0.10)
    assert rg5["switchback"] is True
    assert len(rg5["points"]) == 4
    assert rg5["max_grade_pct"] <= 10.1, f"Switchback grade exceeded 10%: {rg5['max_grade_pct']}%"
    # Mid-slope turning pad (points[1] -> points[2]) must be level!
    assert abs(rg5["points"][2][2] - rg5["points"][1][2]) < 1e-3
    assert rg5["points"][3][2] > rg5["points"][0][2] + 15.0

    # Ore stockpile never triggers waste-dump switchback
    sp = Dump(t, x=190.0, y=40.0, width=60.0, length=60.0, lift_height=6.0, tip_xy=(185.0, 70.0), kind="ore", repose_deg=37.0, max_lifts=5)
    assert sp.ramp_geometry(tip_xy=(185.0, 70.0))["switchback"] is False
