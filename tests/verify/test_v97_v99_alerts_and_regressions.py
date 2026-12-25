"""Stages V97 & V99: Conveyor/Pipeline click-to-focus bottleneck alerts & regression gates for recent bug fixes."""
from __future__ import annotations

from pathlib import Path

from mine.config import load_config
from mine.world import World
from mine import tools


def test_v97_conveyor_and_pipeline_missing_links_emit_focus_alerts():
    w = World(load_config())
    # Build a CIL plant without conveyor or pipeline -> advance 1h -> must emit structured focus alerts
    assert tools.propose_plant(w, x=180.0, y=220.0, width=60.0, length=45.0, route="cil", throughput_tpd=6000.0, recovery=0.92)["ok"]
    assert tools.confirm_build(w)["ok"]
    w.advance(3600.0)
    alerts = w.sim.feedback_alerts()
    conv_alerts = [a for a in alerts if a["id"] == "plant_needs_conveyor_1"]
    assert len(conv_alerts) == 1
    assert conv_alerts[0]["focus"] == {"type": "plant", "id": 1}
    assert conv_alerts[0]["severity"] == "halt"

    # Connect ore stockpile via conveyor -> now plant must emit needs_pipeline focus alert
    assert tools.propose_stockpile(w, x=280.0, y=140.0, width=70.0, length=70.0, lift_height=8.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_conveyor(w, stockpile_id=1, plant_id=1, points=[[280.0, 175.0], [240.0, 240.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    w.advance(3600.0)
    alerts2 = w.sim.feedback_alerts()
    pipe_alerts = [a for a in alerts2 if a["id"] == "plant_needs_pipeline_1"]
    assert len(pipe_alerts) == 1
    assert pipe_alerts[0]["focus"] == {"type": "plant", "id": 1}


def test_v99_regression_guards_peak_height_preview_and_js_css_contracts():
    # 1. Regression: preview_modification(dump_lift) must fail cleanly BEFORE drafting when pad is at 37-deg peak
    w = World(load_config())
    assert tools.propose_dump(w, x=200.0, y=150.0, width=100.0, length=90.0, lift_height=10.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    prev = tools.preview_modification(w, kind="dump_capacity", target_id=1, extra_lifts=1)
    assert prev["ok"] is False
    assert "angle-of-repose" in prev["message"].lower()

    # 2. Regression: 6m stepped waste dump on same 100x90 pad expands cleanly (+1 lift adds > 1,000 m3)
    w2 = World(load_config())
    assert tools.propose_dump(w2, x=200.0, y=150.0, width=100.0, length=90.0, lift_height=6.0)["ok"]
    assert tools.confirm_build(w2)["ok"]
    prev2 = tools.preview_modification(w2, kind="dump_capacity", target_id=1, extra_lifts=1)
    assert prev2["ok"] is True and prev2["added_capacity_m3"] > 1000.0

    # 3. Regression: app.js calls 'load_scenario' (never 'load_starter_scenario') & desktop blueprint-bar stays single-row
    js = Path("web/static/web/js/app.js").read_text(encoding="utf-8")
    css = Path("web/static/web/css/app.css").read_text(encoding="utf-8")
    assert "load_starter_scenario" not in js
    assert "callTool('load_scenario'" in js
    assert "flex-wrap: nowrap;" in css
    assert "compare_scenarios" in tools.TOOLS and any(s["name"] == "compare_scenarios" for s in tools.TOOL_SPECS)
