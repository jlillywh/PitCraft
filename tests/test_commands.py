import json

import pytest

from mine.commands import run_command
from mine.world import World


@pytest.fixture
def world(cfg):
    return World(cfg)


def test_start_pause_speed(world):
    assert "Running" in run_command(world, "start")
    assert world.running
    run_command(world, "speed 300")
    assert world.speed == 300
    run_command(world, "speed 999999")
    assert world.speed == world.cfg["simulation"]["max_speed"]
    run_command(world, "pause")
    assert not world.running


def test_tick_only_advances_when_running(world):
    world.tick(0.5)
    assert world.sim.now == 0
    run_command(world, "start")
    run_command(world, "speed 100")
    world.tick(0.5)
    assert world.sim.now == pytest.approx(50)
    world.tick(10.0)  # real_dt is clamped to 1 s
    assert world.sim.now == pytest.approx(150)


def test_fleet_commands(world):
    run_command(world, "trucks 6")
    assert world.sim.active_trucks == 6
    run_command(world, "remove truck 2")
    assert world.sim.active_trucks == 4
    run_command(world, "add truck")
    assert world.sim.active_trucks == 5


def test_advance_and_status(world):
    run_command(world, "advance 2 h")
    assert world.sim.now == pytest.approx(7200)
    assert "dug" in run_command(world, "status")
    assert abs(world.sim.mass_balance()["error_t"]) < 1e-6
    reply = run_command(world, "skip 1 d")
    assert world.sim.now == pytest.approx(7200 + 86400)
    assert "Day 2" in reply
    run_command(world, "advance 1 w")
    assert world.sim.now == pytest.approx(7200 + 8 * 86400)


def test_pit_resize_resets_scenario(world):
    before = world.scenario
    run_command(world, "advance 30 min")
    reply = run_command(world, "pit 100 50 20")
    assert "reset" in reply.lower()
    assert world.scenario == before + 1
    assert world.sim.now == 0
    x, y, w, l = world.sim.pit.rect
    assert (w, l, world.sim.pit.depth) == (100, 50, 20)
    lx, ly = world.cfg["haul_route"]["points_m"][0]
    assert x + w == pytest.approx(lx - 5) and y + l / 2 == pytest.approx(ly)


def test_bad_commands_do_not_crash(world):
    assert "Unknown" in run_command(world, "dance")
    assert "Bad arguments" in run_command(world, "speed fast")
    assert "between" in run_command(world, "trucks 500")
    assert "off the map" in run_command(world, "pit 200 100")
    assert run_command(world, "   ") == ""


def test_http_endpoints(monkeypatch, cfg):
    import django
    django.setup()
    from django.test import Client

    import mine.world as mw
    monkeypatch.setattr(mw, "_world", World(cfg))
    c = Client(enforce_csrf_checks=False)
    assert c.get("/").status_code == 200
    full = c.get("/api/state").json()
    assert full["terrain"]["nx"] == cfg["terrain"]["width_m"]
    assert "heights_b64" in full["terrain"] and full["layout"]["route"]
    r = c.post("/api/command", json.dumps({"text": "start"}), content_type="application/json").json()
    assert r["reply"] == "Running."
    s = c.post("/api/tick", json.dumps({"real_dt": 1.0}), content_type="application/json").json()
    assert s["time"] > 0 and len(s["trucks"]) == cfg["trucks"]["count"]
    assert c.post("/api/tick", "nope", content_type="application/json").status_code == 400
