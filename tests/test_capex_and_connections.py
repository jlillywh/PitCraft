"""Tests for capital improvements (multi-excavator, truck/bucket/plant CAPEX) and
ore-to-plant conveyor & plant-to-TSF slurry pipeline connectivity gating."""
import json

import django
import pytest

import mine.world as mw
from mine import save as save_mod, tools
from mine.commands import run_command
from mine.config import load_config, merged
from mine.world import World


@pytest.fixture
def bare_client(monkeypatch):
    django.setup()
    from django.test import Client

    world = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    monkeypatch.setattr(mw, "_world", world)
    return Client(enforce_csrf_checks=False), world


def test_plant_requires_conveyor_and_slurry_pipeline_then_processes_cleanly():
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    # Build Ore Stockpile 1, CIL Plant 1, and TSF 1
    assert tools.propose_stockpile(w, x=300.0, y=100.0, width=80.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_plant(w, x=180.0, y=100.0, width=60.0, length=40.0, route="cil", throughput_tpd=4000.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_tsf(w, x=20.0, y=100.0, width=100.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]

    # Seed 8,000 t of 2.0 g/t gold ore onto Stockpile 1
    sp = w.layout.dumps[1]
    sp.place(8000.0 / w.sim.density * w.sim.swell, tonnes=8000.0, gold_g=16000.0)
    w.sim.dug_t = 8000.0
    w.sim.dumped_t = 8000.0
    w.sim.ore_dumped_t = 8000.0
    w.sim.gold_dug_g = 16000.0
    w.sim.gold_ore_g = 16000.0

    # 1) No conveyor -> plant cannot process ore
    w.advance(3600.0)
    assert w.layout.plants[1].state == "needs_conveyor"
    assert w.sim.ore_processed_t == pytest.approx(0.0)

    # 2) Build Ore Conveyor (auto-route), still no Slurry Pipeline -> blocked on pipeline
    r_cv = tools.propose_conveyor(w)
    assert r_cv["ok"]
    r_cv_b = tools.confirm_build(w)
    assert r_cv_b["ok"] and r_cv_b["type"] == "conveyor"
    assert r_cv_b["capex_usd"] > 0.0
    w.advance(3600.0)
    assert w.layout.plants[1].state == "needs_pipeline"
    assert w.sim.ore_processed_t == pytest.approx(0.0)

    # 3) Build Slurry & Reclaim Pipeline (manual waypoints Plant -> TSF) -> plant runs!
    r_pp = tools.propose_pipeline(w, points=[[180.0, 120.0], [120.0, 120.0]])
    assert r_pp["ok"]
    r_pp_b = tools.confirm_build(w)
    assert r_pp_b["ok"] and r_pp_b["type"] == "pipeline"
    assert r_pp_b["capex_usd"] == pytest.approx(60.0 * w.cfg["economics"]["pipeline_capex_usd_m"])

    w.advance(86400.0)
    assert w.layout.plants[1].state == "running"
    assert w.sim.ore_processed_t == pytest.approx(4000.0, abs=1e-6)
    assert w.layout.tsfs[1].solids_t == pytest.approx(4000.0, abs=1e-6)
    mb = w.sim.mass_balance()
    wb = w.sim.water_balance()
    assert mb["ore_mass_error_t"] == pytest.approx(0.0, abs=1e-6)
    assert mb["gold_balance_error_g"] == pytest.approx(0.0, abs=1e-6)
    assert wb["solids_balance_error_t"] == pytest.approx(0.0, abs=1e-6)
    assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)

    econ = w.sim.economics()
    assert econ["conveyor_capex_usd"] == pytest.approx(r_cv_b["capex_usd"])
    assert econ["pipeline_capex_usd"] == pytest.approx(r_pp_b["capex_usd"])


def test_heap_leach_runs_with_conveyor_only_no_tsf_pipeline_needed():
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert tools.propose_stockpile(w, x=300.0, y=100.0, width=80.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_plant(w, x=180.0, y=100.0, width=60.0, length=40.0, route="heap_leach", throughput_tpd=8000.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    sp = w.layout.dumps[1]
    sp.place(5000.0 / w.sim.density * w.sim.swell, tonnes=5000.0, gold_g=10000.0)
    w.sim.dug_t = w.sim.dumped_t = w.sim.ore_dumped_t = 5000.0
    w.sim.gold_dug_g = w.sim.gold_ore_g = 10000.0

    # Needs conveyor first
    w.advance(3600.0)
    assert w.layout.plants[1].state == "needs_conveyor"

    # Connect conveyor only -> heap leach generates zero slurry, so it runs without a TSF pipeline
    assert tools.propose_conveyor(w)["ok"]
    assert tools.confirm_build(w)["ok"]
    w.advance(12 * 3600.0)
    assert w.layout.plants[1].state == "running"
    assert w.sim.ore_processed_t == pytest.approx(4000.0, abs=1e-6)
    assert w.sim.tailings_solids_t == pytest.approx(0.0)


def test_buy_second_excavator_doubles_throughput_and_tracks_capex():
    cfg = merged(load_config(), {"scenario": {"start": "demo"}, "trucks": {"count": 10}})
    w1 = World(cfg)
    w2 = World(cfg)

    r_ex = tools.buy_equipment(w2, "excavator", 1)
    assert r_ex["ok"]
    assert w2.sim.excavator_count == 2
    assert r_ex["capex_usd"] == pytest.approx(cfg["economics"]["excavator_capex_usd"])
    assert len(w2.sim.excavator_poses()) == 2

    # Run both for 4 hours with 10 trucks: 2 excavators must comfortably beat single-excavator bottleneck
    w1.advance(4 * 3600.0)
    w2.advance(4 * 3600.0)
    assert w2.sim.dumped_t > 1.5 * w1.sim.dumped_t
    assert abs(w2.sim.mass_balance()["error_t"]) < 1e-6


def test_buy_truck_bucket_upgrade_plant_expansion_and_save_roundtrip(tmp_path):
    w = World(merged(load_config(), {"scenario": {"start": "demo"}}))
    assert tools.propose_plant(w, x=150.0, y=340.0, width=60.0, length=40.0, route="cil", throughput_tpd=4000.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_stockpile(w, x=230.0, y=340.0, width=60.0, length=50.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_tsf(w, x=40.0, y=310.0, width=80.0, length=60.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_conveyor(w)["ok"] and tools.confirm_build(w)["ok"]
    assert tools.propose_pipeline(w)["ok"] and tools.confirm_build(w)["ok"]

    t0 = w.sim.active_trucks
    assert "Purchased 2 haul truck" in run_command(w, "buy truck 2")
    assert w.sim.active_trucks == t0 + 2

    b0 = w.sim.bucket_t
    p0 = w.sim.pass_time_s
    assert "Tier 1" in run_command(w, "upgrade bucket")
    assert w.sim.bucket_upgrade_level == 1
    assert w.sim.bucket_t == pytest.approx(b0 * 1.25)
    assert w.sim.pass_time_s == pytest.approx(p0 * 0.90)

    assert "6,000 t/day" in run_command(w, "upgrade plant 2000")
    assert w.layout.plants[1].throughput_tpd == pytest.approx(6000.0)

    # Insufficient funds check
    w.sim.set_budget(0.0)
    res_fail = tools.buy_equipment(w, "excavator", 1)
    assert res_fail["ok"] is False
    assert "Insufficient cash" in res_fail["message"]

    # Save & load preserves conveyors, pipelines, excavator_count, bucket_upgrade_level, equipment_capex_usd
    w.sim.set_budget(50_000_000.0)
    assert tools.buy_equipment(w, "excavator", 1)["ok"]
    save_mod.save_project(w, "capex_roundtrip", saves_dir=tmp_path)
    w2 = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    save_mod.load_project(w2, "capex_roundtrip", saves_dir=tmp_path)

    assert w2.sim.excavator_count == 2
    assert w2.sim.bucket_upgrade_level == 1
    assert w2.sim.equipment_capex_usd == pytest.approx(w.sim.equipment_capex_usd)
    assert len(w2.layout.conveyors) == 1
    assert len(w2.layout.pipelines) == 1


def test_conveyor_live_telemetry_in_layout_and_describe_mine():
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert tools.propose_pit(w, cx=195.0, cy=185.0, width=80.0, length=80.0, depth=25.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=340.0, y=260.0, width=80.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_stockpile(w, x=340.0, y=130.0, width=80.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_plant(w, x=200.0, y=290.0, width=60.0, length=40.0, route="cil", throughput_tpd=4800.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_tsf(w, x=40.0, y=260.0, width=100.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, [[240.0, 185.0], [295.0, 185.0], [295.0, 300.0], [335.0, 300.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, [[295.0, 185.0], [335.0, 170.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_conveyor(w)["ok"] and tools.confirm_build(w)["ok"]
    assert tools.propose_pipeline(w)["ok"] and tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, 1, 1, stockpile_id=2)["ok"]

    # Run 2 days so ore is stockpiled and conveyor feeds plant at 200 t/h (4,800 t/d)
    w.advance(2 * 86400.0)
    cv = w.sim.layout()["conveyors"][0]
    assert cv["state"] == "running"
    assert cv["rate_tpd"] == pytest.approx(4800.0)
    assert cv["rate_tph"] == pytest.approx(200.0)
    assert cv["utilization_pct"] > 0.0
    assert cv["ore_conveyed_t"] > 0.0
    assert cv["belt_speed_m_s"] > 0.0
    assert cv["power_kw"] > 15.0

    desc = tools.describe_mine(w)["message"]
    assert "200.0 t/h" in desc
    assert "4,800 t/d" in desc
    assert "conveyed" in desc


def test_browser_capex_and_conveyor_pipeline_ui(bare_client):
    c, _ = bare_client
    html = c.get("/").content.decode("utf-8")
    for elem in (
        'data-tool="conveyor"',
        'data-tool="pipeline"',
        'id="btn-link-autoroute"',
        'id="capex-shop"',
        'id="btn-buy-excavator"',
        'id="btn-buy-truck"',
        'id="btn-buy-bucket"',
        'id="btn-buy-plant-exp"',
        'id="chk-seq-process"',
    ):
        assert elem in html
