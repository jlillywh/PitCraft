"""Stages V73, V75, V77 & V78:
- V73: Oversized-file refactor (mine/feedback.py extracted from mine/haulage.py with zero drift)
- V75: Interactive Truck & Excavator live telemetry click-inspect
- V77: Student 3-commodity scenario comparison scorecard
- V78: Progressive dump rehabilitation topsoil mass balance & closure-bond reduction
"""
from __future__ import annotations

from pathlib import Path

import pytest

from mine import feedback, tools
from mine.config import load_config, merged
from mine.scenarios import compare_starter_scenarios, load_starter_scenario
from mine.world import World

ROOT = Path(__file__).resolve().parents[2]


def test_v73_feedback_module_extracted_cleanly_from_haulage():
    w = World(load_config())
    load_starter_scenario(w, "gold_heap_leach")
    w.sim.events.enabled = False
    w.sim.run_for(12 * 3600)
    assert w.sim.feedback_alerts() == feedback.compute_feedback_alerts(w.sim)
    # Confirm haulage.py was actually slimmed down
    haul_lines = len((ROOT / "mine" / "haulage.py").read_text(encoding="utf-8").splitlines())
    assert haul_lines < 4650, f"Expected haulage.py < 4650 lines after extraction, got {haul_lines}"


def test_v75_live_truck_and_excavator_telemetry_and_click_inspect_ui():
    w = World(load_config())
    load_starter_scenario(w, "gold_heap_leach")
    w.sim.events.enabled = False
    w.sim.run_for(2 * 3600)
    snap = w.sim.snapshot()

    assert len(snap["trucks"]) >= 3
    tr0 = snap["trucks"][0]
    for key in ("id", "state", "payload_t", "material", "loads", "queue_time_s", "dump_queue_time_s", "dest_label"):
        assert key in tr0, f"Missing truck telemetry key {key}"
    assert tr0["dest_label"].startswith(("Waste Dump", "Ore Stockpile", "PAF Dump"))

    assert len(snap["excavators"]) >= 1
    ex0 = snap["excavators"][0]
    for key in ("id", "state", "busy_s", "util_pct", "bucket_t", "pit_id"):
        assert key in ex0, f"Missing excavator telemetry key {key}"
    assert 0.0 <= ex0["util_pct"] <= 100.0

    # Verify interactive truck/excavator hit-testing & Inspector rendering in app.js
    js = (ROOT / "web" / "static" / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert "return { type: 'truck', id: tid, item: tr.target };" in js
    assert "return { type: 'excavator', id: eid, item: ex.target };" in js
    assert "Haul Truck T${it.id}" in js
    assert "Excavator EX${it.id}" in js


def test_v77_student_scenario_comparison_scorecard():
    res = compare_starter_scenarios(load_config(), sim_hours=12.0)
    assert res["ok"] is True
    assert len(res["scenarios"]) == 3
    ids = {r["id"] for r in res["scenarios"]}
    assert ids == {"gold_heap_leach", "copper_flotation", "iron_beneficiation"}
    for row in res["scenarios"]:
        assert row["dug_t"] > 1_000.0
        assert row["capex_usd"] > 0.0
        assert abs(row["mass_balance_error_t"]) < 1e-4
        assert abs(row["water_balance_error_m3"]) < 1e-2


def test_v78_progressive_dump_rehabilitation_and_closure_bond_release():
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    load_starter_scenario(w, "gold_heap_leach")
    w.sim.events.enabled = False

    # Salvage topsoil first (immediate mode for test speed), then dig & dump waste
    r_ts = tools.strip_topsoil(w, pit_id=1, simulated=False)
    assert r_ts["ok"] is True
    w.sim.run_for(24 * 3600)

    st_before = w.sim.stats()
    bond_before = float(st_before["closure_bond_usd"])
    waste_dump_id = next(did for did, d in w.layout.dumps.items() if d.kind == "waste")

    # Rehabilitate 100% of waste dump using salvaged topsoil
    r_rehab = tools.rehabilitate_dump(w, dump_id=waste_dump_id, fraction=1.0)
    assert r_rehab["ok"] is True
    st_after = w.sim.stats()
    assert st_after["waste_rehab_pct"] > 50.0
    assert float(st_after["closure_bond_usd"]) < bond_before
    # Exact topsoil balance closure (stripped == stockpiled + on_trucks + rehab)
    mb = w.sim.mass_balance()
    assert abs(mb["topsoil_balance_error_t"]) < 1e-4
    assert abs(mb["error_t"]) < 1e-4
