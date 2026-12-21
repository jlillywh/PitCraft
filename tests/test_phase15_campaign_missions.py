"""Tests for Phase 15: Student Campaign Missions (Goals, 3-Star Scoring, Unlock Progression)."""
from __future__ import annotations

import pytest

from mine import missions, tools
from mine.config import load_config, merged
from mine.world import World


def test_campaign_mission_list_and_unlock_progression(tmp_path, monkeypatch):
    prog_file = tmp_path / "campaign_progress.json"
    monkeypatch.setattr(missions, "PROGRESS_PATH", prog_file)

    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)

    r_list = tools.list_campaign_missions(w)
    assert r_list["ok"] is True
    ms = r_list["missions"]
    assert len(ms) == 4
    assert ms[0]["id"] == "first_gold_pour" and ms[0]["unlocked"] is True
    assert ms[1]["unlocked"] is False

    # Cannot start locked Mission 2 before Mission 1 is completed
    r_locked = tools.start_campaign_mission(w, mission_id="wet_season_zero_discharge")
    assert r_locked["ok"] is False

    # Start Mission 1: sets AU-EASY-42 compact geology + Blueprint Mode ON
    r_start = tools.start_campaign_mission(w, mission_id="first_gold_pour")
    assert r_start["ok"] is True
    assert w.sim.blueprint.mode is True
    assert w.sim.block_model.seed_code == "AU-EASY-42"
    assert w.sim.active_mission_id == "first_gold_pour"

    # Build a compact gold mine directly over the easy high-grade core in Blueprint Mode
    z0 = w.sim.block_model.zones[0]
    px = max(120.0, min(220.0, round(z0.cx - 45.0)))
    py = max(110.0, min(200.0, round(z0.cy - 40.0)))

    def stage(fn, **kw):
        assert fn(w, **kw)["ok"], f"{fn.__name__} failed"
        assert tools.confirm_build(w)["ok"]

    stage(tools.propose_pit, x=px, y=py, width=90.0, length=80.0, depth=20.0)
    stage(tools.propose_topsoil_stockpile, x=25.0, y=py, width=65.0, length=55.0, lift_height=5.0)
    stage(tools.propose_dump, x=325.0, y=250.0, width=95.0, length=85.0, lift_height=10.0)
    stage(tools.propose_stockpile, x=325.0, y=135.0, width=80.0, length=80.0, lift_height=10.0)
    stage(tools.propose_haul_road, points=[[px - 5.0, py + 40.0], [95.0, py + 40.0]])
    stage(tools.propose_haul_road, points=[[px + 95.0, py + 40.0], [320.0, 285.0]])
    stage(tools.propose_haul_road, points=[[px + 95.0, py + 40.0], [320.0, 175.0]])
    stage(tools.propose_plant, x=200.0, y=290.0, width=65.0, length=45.0, route="heap_leach", throughput_tpd=8000.0)
    stage(tools.propose_conveyor, stockpile_id=3, plant_id=1, points=[[325.0, 200.0], [265.0, 305.0]])
    assert tools.assign_excavator(w, pit_id=1, dump_id=2, stockpile_id=3)["ok"]
    assert tools.set_fleet(w, 4)["ok"]
    w.sim.auto_blast = True

    # Approve Blueprint -> staged construction -> pre-strip -> mine & pour >= 250 oz Au!
    assert tools.approve_blueprint(w, start_sim=False)["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(9 * 86400)

    ev = tools.evaluate_campaign_mission(w)
    assert ev["ok"] is True
    assert ev["goal_met"] is True, ev
    assert ev["stars"] >= 2, ev
    assert ev["unlocked_next"] == "wet_season_zero_discharge"
    assert len(ev["criteria"]) == 3
    assert all(c["reason"] for c in ev["criteria"])

    # Exact physical conservation still holds!
    mb = w.sim.mass_balance()
    assert mb["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert w.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)

    # Mission 2 is now unlocked and loads monsoon_tropical + CU-EASY-108!
    r_m2 = tools.start_campaign_mission(w, mission_id="wet_season_zero_discharge")
    assert r_m2["ok"] is True
    assert w.sim.climate_profile == "monsoon_tropical"
    assert w.sim.block_model.seed_code == "CU-EASY-108"
    assert w.sim.zero_discharge is True
