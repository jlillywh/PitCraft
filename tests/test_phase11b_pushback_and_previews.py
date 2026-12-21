"""Tests for Phase 11b lateral pit pushbacks, lateral dump footprint extensions & read-only delta previews."""
import pytest

from mine import save, tools
from mine.config import load_config, merged
from mine.world import World


def test_lateral_pit_pushback_simulated_excavation_and_save_roundtrip(tmp_path):
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.propose_pit(w, x=155.0, y=150.0, width=80.0, length=70.0, depth=15.0, batter_angle_deg=70.0, berm_width_m=4.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=330.0, y=240.0, width=100.0, length=90.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, points=[[240.0, 185.0], [325.0, 280.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=1)["ok"]
    assert tools.set_fleet(w, 4)["ok"]

    w.advance(12 * 3600)
    pit = w.layout.pits[1]
    dug_before = w.sim.dug_t
    removed_before = pit.removed_bank_m3
    design_before = pit.design_volume_m3
    rect_before = pit.rect
    capex_before = w.sim.earthworks_capex_usd
    assert dug_before > 1000.0

    # Read-only preview must not mutate pit or CAPEX
    prev = tools.preview_modification(w, kind="pit_pushback", target_id=1, direction="north", expand_m=20.0)
    assert prev["ok"], prev
    assert prev["delta_volume_m3"] > 0.0
    assert prev["capex_usd"] > 0.0
    assert prev["summary"] and prev["message"] == prev["summary"]
    assert pit.rect == rect_before
    assert pit.design_volume_m3 == pytest.approx(design_before, abs=1e-6)
    assert w.sim.earthworks_capex_usd == pytest.approx(capex_before, abs=1e-6)

    # Execute Phase 2 lateral pushback -> zero instant excavation cut!
    res = tools.pushback_pit(w, pit_id=1, direction="north", expand_m=20.0)
    assert res["ok"], res
    assert res["pushback_count"] == 1
    assert res["delta_volume_m3"] > 0.0
    assert pit.pushback_count == 1
    assert len(pit.pushback_rects) == 1
    assert pit.rect == (155.0, 150.0, 80.0, 90.0)
    assert pit.removed_bank_m3 == pytest.approx(removed_before, abs=1e-6)
    assert pit.design_volume_m3 > design_before
    assert w.sim.earthworks_capex_usd > capex_before
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert w.sim.mass_balance()["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-4)

    # Continue mining in simulated time -> top-down pushback excavation preserves exact balance
    w.advance(18 * 3600)
    assert w.sim.dug_t > dug_before
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert w.sim.mass_balance()["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-4)

    # Lossless save/load roundtrip preserves pushback metadata and bench orders
    save.save_project(w, "p11b_pushback", tmp_path)
    w2 = World(cfg)
    save.load_project(w2, "p11b_pushback", tmp_path)
    pit2 = w2.layout.pits[1]
    assert pit2.pushback_count == 1
    assert len(pit2.pushback_rects) == 1
    assert pit2.rect == pit.rect
    assert pit2.design_volume_m3 == pytest.approx(pit.design_volume_m3, abs=1e-4)
    w2.advance(6 * 3600)
    assert w2.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert w2.sim.mass_balance()["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-4)


def test_lateral_dump_footprint_extension_relieves_halt_and_roundtrips(tmp_path):
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.propose_pit(w, x=120.0, y=150.0, width=70.0, length=70.0, depth=20.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_stockpile(w, x=260.0, y=140.0, width=70.0, length=70.0, lift_height=8.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    sp = w.layout.dumps[1]

    # Fill stockpile to 100% -> Phase 10.1 backpressure halt triggers
    fill_m3 = sp.design_capacity_m3 + 5.0
    fill_t = fill_m3 / w.sim.swell * w.sim.density
    placed_m3 = sp.place(fill_m3, tonnes=fill_t, gold_g=fill_t * 2.0)
    assert w.sim._pad_is_halted(1, sp) is True
    cap_before = sp.design_capacity_m3
    capex_before = w.sim.earthworks_capex_usd

    # Preview footprint extension (read-only)
    prev = tools.preview_modification(w, kind="dump_footprint", target_id=1, direction="east", expand_m=20.0)
    assert prev["ok"], prev
    assert prev["added_capacity_m3"] > 0.0
    assert prev["new_fill_pct"] < 96.0
    assert prev["capex_usd"] > 0.0
    assert sp.design_capacity_m3 == pytest.approx(cap_before, abs=1e-6)

    # Extend footprint laterally -> zero instant fill, releases backpressure halt, adds CAPEX
    res = tools.expand_dump_footprint(w, dump_id=1, direction="east", expand_m=20.0)
    assert res["ok"], res
    assert res["extension_count"] == 1
    assert res["added_capacity_m3"] > 0.0
    assert res["fill_pct"] < 96.0
    assert sp.extension_count == 1
    assert len(sp.extension_rects) == 1
    assert sp.placed_loose_m3 == pytest.approx(placed_m3, abs=1e-6)
    assert w.sim._pad_is_halted(1, sp) is False
    assert w.sim.earthworks_capex_usd > capex_before

    # Place additional ore into extended footprint + reclaim across old & new cells -> exact volume balance
    extra_m3 = 4000.0
    extra_t = extra_m3 / w.sim.swell * w.sim.density
    sp.place(extra_m3, tonnes=extra_t, gold_g=extra_t * 1.5)
    assert sp.placed_loose_m3 == pytest.approx(placed_m3 + extra_m3, abs=1e-4)
    assert sp.terrain.volume_change(sp.order) == pytest.approx(sp.placed_loose_m3, abs=1e-3)

    rec_t, rec_metals, _ = sp.reclaim_multi(2000.0, w.sim.density, w.sim.swell)
    assert rec_t == pytest.approx(2000.0, abs=1e-4)
    assert rec_metals["Au_g"] > 0.0
    assert sp.terrain.volume_change(sp.order) == pytest.approx(sp.placed_loose_m3, abs=1e-3)

    # Lossless save/load roundtrip preserves extension metadata and order
    save.save_project(w, "p11b_dump_ext", tmp_path)
    w2 = World(cfg)
    save.load_project(w2, "p11b_dump_ext", tmp_path)
    sp2 = w2.layout.dumps[1]
    assert sp2.extension_count == 1
    assert len(sp2.extension_rects) == 1
    assert sp2.rect == sp.rect
    assert sp2.design_capacity_m3 == pytest.approx(sp.design_capacity_m3, abs=1e-4)
    assert sp2.placed_loose_m3 == pytest.approx(sp.placed_loose_m3, abs=1e-4)
    assert sp2.terrain.volume_change(sp2.order) == pytest.approx(sp2.placed_loose_m3, abs=1e-3)


def test_preview_modification_is_read_only_for_all_kinds_and_blocks_overlap():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]

    pit = w.layout.pits[1]
    dump_id = min(w.layout.dumps)
    dump = w.layout.dumps[dump_id]
    tsf = w.layout.tsfs[1]

    snap_before = (
        pit.rect,
        pit.depth,
        pit.design_volume_m3,
        dump.rect,
        dump.design_capacity_m3,
        tsf.dam_height_m,
        w.sim.earthworks_capex_usd,
    )

    p_red = tools.preview_modification(w, kind="pit_redesign", target_id=1, depth_m=pit.depth + 10.0, batter_angle_deg=64.0, berm_width_m=5.0)
    assert p_red["ok"] and p_red["summary"] and p_red["new_fos"] > 0.0

    # Try all 4 directions to find at least one valid pushback direction on the copper scenario
    pb_ok = None
    for d in ("north", "south", "east", "west"):
        r = tools.preview_modification(w, kind="pit_pushback", target_id=1, direction=d, expand_m=15.0)
        if r["ok"]:
            pb_ok = r
            break
    assert pb_ok is not None and pb_ok["delta_volume_m3"] > 0.0 and pb_ok["capex_usd"] > 0.0

    df_ok = None
    for d in ("north", "south", "east", "west"):
        r = tools.preview_modification(w, kind="dump_footprint", target_id=dump_id, direction=d, expand_m=15.0)
        if r["ok"]:
            df_ok = r
            break
    assert df_ok is not None and df_ok["added_capacity_m3"] > 0.0 and df_ok["capex_usd"] > 0.0

    p_tsf = tools.preview_modification(w, kind="tsf_raise", target_id=1, raise_m=3.0)
    assert p_tsf["ok"] and p_tsf["days"] > 0.0 and p_tsf["capex_usd"] > 0.0

    # Out-of-bounds rejection check
    oob = tools.preview_modification(w, kind="pit_pushback", target_id=1, direction="north", expand_m=500.0)
    assert oob["ok"] is False

    # Verify strictly read-only across all preview calls
    snap_after = (
        pit.rect,
        pit.depth,
        pit.design_volume_m3,
        dump.rect,
        dump.design_capacity_m3,
        tsf.dam_height_m,
        w.sim.earthworks_capex_usd,
    )
    assert snap_after == snap_before


def test_pit_pushback_blocks_road_crossing_and_reanchors_wall_ramp():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.propose_pit(w, x=150.0, y=150.0, width=80.0, length=70.0, depth=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=320.0, y=150.0, width=80.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    # Road runs straight east from Pit 1 East rim (x=235..315)
    assert tools.propose_haul_road(w, points=[[235.0, 185.0], [315.0, 185.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=1)["ok"]
    assert tools.set_fleet(w, 3)["ok"]
    w.advance(10 * 3600)

    # Pushing east across the active haul road must be blocked in both preview & pushback
    blk_prev = tools.preview_modification(w, kind="pit_pushback", target_id=1, direction="east", expand_m=20.0)
    assert blk_prev["ok"] is False
    assert "road" in blk_prev["message"].lower()
    blk_run = tools.pushback_pit(w, pit_id=1, direction="east", expand_m=20.0)
    assert blk_run["ok"] is False

    # Pushing north (clear side) succeeds and wall_ramp dynamically re-anchors to new pit rect
    ramp_before = w.sim.build_pit_wall_ramp(w.layout.pits[1], 1)
    assert ramp_before is not None
    ok_pb = tools.pushback_pit(w, pit_id=1, direction="north", expand_m=20.0)
    assert ok_pb["ok"], ok_pb
    ramp_after = w.sim.build_pit_wall_ramp(w.layout.pits[1], 1)
    assert ramp_after is not None
    assert len(ramp_after["points"]) >= 2
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert w.sim.mass_balance()["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-4)

