"""Tests for Phase 15: Student Campaign Missions, 3-Star Scoring & Unlock Progression."""
from __future__ import annotations

from mine import missions, tools
from mine.config import load_config, merged
from mine.world import World


def test_campaign_mission_unlock_progression_and_blueprint_start(tmp_path, monkeypatch):
    monkeypatch.setattr(missions, "PROGRESS_PATH", tmp_path / "campaign_progress.json")
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)

    # Initially only Mission 1 is unlocked
    lst = tools.list_campaign_missions(w)
    assert lst["ok"] is True
    assert len(lst["missions"]) == 4
    assert lst["missions"][0]["unlocked"] is True
    assert lst["missions"][1]["unlocked"] is False

    # Cannot start locked Mission 2 before earning a star on Mission 1
    assert tools.start_campaign_mission(w, mission_id="m2_zero_discharge_monsoon")["ok"] is False

    # Start Mission 1 (starts in 2D Blueprint Mode with AU-EASY-101 compact core!)
    r_start = tools.start_campaign_mission(w, mission_id="m1_first_gold")
    assert r_start["ok"] is True
    assert r_start["seed_code"] == "AU-EASY-101"
    assert w.sim.blueprint.mode is True
    assert w.sim.active_mission_id == "m1_first_gold"

    # Build lean gold heap leach mine centered on the compact easy core via Blueprint
    z0 = w.sim.block_model.zones[0]
    px = max(80.0, min(260.0, round(z0.cx - 40.0)))
    py = max(80.0, min(240.0, round(z0.cy - 35.0)))
    for fn, kw in (
        (tools.propose_pit, dict(x=px, y=py, width=80.0, length=70.0, depth=20.0)),
        (tools.propose_dump, dict(x=px + 130.0, y=py + 60.0, width=80.0, length=70.0, lift_height=10.0)),
        (tools.propose_stockpile, dict(x=px + 130.0, y=py - 40.0, width=75.0, length=75.0, lift_height=10.0)),
        (tools.propose_haul_road, dict(points=[[px + 85.0, py + 35.0], [px + 125.0, py + 90.0]])),
        (tools.propose_haul_road, dict(points=[[px + 85.0, py + 35.0], [px + 125.0, py]])),
        (tools.propose_plant, dict(x=px + 10.0, y=py + 95.0, width=65.0, length=45.0, route="heap_leach", throughput_tpd=4000.0, recovery=0.80)),
        (tools.propose_conveyor, dict(stockpile_id=2, plant_id=1, points=[[px + 130.0, py + 25.0], [px + 75.0, py + 115.0]])),
    ):
        assert fn(w, **kw)["ok"], f"{fn.__name__} failed"
        assert tools.confirm_build(w)["ok"]

    assert tools.assign_excavator(w, pit_id=1, dump_id=1, stockpile_id=2)["ok"]
    assert tools.set_fleet(w, 4)["ok"]
    w.sim.auto_blast = True
    assert tools.approve_blueprint(w, start_sim=False)["ok"]
    w.advance(10 * 24 * 3600)

    ev = tools.evaluate_campaign_mission(w)
    assert ev["ok"] is True
    assert ev["completed"] is True
    assert ev["stars"] >= 2
    assert len(ev["criteria"]) == 3
    assert all(c["why"] for c in ev["criteria"])
    # Completing Mission 1 unlocks Mission 2!
    assert ev["unlocked_next"] == "m2_zero_discharge_monsoon"

    # Mission 2 can now be started cleanly
    r_m2 = tools.start_campaign_mission(w, mission_id="m2_zero_discharge_monsoon")
    assert r_m2["ok"] is True
    assert w.sim.climate_profile == "monsoon_tropical"


def test_all_four_mission_rubrics_score_0_to_3_stars():
    e2 = missions.evaluate_mission("m2_zero_discharge_monsoon", {
        "sim_time_s": 11 * 86400, "river_discharge_m3": 0.0, "pit_water_depth_m": 0.2,
        "water_balance_error_m3": 0.0, "gold_recovered_oz": 220.0, "pit_wall_fos": 1.8,
    })
    assert e2["completed"] and e2["stars"] == 3

    e3 = missions.evaluate_mission("m3_fleet_throughput", {
        "productivity_tph": 560.0, "trucks": 5, "avg_queue_min_per_load": 2.1,
        "max_route_grade_pct": 8.2, "mass_balance_error_t": 0.0,
    })
    assert e3["completed"] and e3["stars"] == 3

    e4 = missions.evaluate_mission("m4_positive_npv_closure", {
        "npv_usd": 8_500_000.0, "rehab_pct": 95.0, "river_discharge_m3": 0.0, "pit_wall_fos": 1.9,
    })
    assert e4["completed"] and e4["stars"] == 3


def test_mission4_scores_waste_dump_rehab_pct_not_whole_site_disturbance():
    """Bug-bash regression: rehabilitating 100% of waste dumps must earn Mission 4's reclamation
    stars even when whole-site disturbed footprint (pit + plant + TSF) keeps rehab_pct near 19%."""
    e4 = missions.evaluate_mission("m4_positive_npv_closure", {
        "npv_usd": 4_200_000.0,
        "rehab_pct": 19.3,
        "waste_rehab_pct": 100.0,
        "river_discharge_m3": 0.0,
        "pit_wall_fos": 1.85,
    })
    assert e4["completed"] and e4["stars"] == 3
    assert "100% waste" in e4["criteria"][0]["actual"]
    assert "100% waste" in e4["criteria"][1]["actual"]
