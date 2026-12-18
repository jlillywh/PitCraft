"""Tests for blast dust plume VFX hooks and project save/load round-trips."""
import json
import shutil
import subprocess
from pathlib import Path

import django
import pytest

import mine.save as save_mod
import mine.world as mw
from mine import tools
from mine.commands import run_command
from mine.config import load_config, merged
from mine.world import World

ROOT = Path(__file__).resolve().parent.parent
APP_JS = ROOT / "web" / "static" / "web" / "js" / "app.js"


def test_save_and_load_roundtrip_preserves_all_balances_mid_haul(tmp_path):
    cfg = merged(load_config(), {"scenario": {"start": "bare"}, "terrain": {"dem_path": "sample"}})
    w = World(cfg)

    # Build a full mine on the sample DEM: drillhole, pit, dump, stockpile, plant, TSF, roads
    assert tools.drill(w, x=180.0, y=180.0, depth_m=50.0)["ok"]
    assert tools.propose_pit(w, cx=180.0, cy=180.0, width=80.0, length=80.0, depth=20.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=360.0, y=250.0, width=90.0, length=90.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_stockpile(w, x=360.0, y=70.0, width=80.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_plant(w, x=250.0, y=310.0, width=60.0, length=40.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_tsf(w, x=20.0, y=270.0, width=100.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, [[225.0, 180.0], [300.0, 180.0], [355.0, 295.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, [[300.0, 180.0], [355.0, 110.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, 1, 1, stockpile_id=2)["ok"]

    # Run 36 hours so pit, dump, stockpile, plant, TSF, and trucks are all active mid-haul
    w.advance(36 * 3600.0)
    mb_before = w.sim.mass_balance()
    wb_before = w.sim.water_balance()
    stats_before = w.sim.stats()

    # Save into tmp_path
    info = save_mod.save_project(w, "Gold Project #1", saves_dir=tmp_path)
    assert info["name"] == "Gold_Project_1"
    listed = save_mod.list_projects(saves_dir=tmp_path)
    assert len(listed) == 1 and listed[0]["name"] == "Gold_Project_1"

    # Load into a brand-new bare world
    w2 = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    loaded = save_mod.load_project(w2, "Gold Project #1", saves_dir=tmp_path)
    assert loaded["sim_time_s"] == pytest.approx(36 * 3600.0)
    assert w2.running is False

    # Verify immediate restored state and balances match
    mb_after = w2.sim.mass_balance()
    wb_after = w2.sim.water_balance()
    assert mb_after["dug_t"] == pytest.approx(mb_before["dug_t"], abs=1e-6)
    assert mb_after["dumped_t"] == pytest.approx(mb_before["dumped_t"], abs=1e-6)
    assert mb_after["on_trucks_t"] == pytest.approx(mb_before["on_trucks_t"], abs=1e-6)
    assert mb_after["error_t"] == pytest.approx(0.0, abs=1e-6)
    assert mb_after["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-6)
    assert mb_after["gold_balance_error_g"] == pytest.approx(0.0, abs=1e-6)
    assert wb_after["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)
    assert wb_after["solids_balance_error_t"] == pytest.approx(0.0, abs=1e-6)
    assert len(w2.layout.drillholes) == 1
    assert len(w2.layout.plants) == 1
    assert len(w2.layout.tsfs) == 1
    assert w2.sim.stats()["ore_processed_t"] == pytest.approx(stats_before["ore_processed_t"], abs=0.2)

    # Continue running for another 24 hours after load: everything keeps working and closes cleanly!
    w2.advance(24 * 3600.0)
    mb_cont = w2.sim.mass_balance()
    wb_cont = w2.sim.water_balance()
    assert mb_cont["dug_t"] > mb_before["dug_t"]
    assert mb_cont["error_t"] == pytest.approx(0.0, abs=1e-6)
    assert mb_cont["ore_mass_error_t"] == pytest.approx(0.0, abs=1e-6)
    assert mb_cont["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-6)
    assert mb_cont["gold_balance_error_g"] == pytest.approx(0.0, abs=1e-6)
    assert wb_cont["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)
    assert wb_cont["solids_balance_error_t"] == pytest.approx(0.0, abs=1e-6)


def test_http_save_load_endpoints_and_ui_elements(monkeypatch, tmp_path):
    django.setup()
    from django.test import Client

    monkeypatch.setattr(save_mod, "SAVES_DIR", tmp_path)
    world = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    monkeypatch.setattr(mw, "_world", world)
    c = Client(enforce_csrf_checks=False)

    # Check HTML has Save/Load panel and JS has blast plume VFX + syntax valid
    html = c.get("/").content.decode("utf-8")
    for elem in ("btn-save", "save-panel", "inp-save-name", "btn-save-go", "sel-load-name", "btn-load-go"):
        assert f'id="{elem}"' in html
    js = APP_JS.read_text(encoding="utf-8")
    assert "triggerBlastPlume" in js and "updateBlastEffects" in js

    node = shutil.which("node")
    if node is not None:
        proc = subprocess.run([node, "--input-type=module", "--check"], stdin=APP_JS.open("rb"), capture_output=True)
        assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")

    # Build a pit, save via HTTP, reset, load via HTTP
    tools.propose_pit(world, cx=150, cy=150, width=80, length=80, depth=20)
    tools.confirm_build(world)
    r_save = c.post("/api/save", json.dumps({"name": "demo_save"}), content_type="application/json").json()
    assert r_save["ok"] is True
    assert r_save["name"] == "demo_save"

    r_list = c.get("/api/saves").json()
    assert [s["name"] for s in r_list["saves"]] == ["demo_save"]

    run_command(world, "reset")
    assert len(world.layout.pits) == 0

    r_load = c.post("/api/load", json.dumps({"name": "demo_save"}), content_type="application/json").json()
    assert r_load["ok"] is True
    assert r_load["reset"] is True
    assert len(world.layout.pits) == 1

    # Typed commands save / saves / load also work
    assert "saved project 'typed_save'" in run_command(world, "save typed_save").lower()
    assert "typed_save" in run_command(world, "saves")
    run_command(world, "reset")
    assert "loaded project 'typed_save'" in run_command(world, "load typed_save").lower()
    assert len(world.layout.pits) == 1


def test_save_load_preserves_phase8_polymetallic_and_paf_ard(tmp_path):
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert tools.set_deposit(w, "gold_copper")["ok"]
    assert tools.propose_pit(w, cx=180.0, cy=180.0, width=80.0, length=80.0, depth=35.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=360.0, y=280.0, width=90.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_stockpile(w, x=360.0, y=60.0, width=80.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_paf_dump(w, x=360.0, y=165.0, width=80.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_plant(w, x=240.0, y=310.0, width=60.0, length=40.0, route="flotation")["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, [[225.0, 180.0], [300.0, 180.0], [355.0, 310.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, [[300.0, 180.0], [355.0, 100.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, [[300.0, 180.0], [355.0, 200.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, 1, 1, stockpile_id=2, paf_dump_id=3)["ok"]

    w.advance(96 * 3600.0)
    save_mod.save_project(w, "p8_mine", saves_dir=tmp_path)

    w2 = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    save_mod.load_project(w2, "p8_mine", saves_dir=tmp_path)
    assert w2.sim.block_model.deposit == "gold_copper"
    assert w2.layout.plants[1].route == "flotation"
    assert w2.layout.dumps[3].waste_class == "paf"
    assert w2.sim.active_paf_dump_id == 3

    w2.advance(48 * 3600.0)
    mb = w2.sim.mass_balance()
    wb = w2.sim.water_balance()
    assert mb["error_t"] == pytest.approx(0.0, abs=1e-6)
    assert mb["gold_balance_error_g"] == pytest.approx(0.0, abs=1e-6)
    assert mb["cu_balance_error_t"] == pytest.approx(0.0, abs=1e-6)
    assert wb["waste_split_error_t"] == pytest.approx(0.0, abs=1e-6)
    assert wb["acidity_balance_error_kg"] == pytest.approx(0.0, abs=1e-6)
    assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)
