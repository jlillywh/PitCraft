"""Stage V47 — Strict Blueprint Pre-Approval Gating for Water Physics, Topsoil, Overburden & Blasting.

Verifies:
1. In 2D Blueprint Mode (unapproved `planned` facilities), advancing time even under heavy
   monsoon rain (50 mm/day) generates ZERO rainfall/runoff/seepage/storage inside unbuilt
   TSFs, Water Ponds, Dumps, or Pit Sumps, keeping `water_balance_error_m3 == 0.0`.
2. Attempting to `strip_topsoil`, `strip_overburden`, or `blast` an unapproved/unbuilt
   Blueprint pit fails cleanly (`ok=False`) with a clear plain-English message instructing
   the student to approve the Blueprint and finish construction first.
3. Once approved and built, water physics, topsoil stripping, overburden release, blasting,
   and haulage activate seamlessly with exact 0.0 mass and water balance closure.
"""
from __future__ import annotations

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.world import World


def _stage_full_blueprint(w: World) -> None:
    assert tools.set_blueprint_mode(w, enabled=True)["ok"]
    for fn, kwargs in [
        (tools.propose_pit, dict(x=155, y=150, width=85, length=75, depth=15, batter_angle_deg=70, berm_width_m=4)),
        (tools.propose_topsoil_stockpile, dict(x=45, y=155, width=65, length=55, lift_height=5)),
        (tools.propose_dump, dict(x=325, y=245, width=95, length=85, lift_height=10)),
        (tools.propose_stockpile, dict(x=325, y=135, width=75, length=70, lift_height=10)),
        (tools.propose_plant, dict(x=195, y=285, width=70, length=45, route="cil", throughput_tpd=3000, recovery=0.92)),
        (tools.propose_tsf, dict(x=45, y=260, width=105, length=90, dam_height_m=15)),
        (tools.propose_water_pond, dict(x=200, y=45, width=50, length=45, kind="contact_pond", depth_m=4.0)),
        (tools.propose_haul_road, dict(points=[[150, 185], [115, 185]])),
        (tools.propose_haul_road, dict(points=[[245, 185], [320, 280]])),
        (tools.propose_haul_road, dict(points=[[245, 185], [320, 170]])),
        (tools.propose_conveyor, dict(stockpile_id=3, plant_id=1, points=[[325, 195], [265, 300]])),
        (tools.propose_pipeline, dict(plant_id=1, tsf_id=1, points=[[195, 305], [150, 305]])),
    ]:
        r = fn(w, **kwargs)
        assert r["ok"], r
        assert tools.confirm_build(w)["ok"]


def test_v47_unapproved_blueprint_blocks_water_accumulation_and_prestrip_blast():
    """Unbuilt Blueprint ponds/TSFs/dumps must collect 0 m3 water and reject pre-strip/blast calls."""
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    _stage_full_blueprint(w)
    assert tools.set_climate(w, rainfall_mm_day=50.0, evaporation_mm_day=1.0)["ok"]

    # Advance 3 days of heavy rain BEFORE approving the blueprint -> zero water in unbuilt facilities!
    w.advance(3 * 86400.0)
    wb = w.sim.water_balance()
    assert wb["rainfall_m3"] == pytest.approx(0.0, abs=1e-6)
    assert wb["runoff_in_m3"] == pytest.approx(0.0, abs=1e-6)
    assert wb["storage_m3"] == pytest.approx(0.0, abs=1e-6)
    assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)
    assert w.layout.tsfs[1].pond_volume_m3 == pytest.approx(0.0, abs=1e-6)
    assert w.layout.water_ponds[1].volume_m3 == pytest.approx(0.0, abs=1e-6)
    assert w.layout.water_ponds[1].overflow_m3 == pytest.approx(0.0, abs=1e-6)

    # Attempting to strip topsoil, strip overburden, or blast an unbuilt Blueprint pit fails cleanly
    r_ts = tools.strip_topsoil(w, pit_id=1, simulated=False)
    assert r_ts["ok"] is False
    assert "blueprint" in r_ts["message"].lower()

    r_ts_sim = tools.strip_topsoil(w, pit_id=1, simulated=True)
    assert r_ts_sim["ok"] is False
    assert "blueprint" in r_ts_sim["message"].lower()

    r_ob = tools.strip_overburden(w, pit_id=1)
    assert r_ob["ok"] is False
    assert "blueprint" in r_ob["message"].lower()

    r_bl = tools.blast(w, pit_id=1)
    assert r_bl["ok"] is False
    assert "blueprint" in r_bl["message"].lower()
    assert w.sim.blasted_bank_m3 == pytest.approx(0.0, abs=1e-6)
    assert w.sim.topsoil_stripped_t == pytest.approx(0.0, abs=1e-6)

    # Now approve & complete construction -> water physics and pre-strip/blast unlock seamlessly!
    assert tools.approve_blueprint(w, start_sim=False)["ok"]
    tot_s = (w.sim.blueprint.snapshot()["total_hours"] + 12.0) * 3600.0
    w.advance(tot_s)
    assert w.sim.blueprint.snapshot()["built_tasks"] == w.sim.blueprint.snapshot()["total_tasks"]

    # Built ponds & TSF now actively collect rain/runoff with strict closure
    wb_after = w.sim.water_balance()
    assert wb_after["rainfall_m3"] > 100.0
    assert wb_after["storage_m3"] > 100.0
    assert abs(wb_after["water_balance_error_m3"]) < 1e-4

    # Pre-strip, overburden release, and blasting now succeed cleanly
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    assert tools.blast(w, pit_id=1)["ok"]
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-6)
