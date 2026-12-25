"""Stage V84: Multi-excavator independent bench face assignment (EX1 -> Pit 1, EX2 -> Pit 2) with zero collisions."""
from __future__ import annotations

import pytest

from mine.config import load_config
from mine.traffic import check_vehicle_overlaps
from mine.world import World
from mine import tools


def test_v84_two_excavators_mine_two_pits_independently_with_zero_overlaps():
    w = World(load_config())
    # Build two separate pits & two separate waste dumps with independent haul roads
    assert tools.propose_pit(w, x=40.0, y=50.0, width=85.0, length=75.0, depth=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_pit(w, x=40.0, y=230.0, width=85.0, length=75.0, depth=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]

    assert tools.propose_dump(w, x=260.0, y=50.0, width=90.0, length=80.0, lift_height=6.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=260.0, y=230.0, width=90.0, length=80.0, lift_height=6.0)["ok"]
    assert tools.confirm_build(w)["ok"]

    assert tools.propose_haul_road(w, points=[[130.0, 88.0], [255.0, 88.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, points=[[130.0, 268.0], [255.0, 268.0]])["ok"]
    assert tools.confirm_build(w)["ok"]

    # Buy a second excavator, validate invalid ID, assign EX1 & EX2 independently, then expand fleet to 6 trucks
    assert tools.buy_equipment(w, kind="excavator", count=1)["ok"]

    bad = tools.assign_excavator(w, pit_id=1, dump_id=1, excavator_id=9)
    assert not bad["ok"]

    assert tools.assign_excavator(w, pit_id=1, dump_id=1, excavator_id=1)["ok"]
    assert tools.assign_excavator(w, pit_id=2, dump_id=2, excavator_id=2)["ok"]
    assert tools.buy_equipment(w, kind="truck", count=3)["ok"]

    # Run 12 hours stepping every 30 min and verify zero vehicle overlaps on every snapshot
    overlaps_total = 0
    for _ in range(24):
        w.advance(1800.0)
        snap = w.sim.snapshot()
        overlaps_total += len(check_vehicle_overlaps(snap["trucks"], snap["excavators"]))

    assert overlaps_total == 0, f"Detected {overlaps_total} truck overlaps during dual-pit operation"

    ex_poses = w.sim.excavator_poses()
    assert len(ex_poses) == 2
    assert {ex["pit_id"] for ex in ex_poses} == {1, 2}
    assert {ex["dump_id"] for ex in ex_poses} == {1, 2}

    # Both pits mined substantial rock & both dumps received substantial waste
    pit1, pit2 = w.layout.pits[1], w.layout.pits[2]
    dump1, dump2 = w.layout.dumps[1], w.layout.dumps[2]
    assert pit1.removed_bank_m3 > 2000.0
    assert pit2.removed_bank_m3 > 2000.0
    assert dump1.placed_tonnes > 5000.0
    assert dump2.placed_tonnes > 5000.0

    # Exact mass & volume balance closure across both pits & dumps
    st = w.sim.stats()
    assert abs(st["mass_balance_error_t"]) < 1e-4
    assert -w.sim.terrain.volume_change(pit1.cells) == pytest.approx(pit1.removed_bank_m3, abs=1e-2)
    assert -w.sim.terrain.volume_change(pit2.cells) == pytest.approx(pit2.removed_bank_m3, abs=1e-2)
