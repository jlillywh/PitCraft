"""Tests for topsoil stripping, free-dig overburden, facility sequencing gates, mass balance, and UI."""
import shutil
import subprocess
from pathlib import Path

import django
import pytest

import mine.world as mw
from mine import save as save_mod, tools
from mine.commands import run_command
from mine.config import load_config, merged
from mine.world import World

ROOT = Path(__file__).resolve().parent.parent
APP_JS = ROOT / "web" / "static" / "web" / "js" / "app.js"
APP_CSS = ROOT / "web" / "static" / "web" / "css" / "app.css"


@pytest.fixture
def bare_client(monkeypatch):
    django.setup()
    from django.test import Client

    world = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    monkeypatch.setattr(mw, "_world", world)
    return Client(enforce_csrf_checks=False), world


def test_topsoil_and_overburden_facility_prerequisites_and_balances():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}, "blasting": {"auto_blast": False}})
    w = World(cfg)

    # 1. Build a 80x60x15 m pit (4,800 m2 footprint -> 2,400 bank m3 of 0.5 m topsoil)
    assert tools.propose_pit(w, x=80.0, y=160.0, width=80.0, length=60.0, depth=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]

    # Pre-strip gate blocks blasting when require_prestrip=True
    r_blk = tools.blast(w, pit_id=1, require_prestrip=True)
    assert r_blk["ok"] is False
    assert "topsoil" in r_blk["message"].lower()

    # Cannot strip topsoil without a Topsoil Stockpile
    r_no_pile = tools.strip_topsoil(w, pit_id=1)
    assert r_no_pile["ok"] is False
    assert "topsoil stockpile" in r_no_pile["message"].lower()

    # Build Topsoil Stockpile 1 (no road yet -> still blocked!)
    assert tools.propose_topsoil_stockpile(w, x=220.0, y=260.0, width=60.0, length=50.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    r_no_road = tools.strip_topsoil(w, pit_id=1)
    assert r_no_road["ok"] is False
    assert "haul road" in r_no_road["message"].lower()

    # Connect Pit 1 to Topsoil Stockpile 1 with a haul road -> Strip Topsoil succeeds with 0 kg explosives!
    assert tools.propose_haul_road(w, [[165.0, 190.0], [215.0, 285.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    r_ts = tools.strip_topsoil(w, pit_id=1)
    assert r_ts["ok"] is True
    assert r_ts["explosives_kg"] == 0.0
    assert r_ts["bank_m3"] == pytest.approx(80.0 * 60.0 * 0.5)
    assert r_ts["tonnes"] == pytest.approx(80.0 * 60.0 * 0.5 * 1.6)
    assert r_ts["loose_m3"] == pytest.approx(80.0 * 60.0 * 0.5 * 1.25)

    # Cannot strip topsoil twice
    assert tools.strip_topsoil(w, pit_id=1)["ok"] is False

    # Verify exact topsoil mass & volume balance and pit volume conservation
    mb = w.sim.mass_balance()
    assert mb["topsoil_balance_error_t"] == pytest.approx(0.0, abs=1e-6)
    assert mb["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-6)
    ts_pile = w.layout.dumps[1]
    assert ts_pile.kind == "topsoil"
    assert w.sim.terrain.volume_change(ts_pile.cells) == pytest.approx(r_ts["loose_m3"], abs=0.05)
    assert -w.sim.terrain.volume_change(w.layout.pits[1].cells) == pytest.approx(r_ts["bank_m3"], abs=0.05)
    assert w.sim.explosives_kg == pytest.approx(0.0)

    # 2. Cannot strip overburden without a Waste Dump + connecting Haul Road
    r_no_dump = tools.strip_overburden(w, pit_id=1)
    assert r_no_dump["ok"] is False
    assert "waste dump" in r_no_dump["message"].lower()

    assert tools.propose_dump(w, x=320.0, y=100.0, width=100.0, length=100.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"] is False  # no road to waste dump yet

    assert tools.propose_haul_road(w, [[165.0, 190.0], [315.0, 150.0]])["ok"]
    assert tools.confirm_build(w)["ok"]

    # Free-dig Bench 1 overburden -> ZERO explosives, ready for excavator & trucks!
    r_ob = tools.strip_overburden(w, pit_id=1)
    assert r_ob["ok"] is True
    assert r_ob["explosives_kg"] == 0.0
    assert r_ob["bank_m3"] == pytest.approx(80.0 * 60.0 * 4.5)  # 5 m bench minus 0.5 m topsoil
    assert w.sim.explosives_kg == pytest.approx(0.0)

    # Assign excavator and mine the entire free-dig overburden bench with 0 kg explosives!
    assert tools.assign_excavator(w, 1, 2)["ok"]
    w.advance(40 * 3600)
    assert w.sim.explosives_kg == pytest.approx(0.0)
    assert w.sim.dumped_t == pytest.approx(r_ob["bank_m3"] * w.sim.density, abs=1.0)
    assert w.layout.pits[1].bench == 1  # now on Bench 2 (bedrock), waiting for a blast!

    mb2 = w.sim.mass_balance()
    assert mb2["error_t"] == pytest.approx(0.0, abs=1e-6)
    assert mb2["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-6)
    assert mb2["topsoil_balance_error_t"] == pytest.approx(0.0, abs=1e-6)


def test_overburden_blocked_before_topsoil_and_typed_commands_save_roundtrip(tmp_path):
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    w.add_click(120.0, 200.0)
    assert "proposed pit" in run_command(w, "pit here 60 60 15").lower()
    assert "built pit 1" in run_command(w, "confirm").lower()

    w.add_click(360.0, 150.0)
    assert "proposed dump" in run_command(w, "dump here 80 80").lower()
    assert "built dump 1" in run_command(w, "confirm").lower()

    w.clear_clicks()
    w.add_click(155.0, 200.0)
    w.add_click(315.0, 150.0)
    assert "proposed haul road" in run_command(w, "road").lower()
    assert "built haul road 1" in run_command(w, "confirm").lower()

    # Overburden is blocked until topsoil is stripped first
    r_ob_early = run_command(w, "strip overburden")
    assert "topsoil" in r_ob_early.lower()

    # Build topsoil pile via typed command + road, strip topsoil, then strip overburden
    w.clear_clicks()
    w.add_click(240.0, 300.0)
    assert "proposed topsoil stockpile" in run_command(w, "topsoil here 60 50").lower()
    assert "built topsoil stockpile 2" in run_command(w, "confirm").lower()

    w.clear_clicks()
    w.add_click(155.0, 200.0)
    w.add_click(205.0, 300.0)
    run_command(w, "road")
    run_command(w, "confirm")

    assert "stripped" in run_command(w, "strip topsoil").lower()
    assert "released" in run_command(w, "strip overburden").lower()

    # Save & load preserves topsoil & free-dig state
    save_mod.save_project(w, "prestrip_test", saves_dir=tmp_path)
    w2 = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    save_mod.load_project(w2, "prestrip_test", saves_dir=tmp_path)

    assert w2.layout.pits[1].topsoil_stripped is True
    assert w2.layout.pits[1].overburden_free_dig_done is True
    assert w2.sim.topsoil_stripped_t == pytest.approx(w.sim.topsoil_stripped_t)
    assert w2.sim.free_dig_bank_m3 == pytest.approx(w.sim.free_dig_bank_m3)
    assert w2.sim.mass_balance()["topsoil_balance_error_t"] == pytest.approx(0.0, abs=1e-6)


def test_browser_prestrip_ui_and_readiness(bare_client):
    c, _ = bare_client
    html = c.get("/").content.decode("utf-8")
    for token in (
        'data-tool="topsoil"',
        'id="readiness-box"',
        'id="chk-seq-drill"',
        'id="chk-seq-topsoil-fac"',
        'id="chk-seq-topsoil-strip"',
        'id="chk-seq-ob"',
        'id="chk-seq-assign"',
        'id="btn-strip-topsoil"',
        'id="btn-strip-ob"',
        'id="s-topsoil-t"',
        'id="s-freedig-m3"',
    ):
        assert token in html

    st = c.get("/api/state").json()["stats"]
    assert "readiness" in st
    assert st["readiness"]["topsoil_stripped"] is False

    css = APP_CSS.read_text(encoding="utf-8")
    assert "#readiness-box" in css
    assert "#btn-strip-topsoil" in css

    js = APP_JS.read_text(encoding="utf-8")
    for token in ("TOPSOIL_PILE", "propose_topsoil_stockpile", "strip_topsoil", "strip_overburden", "require_prestrip"):
        assert token in js

    node = shutil.which("node")
    if node is not None:
        proc = subprocess.run(
            [node, "--input-type=module", "--check"],
            stdin=APP_JS.open("rb"),
            capture_output=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")


def test_assign_excavator_aligns_pit_start_to_haul_road_not_topsoil_road():
    """When a topsoil road touches the WEST side first and the main haul road touches the EAST side,
    assign_excavator aligns loading_point & excavator start to the EAST haul road entrance."""
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert tools.propose_pit(w, x=155.0, y=150.0, width=90.0, length=80.0, depth=20.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_topsoil_stockpile(w, x=50.0, y=155.0, width=70.0, length=60.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=330.0, y=200.0, width=90.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]

    # Build WEST topsoil road first (initially sets pit loading_point on WEST edge x=150)
    assert tools.propose_haul_road(w, [[150.0, 185.0], [125.0, 185.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert w.layout.loading_points[1][0] == pytest.approx(150.0)

    # Build EAST main haul road to waste dump
    assert tools.propose_haul_road(w, [[250.0, 190.0], [325.0, 220.0]])["ok"]
    assert tools.confirm_build(w)["ok"]

    # Strip topsoil first (must still allow re-aligning dig start before digging begins!)
    assert tools.strip_topsoil(w, pit_id=1)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]

    # Assign fleet: pit loading_point & excavator must now anchor at EAST haul road (x=250)
    assert tools.assign_excavator(w, pit_id=1, dump_id=2)["ok"]
    assert w.layout.loading_points[1][0] == pytest.approx(250.0)
    ex = w.sim.excavator_pose()
    assert ex is not None
    assert ex["x"] > 235.0  # right inside the EAST rim entrance, NOT the west side (155)
    assert w.sim.explosives_kg == pytest.approx(0.0)
    assert w.sim.mass_balance()["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-6)


def test_progressive_simulated_topsoil_stripping_with_dozers_loader_and_trucks():
    """Simulated topsoil stripping runs progressively at 1x default speed with dozers, loader,
    and haul trucks while keeping exact 0.0 topsoil & pit volume balance at every instant."""
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert w.speed == pytest.approx(1.0)

    assert tools.propose_pit(w, x=155.0, y=150.0, width=90.0, length=80.0, depth=20.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_topsoil_stockpile(w, x=50.0, y=155.0, width=70.0, length=60.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=330.0, y=200.0, width=90.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, [[150.0, 185.0], [125.0, 185.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, [[250.0, 190.0], [325.0, 220.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=2)["ok"]

    # Start progressive simulated stripping -> NOT instant teleport!
    r = tools.strip_topsoil(w, pit_id=1, simulated=True)
    assert r["ok"] is True
    assert r["simulated"] is True
    assert w.running is True
    assert w.layout.pits[1].topsoil_stripped is False
    snap0 = w.sim.topsoil_ops_snapshot()
    assert snap0 is not None and snap0["active"] is True
    assert len(snap0["dozers"]) == 2
    assert snap0["loader"] is not None
    assert len(snap0["trucks"]) == 2

    # Advance 25 minutes -> partial progressive stripping, 0 kg explosives, rock untouched, exact balance!
    w.advance(25 * 60)
    snap_mid = w.sim.topsoil_ops_snapshot()
    assert snap_mid is not None and 0.05 < snap_mid["progress"] < 0.95
    assert w.sim.dug_t == pytest.approx(0.0)
    assert w.sim.explosives_kg == pytest.approx(0.0)
    mb_mid = w.sim.mass_balance()
    assert mb_mid["topsoil_balance_error_t"] == pytest.approx(0.0, abs=1e-6)
    assert mb_mid["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-6)

    # Advance 5 hours -> finishes cleanly and demobilizes topsoil crew
    w.advance(5 * 3600)
    assert w.layout.pits[1].topsoil_stripped is True
    assert w.sim.topsoil_ops_snapshot() is None
    assert w.sim.explosives_kg == pytest.approx(0.0)
    assert w.layout.dumps[1].placed_tonnes == pytest.approx(90.0 * 80.0 * 0.5 * 1.6, rel=1e-4)
    mb_end = w.sim.mass_balance()
    assert mb_end["topsoil_balance_error_t"] == pytest.approx(0.0, abs=1e-6)
    assert mb_end["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-6)
