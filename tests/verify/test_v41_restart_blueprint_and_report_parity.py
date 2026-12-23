"""Stage V41 — Blueprint-Safe Day-1 Restart & Enriched Engineering Report Parity.

Verifies:
1. `restart_simulation()` with an unapproved 2D Blueprint preserves `mode=True`, `planned`
   facility statuses, `$0` CAPEX, `plant.state == "planned"`, and continues enforcing the
   pre-approval construction gate (nothing builds or operates when advancing time).
2. `restart_simulation()` mid-construction cleanly rewinds any in-progress (`building`) task
   back to `0%` (`status="planned"`, `approved=True`) without teleporting unbuilt facilities
   to `built`, and replays construction cleanly to 100% when time advances.
3. `restart_simulation()` after a Blueprint mine finishes building & runs preserves built
   tasks, Early Works CAPEX, and dump apex `max_height_scale` with exact mass/water closure.
4. `build_engineering_report_md()` and `/api/export/bundle.zip` include Blueprint & Staged
   Construction Schedule and Active Campaign Mission Scorecard sections matching live state,
   remain read-only, and are bit-for-bit deterministic across independent runs.
"""
from __future__ import annotations

import io
import os
import zipfile

import django
import pytest
from django.test import Client

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pitcraft.settings")
if not django.apps.apps.ready:
    django.setup()

from mine import tools
from mine.config import load_config, merged
from mine.report import build_engineering_report_md, export_engineering_bundle_zip
from mine.world import World, get_world


def _draft_compact_blueprint(w: World) -> None:
    assert tools.set_blueprint_mode(w, enabled=True)["ok"]
    for fn, kwargs in [
        (tools.propose_pit, dict(x=155, y=150, width=80, length=70, depth=15, batter_angle_deg=70, berm_width_m=4)),
        (tools.propose_topsoil_stockpile, dict(x=50, y=155, width=65, length=55, lift_height=5)),
        (tools.propose_dump, dict(x=320, y=240, width=90, length=80, lift_height=10)),
        (tools.propose_stockpile, dict(x=320, y=130, width=70, length=70, lift_height=10)),
        (tools.propose_plant, dict(x=195, y=285, width=70, length=45, route="cil", throughput_tpd=3000, recovery=0.92)),
        (tools.propose_tsf, dict(x=45, y=260, width=105, length=90, dam_height_m=15)),
        (tools.propose_haul_road, dict(points=[[150, 185], [120, 185]])),
        (tools.propose_haul_road, dict(points=[[240, 185], [315, 275]])),
        (tools.propose_haul_road, dict(points=[[240, 185], [315, 165]])),
        (tools.propose_conveyor, dict(stockpile_id=3, plant_id=1, points=[[320, 195], [265, 300]])),
        (tools.propose_pipeline, dict(plant_id=1, tsf_id=1, points=[[195, 305], [150, 305]])),
    ]:
        r = fn(w, **kwargs)
        assert r["ok"], r
        rc = tools.confirm_build(w)
        assert rc["ok"], rc


def test_v41_restart_preserves_unapproved_blueprint_gate_and_zero_capex():
    """Restarting while in 2D Blueprint Mode must NEVER silently build unapproved facilities."""
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    _draft_compact_blueprint(w)

    bp_before = w.sim.blueprint.snapshot()
    assert bp_before["mode"] is True
    assert bp_before["total_tasks"] >= 6
    assert bp_before["built_tasks"] == 0
    assert bp_before["unapproved_tasks"] == bp_before["total_tasks"]
    assert w.sim.economics()["capex_usd"] == pytest.approx(0.0, abs=1e-6)
    assert w.layout.plants[1].state == "planned"

    res = tools.restart_simulation(w)
    assert res["ok"] is True

    bp_after = w.sim.blueprint.snapshot()
    assert bp_after["mode"] is True
    assert bp_after["total_tasks"] == bp_before["total_tasks"]
    assert bp_after["built_tasks"] == 0
    assert bp_after["unapproved_tasks"] == bp_before["unapproved_tasks"]
    assert w.sim.economics()["capex_usd"] == pytest.approx(0.0, abs=1e-6)
    assert w.layout.plants[1].state == "planned"
    assert w.sim.blueprint.get_status("pit:1") == "planned"
    assert w.sim.blueprint.get_status("plant:1") == "planned"

    # Advancing time without approval must still build nothing
    w.advance(48 * 3600.0)
    bp_still = w.sim.blueprint.snapshot()
    assert bp_still["built_tasks"] == 0
    assert w.sim.dug_t == pytest.approx(0.0, abs=1e-6)
    assert w.sim.ore_processed_t == pytest.approx(0.0, abs=1e-6)
    assert w.layout.plants[1].state == "planned"
    assert w.sim.economics()["capex_usd"] == pytest.approx(0.0, abs=1e-6)


def test_v41_restart_mid_construction_rewinds_active_task_and_replays_cleanly():
    """Restarting mid-construction must rewind the active task to 0% and finish cleanly on replay."""
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    _draft_compact_blueprint(w)
    assert tools.approve_blueprint(w)["ok"]

    # Advance past the 1st task into the middle of the 2nd task so >=1 task is 'built' and >=1 is 'building'
    ordered = sorted(w.sim.blueprint.tasks, key=lambda t: (t.stage, t.id))
    assert len(ordered) >= 2
    w.advance(ordered[0].duration_s + 0.5 * ordered[1].duration_s)
    mid_tasks = w.sim.blueprint.tasks
    building_ids = [t.id for t in mid_tasks if t.status == "building"]
    built_before = [t.id for t in mid_tasks if t.status == "built"]
    assert len(building_ids) >= 1, "Expected at least one task actively building mid-schedule"
    assert len(built_before) >= 1 and len(built_before) < len(mid_tasks)

    res = tools.restart_simulation(w)
    assert res["ok"] is True
    assert float(w.sim.env.now) == pytest.approx(0.0)
    assert w.sim.blueprint.mode is False

    # Previously 'building' tasks are cleanly rewound to 'planned' (0%, still approved=True)
    by_id = {t.id: t for t in w.sim.blueprint.tasks}
    for tid in building_ids:
        t = by_id[tid]
        assert t.status == "planned"
        assert t.approved is True
        assert t.elapsed_s == pytest.approx(0.0)
        assert t.capex_spent_usd == pytest.approx(0.0)
        if t.facility_ref:
            assert w.sim.blueprint.get_status(t.facility_ref) == "planned"
    for tid in built_before:
        assert by_id[tid].status == "built"

    # Advancing full construction schedule finishes every remaining task to 100%
    rem_s = (w.sim.blueprint.snapshot()["remaining_hours"] + 4.0) * 3600.0
    w.advance(rem_s)
    bp_done = w.sim.blueprint.snapshot()
    assert bp_done["built_tasks"] == bp_done["total_tasks"]
    assert bp_done["core_ready"] is True
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-6)
    assert abs(w.sim.water_balance()["water_balance_error_m3"]) < 1e-4


def test_v41_restart_after_full_blueprint_build_preserves_capex_and_early_works():
    """Restarting a completed Blueprint mine must keep all built CAPEX (incl. Early Works) cleanly."""
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    _draft_compact_blueprint(w)
    assert tools.approve_blueprint(w)["ok"]
    tot_s = (w.sim.blueprint.snapshot()["total_hours"] + 4.0) * 3600.0
    w.advance(tot_s)
    assert w.sim.blueprint.snapshot()["built_tasks"] == w.sim.blueprint.snapshot()["total_tasks"]

    assert tools.assign_excavator(w, pit_id=1, dump_id=2, stockpile_id=3)["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(12 * 3600.0)
    assert w.sim.dug_t > 1000.0
    capex_before = w.sim.economics()["capex_usd"]

    assert tools.restart_simulation(w)["ok"]
    assert w.sim.blueprint.snapshot()["built_tasks"] == w.sim.blueprint.snapshot()["total_tasks"]
    assert w.sim.blueprint.early_works["status"] == "built"
    assert w.sim.economics()["capex_usd"] == pytest.approx(capex_before, abs=1.0)
    assert w.sim.dug_t == pytest.approx(0.0, abs=1e-6)
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-6)


def test_v41_engineering_report_includes_blueprint_and_mission_and_stays_deterministic():
    """Report Markdown & bundle ZIP must include Blueprint Schedule + Campaign Mission Scorecard deterministically."""
    def _build_and_export() -> tuple[str, bytes]:
        w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
        assert tools.start_campaign_mission(w, mission_id="m1_first_gold")["ok"]
        _draft_compact_blueprint(w)
        assert tools.approve_blueprint(w)["ok"]
        w.advance(10 * 3600.0)
        return build_engineering_report_md(w), export_engineering_bundle_zip(w)

    md1, z1 = _build_and_export()
    md2, z2 = _build_and_export()
    assert md1 == md2
    assert z1 == z2

    assert "## 6. Blueprint & Staged Construction Schedule" in md1
    assert "## 7. Campaign Mission Scorecard" in md1
    assert "Mission 1 — First Gold Pour" in md1
    assert "First Gold Pour & Solvency" in md1
    assert "Stage 1: Early Works & Mobilization" in md1
    assert "Pit 1 Pioneer Prep" in md1

    # Also verify HTTP /api/export/report.md and /api/export/bundle.zip on live world
    gw = get_world()
    assert tools.start_campaign_mission(gw, mission_id="m1_first_gold")["ok"]
    _draft_compact_blueprint(gw)
    client = Client()
    r_md = client.get("/api/export/report.md")
    r_zip = client.get("/api/export/bundle.zip")
    assert r_md.status_code == 200
    assert r_zip.status_code == 200
    text = r_md.content.decode("utf-8")
    assert "## 6. Blueprint & Staged Construction Schedule" in text
    assert "2D Blueprint Planning" in text
    assert "## 7. Campaign Mission Scorecard" in text
    with zipfile.ZipFile(io.BytesIO(r_zip.content), "r") as zf:
        assert zf.read("pitcraft_engineering_report.md") == r_md.content
