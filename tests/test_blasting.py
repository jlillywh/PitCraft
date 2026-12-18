"""Tests for Phase 3 Task 2: Blasting."""
from __future__ import annotations

import random

import numpy as np
import pytest

from mine import tools
from mine.commands import run_command
from mine.config import bucket_payload_t, load_config, merged
from mine.haulage import MineSim
from mine.terrain import Pit, Terrain
from mine.world import World

TOL = 1e-6


def _build_mine_world(
    *,
    auto_blast: bool = False,
    pit_rect: tuple[float, float, float, float] = (60, 140, 80, 60),
    depth: float = 15.0,
    batter_angle_deg: float = 70.0,
    berm_width_m: float = 4.0,
    powder_factor: float = 0.25,
    trucks: int = 3,
) -> World:
    cfg = merged(
        load_config(),
        {
            "scenario": {"start": "bare"},
            "blasting": {
                "auto_blast": auto_blast,
                "powder_factor_kg_t": powder_factor,
            },
            "trucks": {"count": trucks},
        },
    )
    world = World(cfg)
    x, y, w, l = pit_rect
    assert tools.propose_pit(
        world,
        x=x,
        y=y,
        width=w,
        length=l,
        depth=depth,
        batter_angle_deg=batter_angle_deg,
        berm_width_m=berm_width_m,
    )["ok"]
    assert tools.confirm_build(world)["ok"]

    assert tools.propose_dump(world, x=320, y=100, width=120, length=100, lift_height=10)["ok"]
    assert tools.confirm_build(world)["ok"]

    assert tools.propose_haul_road(world, [[x + w + 5, y + l / 2], [315, 150]])["ok"]
    assert tools.confirm_build(world)["ok"]

    assert tools.assign_excavator(world, 1, 1)["ok"]
    return world


def _assert_full_ledger_closes(sim: MineSim) -> None:
    mb = sim.mass_balance()
    assert abs(mb["error_t"]) < TOL
    assert mb["pit_volume_error_m3"] < TOL

    for pid, pit in sim.mine_layout.pits.items():
        design = pit.design_volume_m3
        assert pit.in_situ_m3 >= -TOL
        assert pit.blasted_in_place_m3 >= -TOL
        assert pit.removed_bank_m3 >= -TOL
        assert pit.in_situ_m3 + pit.blasted_in_place_m3 + pit.removed_bank_m3 == pytest.approx(
            design, abs=TOL
        )
        assert -sim.terrain.volume_change(pit.cells) == pytest.approx(
            pit.removed_bank_m3, abs=1e-4
        )
        pl = mb["pits"][pid]
        assert abs(pl["error_m3"]) < TOL
        assert pl["in_situ_m3"] == pytest.approx(pit.in_situ_m3, abs=TOL)
        assert pl["blasted_in_place_m3"] == pytest.approx(pit.blasted_in_place_m3, abs=TOL)
        assert pl["dug_bank_m3"] == pytest.approx(pit.removed_bank_m3, abs=TOL)

    total_pit_removed = sum(p.removed_bank_m3 for p in sim.mine_layout.pits.values())
    total_dump_added = sum(sim.terrain.volume_change(d.cells) for d in sim.mine_layout.dumps.values())
    assert total_pit_removed * sim.density == pytest.approx(mb["dug_t"], abs=1e-4)
    assert total_dump_added == pytest.approx(mb["dumped_t"] / sim.density * sim.swell, abs=1e-4)

    assert sim.explosives_kg == pytest.approx(
        sim.blasted_bank_m3 * sim.density * sim.powder_factor, abs=TOL
    )
    st = sim.stats()
    assert st["blasted_in_place_m3"] == pytest.approx(round(mb["blasted_in_place_m3"], 1), abs=0.11)
    assert st["blasted_in_place_loose_m3"] == pytest.approx(
        round(mb["blasted_in_place_m3"] * sim.swell, 1), abs=0.11
    )
    assert st["explosives_kg"] == pytest.approx(round(sim.explosives_kg, 1), abs=0.11)


def test_blasting_config_defaults():
    cfg = load_config()
    bl = cfg["blasting"]
    assert bl["powder_factor_kg_t"] == pytest.approx(0.25)
    assert bl["default_blast_bank_m3"] == pytest.approx(20000.0)
    assert bl["auto_blast"] is True


def test_demo_always_auto_blasts_even_if_config_auto_blast_false():
    cfg_off = merged(
        load_config(),
        {"scenario": {"start": "demo"}, "blasting": {"auto_blast": False}},
    )
    sim = MineSim(cfg_off)
    assert sim.auto_blast is True

    world = World(cfg_off)
    assert world.sim.auto_blast is True

    sim.run_for(10 * 24 * 3600)
    assert sim.pit.complete
    assert sim.dumped_t == pytest.approx(194_400.0, abs=0.01)
    assert sim.blasted_bank_m3 == pytest.approx(72_000.0, abs=TOL)
    assert sim.explosives_kg == pytest.approx(194_400.0 * 0.25, abs=0.01)
    _assert_full_ledger_closes(sim)


def test_auto_blast_false_excavator_waits_and_nothing_is_dug():
    world = _build_mine_world(auto_blast=False)
    sim = world.sim
    pit = world.layout.pits[1]

    world.advance(4 * 3600)

    assert sim.dug_t == 0.0
    assert sim.dumped_t == 0.0
    assert sim.loads_dumped == 0
    assert pit.removed_bank_m3 == 0.0
    assert pit.blasted_in_place_m3 == 0.0
    assert pit.in_situ_m3 == pytest.approx(pit.design_volume_m3, abs=TOL)
    assert sim.explosives_kg == 0.0
    assert sim.terrain.volume_change() == 0.0
    assert sim.excavator_pose()["state"] == "waiting_for_blast"
    assert all(t.state == "queue" for t in sim.trucks)
    _assert_full_ledger_closes(sim)


def test_blast_5000_digs_5000_and_stops_within_one_bucket():
    world = _build_mine_world(auto_blast=False)
    sim = world.sim
    pit = world.layout.pits[1]
    bucket_bank_m3 = bucket_payload_t(world.cfg) / sim.density

    # Advance while unblasted so excavator enters waiting_for_blast
    world.advance(600.0)
    assert sim.excavator_pose()["state"] == "waiting_for_blast"
    assert pit.removed_bank_m3 == 0.0

    # Manual typed command: blast 5000 (immediate, no proposal)
    reply = run_command(world, "blast 5000")
    assert "5,000" in reply
    assert world.pending is None
    assert pit.blasted_in_place_m3 == pytest.approx(5000.0, abs=TOL)
    assert sim.explosives_kg == pytest.approx(5000.0 * sim.density * 0.25, abs=TOL)

    # Run long enough to excavate and haul all 5000 m3
    world.advance(12 * 3600)

    assert abs(pit.removed_bank_m3 - 5000.0) <= bucket_bank_m3
    assert pit.removed_bank_m3 == pytest.approx(5000.0, abs=TOL)
    assert pit.blasted_in_place_m3 == pytest.approx(0.0, abs=TOL)
    assert sim.dug_t == pytest.approx(5000.0 * sim.density, abs=1e-4)
    assert sim.dumped_t == pytest.approx(5000.0 * sim.density, abs=1e-4)
    assert sim.excavator_pose()["state"] == "waiting_for_blast"
    assert all(t.state == "queue" for t in sim.trucks)
    _assert_full_ledger_closes(sim)

    # Second blast wakes excavator immediately and digs another 5000 m3
    run_command(world, "blast 5000")
    world.advance(12 * 3600)
    assert pit.removed_bank_m3 == pytest.approx(10000.0, abs=TOL)
    assert sim.explosives_kg == pytest.approx(10000.0 * sim.density * 0.25, abs=TOL)
    _assert_full_ledger_closes(sim)

    # Turning auto-blast on finishes the entire stepped pit
    reply_on = run_command(world, "autoblast on")
    assert "enabled" in reply_on.lower()
    assert sim.auto_blast is True
    world.advance(10 * 24 * 3600)
    assert pit.complete
    assert pit.removed_bank_m3 == pytest.approx(pit.design_volume_m3, abs=TOL)
    assert sim.explosives_kg == pytest.approx(pit.design_volume_m3 * sim.density * 0.25, abs=1e-4)
    _assert_full_ledger_closes(sim)


def test_pit_ledger_closes_at_many_random_times():
    rng = random.Random(2026)

    # 1) Auto-blast stepped pit sampled at 60 random intervals through completion
    world_auto = _build_mine_world(
        auto_blast=True,
        pit_rect=(50, 120, 60, 50),
        depth=15.0,
        batter_angle_deg=70.0,
        berm_width_m=4.0,
    )
    for _ in range(60):
        world_auto.advance(rng.uniform(17.0, 2400.0))
        _assert_full_ledger_closes(world_auto.sim)

    # 2) Manual-blast pit with interleaved blasts, strip blasts, and random advances
    world_man = _build_mine_world(
        auto_blast=False,
        pit_rect=(60, 140, 80, 60),
        depth=15.0,
        batter_angle_deg=45.0,
        berm_width_m=1.0,
    )
    pit = world_man.layout.pits[1]
    assert tools.blast_strip(world_man, 1, x=80, y=155, width=20, length=20)["ok"]
    _assert_full_ledger_closes(world_man.sim)

    for step in range(40):
        if step % 5 == 2 and pit.in_situ_m3 > 0:
            tools.blast(world_man, 1, volume_m3=rng.uniform(1500.0, 6000.0))
            _assert_full_ledger_closes(world_man.sim)
        world_man.advance(rng.uniform(25.0, 1800.0))
        _assert_full_ledger_closes(world_man.sim)

    assert pit.removed_bank_m3 > 0
    assert world_man.sim.explosives_kg == pytest.approx(
        world_man.sim.blasted_bank_m3 * world_man.sim.density * 0.25, abs=TOL
    )


def test_strip_blast_only_touches_cells_inside_strip_on_current_bench():
    world = _build_mine_world(
        auto_blast=False,
        pit_rect=(60, 140, 80, 60),
        depth=15.0,
        batter_angle_deg=45.0,
        berm_width_m=1.0,
    )
    sim = world.sim
    pit = world.layout.pits[1]
    terrain = sim.terrain

    # Click two opposite corners in reverse order (NE then SW) -> [90, 110] x [155, 175]
    world.add_click(110.0, 175.0)
    world.add_click(90.0, 155.0)
    reply = run_command(world, "blast strip")
    assert "2,000" in reply  # 20 * 20 * 5 = 2,000 bank m3

    expected_cells = set(int(c) for c in terrain.cells_in_rect(90.0, 155.0, 20.0, 20.0))
    assert len(expected_cells) == 400
    assert pit.blasted_in_place_m3 == pytest.approx(2000.0, abs=TOL)

    # Check bench 0: ONLY cells inside the strip are blasted
    b0_blasted_cells = {
        int(pit.bench_orders[0][k])
        for k in np.flatnonzero(pit.bench_blasted[0] > 0)
    }
    assert b0_blasted_cells == expected_cells
    # Deeper benches must be completely untouched
    for b in range(1, pit.n_benches):
        assert float(pit.bench_blasted[b].sum()) == 0.0

    # Explosives = tonnes blasted * 0.25
    assert sim.explosives_kg == pytest.approx(2000.0 * sim.density * 0.25, abs=TOL)

    # Repeating the same strip blast blasts nothing and adds 0 explosives
    dup = tools.blast_strip(world, 1, x=90.0, y=155.0, width=20.0, length=20.0)
    assert not dup["ok"]
    assert dup["blasted_bank_m3"] == 0.0
    assert sim.explosives_kg == pytest.approx(2000.0 * sim.density * 0.25, abs=TOL)

    # Excavating digs ONLY those 400 strip cells down to bench 0 floor (95 m) and stops on bench 0
    world.advance(8 * 3600)
    assert pit.bench == 0
    assert pit.removed_bank_m3 == pytest.approx(2000.0, abs=TOL)
    assert pit.blasted_in_place_m3 == pytest.approx(0.0, abs=TOL)
    assert sim.excavator_pose()["state"] == "waiting_for_blast"

    dug_cells = set(int(c) for c in np.flatnonzero(terrain.flat < 100.0 - TOL))
    assert dug_cells == expected_cells
    assert np.allclose(terrain.flat[list(expected_cells)], 95.0)
    _assert_full_ledger_closes(sim)


def test_pit_blast_order_whole_cells_current_bench_first_and_spans_benches():
    terrain = Terrain(100, 100, 1.0, 100.0)
    # 10 x 10 x 10 m vertical pit: 2 benches of 100 cells * 5 m3 = 500 m3 each
    pit = Pit(terrain, 10, 10, 10, 10, depth=10, bench_height=5, start_xy=(25, 15))

    # Request 12 m3 -> rounds up to 3 whole cells = 15 m3 (the 3 cells closest to start_xy)
    b1 = pit.blast(12.0)
    assert b1 == pytest.approx(15.0, abs=TOL)
    assert list(np.flatnonzero(pit.bench_blasted[0] > 0)) == [0, 1, 2]
    assert float(pit.bench_blasted[1].sum()) == 0.0

    # Dig with blasted_only=True stops at 15 m3
    assert pit.dig(100.0, blasted_only=True) == pytest.approx(15.0, abs=TOL)
    assert pit.blasted_in_place_m3 == pytest.approx(0.0, abs=TOL)
    assert pit.dig(100.0, blasted_only=True) == 0.0

    # Blast 600 m3 -> blasts remaining 485 m3 of bench 0 (97 cells) + 115 m3 of bench 1 (23 cells)
    b2 = pit.blast(600.0)
    assert b2 == pytest.approx(600.0, abs=TOL)
    assert np.flatnonzero(pit.bench_blasted[0] > 0).size == 97
    assert np.flatnonzero(pit.bench_blasted[1] > 0).size == 23
    assert list(np.flatnonzero(pit.bench_blasted[1] > 0)) == list(range(23))

    # Digging 1000 m3 with blasted_only=True finishes bench 0 (485 m3) and the 23 cells of bench 1 (115 m3)
    got = pit.dig(1000.0, blasted_only=True)
    assert got == pytest.approx(600.0, abs=TOL)
    assert pit.bench == 1
    assert pit.removed_bank_m3 == pytest.approx(615.0, abs=TOL)
    assert pit.in_situ_m3 == pytest.approx(385.0, abs=TOL)
    assert pit.blasted_in_place_m3 == pytest.approx(0.0, abs=TOL)


def test_terrain_diffs_and_full_state_report_blasted_cells():
    world = _build_mine_world(auto_blast=False, pit_rect=(60, 140, 20, 20), depth=10.0,
                              batter_angle_deg=90.0, berm_width_m=0.0)
    sim = world.sim
    pit = world.layout.pits[1]

    # Drain any initial diffs
    snap0 = sim.snapshot()
    assert snap0["terrain_diff"]["blasted"] == []
    assert snap0["terrain_diff"]["unblasted"] == []

    # Strip blast 10 x 10 m on bench 0 (100 cells, 500 m3)
    assert tools.blast_strip(world, 1, x=70, y=145, width=10, length=10)["ok"]
    expected = sorted(int(c) for c in sim.terrain.cells_in_rect(70, 145, 10, 10))
    assert len(expected) == 100

    snap1 = sim.snapshot()
    assert snap1["terrain_diff"]["blasted"] == expected
    assert snap1["terrain_diff"]["unblasted"] == []

    # Reported once
    snap2 = sim.snapshot()
    assert snap2["terrain_diff"]["blasted"] == []
    assert snap2["terrain_diff"]["unblasted"] == []

    # full_state reports all currently blasted cells
    full = world.full_state()
    assert full["terrain"]["blasted"] == expected

    # Excavate all 500 m3 -> cells transition to unblasted in terrain_diff
    world.advance(6 * 3600)
    assert pit.removed_bank_m3 == pytest.approx(500.0, abs=TOL)
    snap3 = sim.snapshot()
    assert snap3["terrain_diff"]["blasted"] == []
    assert snap3["terrain_diff"]["unblasted"] == expected
    assert sim.terrain.blasted_cells() == []

    # Multi-bench blast: blasting all remaining 3500 m3 covers both bench 0 (1500 m3) and bench 1 (2000 m3)
    assert tools.blast(world, 1, volume_m3=5000.0)["ok"]
    assert pit.blasted_in_place_m3 == pytest.approx(3500.0, abs=TOL)
    # Cells on bench 1 stay marked blasted even after bench 0 is dug out
    pit.dig(1500.0, blasted_only=True)
    assert pit.bench == 1
    assert len(sim.terrain.blasted_cells()) == 400  # all 20x20 cells still blasted on bench 1


def test_blast_tools_validation_and_typed_commands():
    world = World(merged(load_config(), {"scenario": {"start": "bare"}, "blasting": {"auto_blast": False}}))

    # No pit yet
    assert "no pit" in run_command(world, "blast").lower()
    assert not tools.blast(world, 1)["ok"]
    assert not tools.blast_strip(world, 1, x=10, y=10, width=20, length=20)["ok"]

    # Build a pit
    assert tools.propose_pit(world, x=50, y=50, width=40, length=40, depth=10)["ok"]
    assert tools.confirm_build(world)["ok"]

    # Leave a pending proposal to verify blasting is immediate and does not clobber world.pending
    assert tools.propose_dump(world, x=250, y=50, width=80, length=80)["ok"]
    pending_before = world.pending

    # Validation errors
    assert not tools.blast(world, 1, volume_m3=0)["ok"]
    assert not tools.blast(world, 1, volume_m3=-100)["ok"]
    assert not tools.blast_strip(world, 1, x=50, y=50, width=0, length=10)["ok"]
    assert not tools.set_auto_blast(world, "yes")["ok"]  # type: ignore[arg-type]
    assert "two clicked points" in run_command(world, "blast strip").lower()
    assert "bad arguments" in run_command(world, "autoblast maybe").lower()

    # Valid immediate blast leaves pending proposal intact
    res = tools.blast(world, 1, volume_m3=500)
    assert res["ok"]
    assert res["blasted_bank_m3"] == pytest.approx(500.0, abs=TOL)
    assert res["explosives_kg"] == pytest.approx(500.0 * world.sim.density * 0.25, abs=TOL)
    assert world.pending == pending_before

    # Default volume blast via typed command
    reply_def = run_command(world, "blast")
    assert "blasted" in reply_def.lower()

    # autoblast toggle via typed command
    assert "enabled" in run_command(world, "autoblast on").lower()
    assert world.sim.auto_blast is True
    assert "disabled" in run_command(world, "autoblast off").lower()
    assert world.sim.auto_blast is False

    # Natural-language blast requests stay "Unknown command" so /api/say routes them to the agent
    assert run_command(world, "blast the north half of pit 1").startswith("Unknown command")
    assert run_command(world, "blast 5000 m3 in pit 1").startswith("Unknown command")
