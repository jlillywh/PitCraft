"""Stage V106: Save/Load round-trip parity for independent multi-excavator bench assignments (EX1/EX2)."""
from __future__ import annotations

from mine.config import load_config
from mine.save import _serialize_world, load_project, save_project
from mine.traffic import check_vehicle_overlaps
from mine.world import World
from mine import tools


def test_v106_save_load_preserves_independent_multi_excavator_assignments(tmp_path):
    w = World(load_config())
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

    assert tools.buy_equipment(w, kind="excavator", count=1)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=1, excavator_id=1)["ok"]
    assert tools.assign_excavator(w, pit_id=2, dump_id=2, excavator_id=2)["ok"]
    assert tools.buy_equipment(w, kind="truck", count=3)["ok"]
    w.advance(4 * 3600.0)

    payload = _serialize_world(w, "v106_dual")
    assert len(payload["sim"]["excavator_assignments"]) == 2
    assert {ea["pit_id"] for ea in payload["sim"]["excavator_assignments"]} == {1, 2}

    save_project(w, "v106_dual", saves_dir=tmp_path)
    w2 = World(load_config())
    load_project(w2, "v106_dual", saves_dir=tmp_path)
    ex_poses_loaded = w2.sim.excavator_poses()
    assert len(ex_poses_loaded) == 2
    assert {e["pit_id"] for e in ex_poses_loaded} == {1, 2}
    assert {e["dump_id"] for e in ex_poses_loaded} == {1, 2}

    # Continue mining for 4 more hours after reload -> both pits progress with zero overlaps & 0 t mass error
    p1_before = w2.layout.pits[1].removed_bank_m3
    p2_before = w2.layout.pits[2].removed_bank_m3
    w2.advance(4 * 3600.0)
    assert w2.layout.pits[1].removed_bank_m3 > p1_before + 500.0
    assert w2.layout.pits[2].removed_bank_m3 > p2_before + 500.0
    snap = w2.sim.snapshot()
    assert len(check_vehicle_overlaps(snap["trucks"], snap["excavators"])) == 0
    assert abs(snap["stats"]["mass_balance_error_t"]) < 1e-4
