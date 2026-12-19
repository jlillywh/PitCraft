import math

import pytest

from mine.commands import run_command
from mine.config import bucket_payload_t, kmh_to_ms, load_config, merged
from mine.haulage import MineSim
from mine.layout import MineLayout
from mine.terrain import Dump, Pit, Terrain
from mine.world import World

TOL = 1e-6


def test_default_config_starts_bare():
    raw_cfg = load_config()
    assert raw_cfg["scenario"]["start"] == "bare"

    world = World(raw_cfg)
    assert world.sim.trucks == []
    assert world.sim.excavator_pose() is None
    assert not world.sim.ready

    layout = world.sim.layout()
    assert layout["pits"] == []
    assert layout["dumps"] == []
    assert layout["roads"] == []
    assert layout["route"] == []


def test_bare_world_has_no_trucks_and_zero_tonnes_after_one_hour():
    world = World(load_config())
    world.running = True
    world.advance(3600.0)

    sim = world.sim
    assert sim.now == pytest.approx(3600.0)
    assert sim.trucks == []
    assert sim.active_trucks == 0
    assert sim.dug_t == 0.0
    assert sim.dumped_t == 0.0
    assert sim.loads_dumped == 0
    assert sim.mass_balance()["error_t"] == 0.0
    assert sim.terrain.volume_change() == 0.0

    snap = sim.snapshot()
    assert snap["trucks"] == []
    assert snap["excavator"] is None
    assert snap["stats"]["tonnes_dug"] == 0.0
    assert snap["stats"]["tonnes_dumped"] == 0.0
    assert snap["stats"]["pit_progress"] == 0.0
    assert snap["layout"]["pits"] == []
    assert snap["layout"]["dumps"] == []
    assert snap["layout"]["roads"] == []


def test_from_layout_does_not_run_trucks_until_assigned(cfg):
    terrain = Terrain.from_config(cfg)
    layout = MineLayout.from_config(cfg)
    pit = Pit(terrain, 20, 40, 30, 30, depth=10, bench_height=5, start_xy=(55, 55))
    dump = Dump(terrain, 200, 40, 40, 40, lift_height=10, tip_xy=(195, 55))
    layout.add_pit(pit, loading_point=(55, 55))
    layout.add_dump(dump, tip_point=(195, 55))
    layout.add_road([(55, 55), (195, 55)])

    sim = MineSim.from_layout(cfg, terrain, layout)
    assert sim.trucks == []
    assert not sim.ready
    assert sim.excavator_pose() is None

    sim.run_for(3600.0)
    assert sim.now == pytest.approx(3600.0)
    assert sim.trucks == []
    assert sim.dug_t == 0.0
    assert sim.dumped_t == 0.0
    assert terrain.volume_change() == 0.0


def test_from_layout_uses_shortest_road_path(cfg):
    one_truck_cfg = merged(cfg, {"trucks": {"count": 1}})
    terrain = Terrain.from_config(one_truck_cfg)
    layout = MineLayout.from_config(one_truck_cfg)

    lp = (55.0, 100.0)
    tp = (155.0, 100.0)
    pit = Pit(terrain, 20, 85, 30, 30, depth=10, bench_height=5, start_xy=lp)
    dump = Dump(terrain, 160, 80, 50, 40, lift_height=10, tip_xy=tp)
    pit_id = layout.add_pit(pit, loading_point=lp)
    dump_id = layout.add_dump(dump, tip_point=tp)

    # Long detour (100 + 200 + 100 = 400 m) and shorter direct road (100 m)
    layout.add_road([lp, (55.0, 200.0), (155.0, 200.0), tp])
    layout.add_road([lp, tp])

    sim = MineSim.from_layout(one_truck_cfg, terrain, layout)
    route = sim.assign_excavator(pit_id, dump_id)
    assert route.length == pytest.approx(100.0)
    assert sim.ready
    assert len(sim.trucks) == 1

    # Verify cycle time matches the 100 m shortest path, not the 400 m detour.
    tk = one_truck_cfg["trucks"]
    b = bucket_payload_t(one_truck_cfg)
    passes = 1
    while passes * b < tk["payload_t"] - 0.5 * b:
        passes += 1
    haul_s = 100.0 / kmh_to_ms(tk["speed_loaded_kmh"])
    ret_s = 100.0 / kmh_to_ms(tk["speed_empty_kmh"])
    ct = tk["spot_time_s"] + passes * one_truck_cfg["excavator"]["pass_time_s"] + haul_s + tk["dump_time_s"] + ret_s

    sim.run_for(2 * ct - ret_s + 1.0)
    assert sim.loads_dumped == 2

    # Mass and volume balance close.
    mb = sim.mass_balance()
    assert abs(mb["error_t"]) < TOL
    pit_removed = -terrain.volume_change(pit.cells)
    dump_added = terrain.volume_change(dump.cells)
    assert pit_removed * sim.density == pytest.approx(mb["dug_t"], abs=1e-4)
    assert dump_added == pytest.approx(mb["dumped_t"] / sim.density * sim.swell, abs=1e-4)


def test_from_layout_unconnected_pit_and_dump_rejected(cfg):
    terrain = Terrain.from_config(cfg)
    layout = MineLayout.from_config(cfg)
    pit_id = layout.add_pit(
        Pit(terrain, 20, 40, 30, 30, depth=10, bench_height=5, start_xy=(55, 55)),
        loading_point=(55, 55),
    )
    dump_id = layout.add_dump(
        Dump(terrain, 250, 40, 40, 40, lift_height=10, tip_xy=(245, 55)),
        tip_point=(245, 55),
    )
    layout.add_road([(55, 55), (100, 55)])
    layout.add_road([(200, 55), (245, 55)])

    sim = MineSim.from_layout(cfg, terrain, layout)
    with pytest.raises(ValueError, match="No road connects"):
        sim.assign_excavator(pit_id, dump_id)
    assert sim.trucks == []
    assert not sim.ready


def test_demo_world_matches_phase1_numbers():
    demo_cfg = merged(load_config(), {"scenario": {"start": "demo"}})
    world = World(demo_cfg)
    direct_sim = MineSim(demo_cfg)

    world.advance(2 * 3600.0)
    direct_sim.run_for(2 * 3600.0)

    assert world.sim.dug_t == pytest.approx(direct_sim.dug_t)
    assert world.sim.dumped_t == pytest.approx(direct_sim.dumped_t)
    assert world.sim.loads_dumped == direct_sim.loads_dumped
    assert abs(world.sim.mass_balance()["error_t"]) < TOL

    lay = world.sim.layout()
    assert len(lay["pits"]) == 1
    assert len(lay["dumps"]) == 1
    assert len(lay["roads"]) == 1
    assert lay["pits"][0]["rect"] == [
        demo_cfg["pit"]["x_m"], demo_cfg["pit"]["y_m"],
        demo_cfg["pit"]["width_m"], demo_cfg["pit"]["length_m"],
    ]
    assert lay["dumps"][0]["rect"] == [
        demo_cfg["dump"]["x_m"], demo_cfg["dump"]["y_m"],
        demo_cfg["dump"]["width_m"], demo_cfg["dump"]["length_m"],
    ]
    assert lay["roads"][0] == demo_cfg["haul_route"]["points_m"]


def test_layout_returns_lists_for_multiple_pits_dumps_and_roads(cfg):
    terrain = Terrain.from_config(cfg)
    layout = MineLayout.from_config(cfg)
    p1 = layout.add_pit(Pit(terrain, 10, 10, 30, 30, 10, 5, (45, 25)), loading_point=(45, 25))
    p2 = layout.add_pit(Pit(terrain, 10, 100, 40, 20, 15, 5, (55, 110)), loading_point=(55, 110))
    d1 = layout.add_dump(Dump(terrain, 250, 10, 50, 50, 10, (245, 35)), tip_point=(245, 35))
    d2 = layout.add_dump(Dump(terrain, 250, 100, 60, 40, 8, (245, 120)), tip_point=(245, 120))
    layout.add_road([(45, 25), (245, 35)])
    layout.add_road([(55, 110), (245, 120)])

    sim = MineSim.from_layout(cfg, terrain, layout)
    lay = sim.layout()
    assert [p["id"] for p in lay["pits"]] == [p1, p2]
    assert [d["id"] for d in lay["dumps"]] == [d1, d2]
    assert len(lay["roads"]) == 2
    assert lay["pits"][0]["loading_point"] == [45.0, 25.0]
    assert lay["dumps"][1]["tip_point"] == [245.0, 120.0]


def test_bare_world_commands_and_http_state(monkeypatch):
    import django
    django.setup()
    from django.test import Client

    import mine.world as mw
    bare_world = World(load_config())
    assert "No active haulage loop" in run_command(bare_world, "trucks 3")
    assert bare_world.sim.trucks == []

    monkeypatch.setattr(mw, "_world", bare_world)
    c = Client(enforce_csrf_checks=False)
    full = c.get("/api/state").json()
    assert full["layout"]["pits"] == []
    assert full["layout"]["dumps"] == []
    assert full["layout"]["roads"] == []
    assert full["trucks"] == []
    assert full["excavator"] is None


def test_route_between_connects_roads_on_different_pit_sides(cfg):
    terrain = Terrain.from_config(cfg)
    layout = MineLayout.from_config(cfg)
    pit_id = layout.add_pit(
        Pit(terrain, 160, 160, 70, 65, depth=20, bench_height=5, start_xy=(195, 155)),
        loading_point=(195, 155),  # south side
    )
    topsoil_id = layout.add_dump(
        Dump(terrain, 170, 90, 50, 40, lift_height=5, tip_xy=(195, 135), kind="topsoil"),
        tip_point=(195, 135),
    )
    waste_id = layout.add_dump(
        Dump(terrain, 290, 240, 60, 60, lift_height=10, tip_xy=(285, 260), kind="waste"),
        tip_point=(285, 260),
    )
    # Road 1 connects south side of pit to topsoil pile; Road 2 connects east side of pit to waste dump
    layout.add_road([(195, 155), (195, 135)])
    layout.add_road([(235, 195), (285, 260)])

    assert layout.route_between(pit_id, topsoil_id) is not None
    assert layout.route_between(pit_id, waste_id) is not None
