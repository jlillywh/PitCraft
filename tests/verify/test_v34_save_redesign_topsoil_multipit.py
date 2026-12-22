"""Stage V34 — Save/Load State Fidelity (Pit Redesign, Pushback, Active Topsoil Stripping, Dump Apex)
& Multi-Pit Geotechnical / Sump Flooding Parity.

Independent verification of:
1. Pit.redesign() save/load fidelity when pushback_count == 0 (bench_orders & bench_blasted exact match,
   no IndexError or bench_dug_done corruption).
2. Real Valley DEM lateral pushback -> save/load -> pit.order/surface sync -> post-load redesign
   with exact 0.0 m3 pit volume & mass closure.
3. Mid-progress progressive topsoil stripping save/load (both mid-doze and post-strip tail windrow):
   0.0 t topsoil mass balance error immediately after load, zero double-stripping on resume or instant flush,
   and guard against pushback while topsoil stripping is in progress.
4. Narrow sloped Dump apex scaling, TSF/Pond setpoint_status, and flood/pad hysteresis save/load round-trip.
5. Multi-pit sump water apportionment parity across _pit_water_depth_m, _update_pit_flood_state,
   pit_geotech, _pit_wall_stability_hold, stats(), water_diagram(), preview_expansion(), and audit_blueprint().
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from mine.config import load_config
from mine.mentor import review_mine_blueprint
from mine.save import load_project, save_project
from mine.terrain import Dump, Pit
from mine.tools import (
    assign_excavator,
    confirm_build,
    load_dem,
    preview_modification,
    propose_dump,
    propose_haul_road,
    propose_pit,
    propose_topsoil_stockpile,
    propose_tsf,
    propose_water_pond,
    set_fleet,
    set_water_setpoint,
)
from mine.world import World

ROOT = Path(__file__).resolve().parents[2]
VALLEY_DEM = ROOT / "data" / "sample_valley.asc"


def _make_bare_world() -> World:
    cfg = load_config()
    cfg["scenario"]["start"] = "bare"
    cfg["blasting"]["auto_blast"] = True
    return World(cfg)


def _build_benched_mine(world: World, *, with_topsoil: bool = True) -> None:
    assert propose_pit(
        world, x=120, y=140, width=80, length=60, depth=15,
        batter_angle_deg=70, berm_width_m=5,
    )["ok"]
    assert confirm_build(world)["ok"]
    assert propose_dump(world, x=280, y=140, width=90, length=80)["ok"]
    assert confirm_build(world)["ok"]
    assert propose_haul_road(world, [(200, 170), (280, 170)])["ok"]
    assert confirm_build(world)["ok"]
    if with_topsoil:
        assert propose_topsoil_stockpile(world, x=120, y=240, width=60, length=50)["ok"]
        assert confirm_build(world)["ok"]
        assert propose_haul_road(world, [(160, 200), (150, 240)])["ok"]
        assert confirm_build(world)["ok"]
    assert assign_excavator(world, pit_id=1, dump_id=1)["ok"]
    assert set_fleet(world, 3)["ok"]


def test_v34_pit_redesign_save_load_without_pushback(tmp_path: Path) -> None:
    """Redesigning batter/berm after bench 1 is touched (pushback_count == 0) must round-trip losslessly."""
    w = _make_bare_world()
    _build_benched_mine(w, with_topsoil=False)
    pit = w.layout.pits[1]

    # Mine through Bench 0 and partially into Bench 1 so keep_end == 1 with blasted rock on Bench 1
    pit.blast(pit.bench_orders[0].size * 5.0)
    w.sim.run_for(6 * 3600.0)
    # Ensure we are on bench 1 with partial dig & active blast
    while pit.bench < 1 and not pit.complete:
        w.sim.run_for(3600.0)
    assert pit.bench == 1
    pit.blast(2500.0)
    w.sim.run_for(1800.0)
    assert pit.pushback_count == 0
    assert np.any(pit.bench_blasted[1] > 1e-6)

    # Redesign: flatten remaining unexcavated benches (batter 55 deg, berm 8 m, depth 20 m)
    res = pit.redesign(depth_m=20.0, batter_angle_deg=55.0, berm_width_m=8.0)
    assert res["n_benches"] >= 3
    pre_orders = [arr.copy() for arr in pit.bench_orders]
    pre_blasted = [arr.copy() for arr in pit.bench_blasted]
    pre_done = [arr.copy() for arr in pit.bench_dug_done]
    pre_design = pit.design_volume_m3
    pre_in_situ = pit.in_situ_m3
    pre_blasted_ip = pit.blasted_in_place_m3

    save_project(w, "v34_redesign", saves_dir=tmp_path)

    w2 = _make_bare_world()
    load_project(w2, "v34_redesign", saves_dir=tmp_path)
    pit2 = w2.layout.pits[1]

    assert pit2.n_benches == len(pre_orders)
    for k in range(len(pre_orders)):
        assert np.array_equal(pit2.bench_orders[k], pre_orders[k]), f"bench {k} order mismatch"
        assert np.allclose(pit2.bench_blasted[k], pre_blasted[k], atol=1e-9), f"bench {k} blasted mismatch"
        assert np.array_equal(pit2.bench_dug_done[k], pre_done[k]), f"bench {k} dug_done mismatch"

    assert pit2.design_volume_m3 == pytest.approx(pre_design, abs=1e-6)
    assert pit2.in_situ_m3 == pytest.approx(pre_in_situ, abs=1e-6)
    assert pit2.blasted_in_place_m3 == pytest.approx(pre_blasted_ip, abs=1e-6)

    # Continue excavating after load and verify exact mass & pit volume balance closure
    w2.sim.run_for(6 * 3600.0)
    mb = w2.sim.mass_balance()
    assert abs(mb["error_t"]) <= 1e-6
    assert abs(mb["pit_volume_error_m3"]) <= 1e-6


def test_v34_dem_pushback_save_load_then_redesign(tmp_path: Path) -> None:
    """On Valley DEM: lateral pushback -> save/load -> pit.order sync -> post-load redesign closes to 0.0 m3."""
    w = _make_bare_world()
    assert load_dem(w, str(VALLEY_DEM))["ok"]
    assert propose_pit(
        w, x=150, y=150, width=70, length=55, depth=15,
        batter_angle_deg=70, berm_width_m=5,
    )["ok"]
    assert confirm_build(w)["ok"]
    assert propose_dump(w, x=280, y=150, width=80, length=70)["ok"]
    assert confirm_build(w)["ok"]
    assert propose_haul_road(w, [(220, 178), (280, 178)])["ok"]
    assert confirm_build(w)["ok"]
    assert assign_excavator(w, pit_id=1, dump_id=1)["ok"]
    assert set_fleet(w, 3)["ok"]

    w.sim.run_for(3 * 3600.0)
    pit = w.layout.pits[1]
    pb = pit.pushback_lateral("north", 15.0, start_xy=w.layout.loading_points[1])
    assert pb["pushback_count"] == 1
    assert pb["delta_volume_m3"] > 0.0

    save_project(w, "v34_dem_pb", saves_dir=tmp_path)
    w2 = _make_bare_world()
    load_project(w2, "v34_dem_pb", saves_dir=tmp_path)
    pit2 = w2.layout.pits[1]

    # Verify pit.order and pit.surface match bench_orders[0] / bench_surfaces[0] identically
    assert np.array_equal(pit2.order, pit2.bench_orders[0])
    assert np.allclose(pit2.surface, pit2.bench_surfaces[0], atol=1e-9)

    # Redesign after loading a pushed-back DEM pit and continue mining
    red = pit2.redesign(depth_m=20.0, batter_angle_deg=60.0, berm_width_m=6.0)
    assert red["depth_m"] == 20.0
    w2.sim.run_for(4 * 3600.0)

    mb = w2.sim.mass_balance()
    assert abs(mb["error_t"]) <= 1e-6
    assert abs(mb["pit_volume_error_m3"]) <= 1e-6
    expected_net_vol = (
        sum(d.placed_loose_m3 for d in w2.layout.dumps.values())
        - sum(p.removed_bank_m3 + p.topsoil_stripped_m3 for p in w2.layout.pits.values())
    )
    assert w2.sim.terrain.volume_change() == pytest.approx(expected_net_vol, abs=1e-3)


def test_v34_mid_topsoil_stripping_save_load_resume_and_flush(tmp_path: Path) -> None:
    """Saving mid-progressive topsoil stripping preserves 0.0 t balance, prevents double-strip, and resumes cleanly."""
    w = _make_bare_world()
    _build_benched_mine(w, with_topsoil=True)
    pit = w.layout.pits[1]
    expected_m3 = float(pit.cells.size * w.sim.terrain.cell_area * w.sim.topsoil_depth_m)
    expected_t = expected_m3 * w.sim.topsoil_density

    start_res = w.sim.start_topsoil_stripping(1)
    assert start_res["simulated"] is True

    # Advance until partial strip with active in-transit topsoil (dozers + windrow + loader + trucks)
    for _ in range(40):
        w.sim.run_for(120.0)
        if pit.topsoil_stripped_m3 > expected_m3 * 0.25 and w.sim.topsoil_on_trucks_t > 10.0:
            break
    assert not pit.topsoil_stripped
    assert pit.topsoil_in_progress is True
    assert w.sim.topsoil_on_trucks_t > 10.0
    pre_done_count = len(pit.topsoil_cell_done)
    pre_in_transit = w.sim.topsoil_on_trucks_t
    assert pre_done_count > 0

    # Guard: cannot pushback while topsoil stripping is actively running
    with pytest.raises(ValueError, match="topsoil stripping"):
        pit.pushback_lateral("east", 15.0)

    save_project(w, "v34_topsoil_mid", saves_dir=tmp_path)

    # Path A: Load and resume simulated progressive stripping to completion
    w_res = _make_bare_world()
    load_project(w_res, "v34_topsoil_mid", saves_dir=tmp_path)
    mb_imm = w_res.sim.mass_balance()
    assert abs(mb_imm["topsoil_balance_error_t"]) <= 1e-6
    assert abs(mb_imm["pit_volume_error_m3"]) <= 1e-6
    assert w_res.sim.topsoil_on_trucks_t == pytest.approx(pre_in_transit, abs=1e-6)
    assert len(w_res.layout.pits[1].topsoil_cell_done) == pre_done_count
    assert w_res.sim.topsoil_ops is not None and w_res.sim.topsoil_ops["active"] is True

    for _ in range(120):
        w_res.sim.run_for(600.0)
        if not w_res.sim.topsoil_ops["active"]:
            break
    assert w_res.layout.pits[1].topsoil_stripped is True
    assert w_res.sim.topsoil_ops["active"] is False
    assert w_res.layout.pits[1].topsoil_stripped_m3 == pytest.approx(expected_m3, abs=1e-6)
    assert w_res.sim.topsoil_stripped_t == pytest.approx(expected_t, abs=1e-6)
    assert w_res.layout.dumps[2].placed_tonnes == pytest.approx(expected_t, abs=1e-6)
    mb_done = w_res.sim.mass_balance()
    assert abs(mb_done["topsoil_balance_error_t"]) <= 1e-6
    assert abs(mb_done["pit_volume_error_m3"]) <= 1e-6
    expected_terrain_dv = expected_m3 * (w_res.sim.topsoil_swell - 1.0)
    assert w_res.sim.terrain.volume_change() == pytest.approx(expected_terrain_dv, abs=1e-3)

    # Path B: Reload same mid-progress save and click instant strip_topsoil (flush + finish remaining cells)
    w_flush = _make_bare_world()
    load_project(w_flush, "v34_topsoil_mid", saves_dir=tmp_path)
    w_flush.sim.strip_topsoil(1)
    assert w_flush.layout.pits[1].topsoil_stripped is True
    assert w_flush.layout.pits[1].topsoil_stripped_m3 == pytest.approx(expected_m3, abs=1e-6)
    assert w_flush.layout.dumps[2].placed_tonnes == pytest.approx(expected_t, abs=1e-6)
    mb_fl = w_flush.sim.mass_balance()
    assert abs(mb_fl["topsoil_balance_error_t"]) <= 1e-6
    assert abs(mb_fl["pit_volume_error_m3"]) <= 1e-6
    assert w_flush.sim.terrain.volume_change() == pytest.approx(expected_terrain_dv, abs=1e-3)


def test_v34_tail_windrow_topsoil_save_load(tmp_path: Path) -> None:
    """Edge case: all pit cells stripped (topsoil_stripped=True) while trucks still haul last windrow loads."""
    w = _make_bare_world()
    _build_benched_mine(w, with_topsoil=True)
    pit = w.layout.pits[1]
    expected_t = float(pit.cells.size * w.sim.terrain.cell_area * w.sim.topsoil_depth_m) * w.sim.topsoil_density

    w.sim.start_topsoil_stripping(1)
    # Step until dozers finish stripping pit cells while trucks still have windrow/payload in transit
    for _ in range(400):
        w.sim.run_for(30.0)
        if pit.topsoil_stripped and w.sim.topsoil_on_trucks_t > 1.0:
            break
    if not (pit.topsoil_stripped and w.sim.topsoil_on_trucks_t > 1.0):
        # Ensure we hit the exact state cleanly even if trucks caught up fast: keep a controlled windrow tail
        assert pit.topsoil_stripped
        w.sim.topsoil_ops["active"] = True
        w.sim.topsoil_ops["dozers_done"] = True
        w.sim.topsoil_ops["windrow_m3"] = 50.0
        w.sim.topsoil_ops["windrow_t"] = 50.0 * w.sim.topsoil_density
        w.layout.dumps[2].reclaim(50.0 * w.sim.topsoil_density, w.sim.topsoil_density, w.sim.topsoil_swell)

    assert pit.topsoil_stripped is True
    assert w.sim.topsoil_on_trucks_t > 1.0
    save_project(w, "v34_topsoil_tail", saves_dir=tmp_path)

    w2 = _make_bare_world()
    load_project(w2, "v34_topsoil_tail", saves_dir=tmp_path)
    assert abs(w2.sim.mass_balance()["topsoil_balance_error_t"]) <= 1e-6
    assert w2.sim.topsoil_ops is not None and w2.sim.topsoil_ops["active"] is True

    for _ in range(60):
        w2.sim.run_for(300.0)
        if not w2.sim.topsoil_ops["active"]:
            break
    assert w2.sim.topsoil_ops["active"] is False
    assert w2.layout.dumps[2].placed_tonnes == pytest.approx(expected_t, abs=1e-3)
    assert abs(w2.sim.mass_balance()["topsoil_balance_error_t"]) <= 1e-6


def test_v34_dump_apex_and_hysteresis_save_load(tmp_path: Path) -> None:
    """Sloped dump apex scaling, setpoint_status, and flood/pad hysteresis survive save/load losslessly."""
    w = _make_bare_world()
    assert propose_dump(w, x=100, y=100, width=20, length=20)["ok"]
    assert confirm_build(w)["ok"]
    assert propose_tsf(w, x=260, y=220, width=80, length=70, dam_height_m=15)["ok"]
    assert confirm_build(w)["ok"]
    assert propose_water_pond(w, x=360, y=220, width=40, length=40, kind="evap_pond")["ok"]
    assert confirm_build(w)["ok"]

    d = w.layout.dumps[1]
    assert d.repose_deg < 89.5
    # Place enough loose volume on a narrow 20x20 sloped pad to trigger the apex safety guard
    d.place(d.design_capacity_m3 * 1.4, tonnes=d.design_capacity_m3 * 1.4 * 2.0)
    pre_max_h = d.max_height.copy()
    assert float(np.max(pre_max_h)) > float(np.max(d._design_max_height)) * 1.01

    # Set blocked setpoints & hysteresis flags
    w.layout.tsfs[1].pond_volume_m3 = 50000.0
    w.layout.water_ponds[1].volume_m3 = 4000.0
    assert set_water_setpoint(w, target_type="tsf", target_id=1, target_freeboard_m=8.0)["ok"]
    assert set_water_setpoint(w, target_type="pond", target_id=1, target_depth_m=0.5)["ok"]
    w.sim.run_for(600.0)
    w.sim._pit_flooded = True
    w.sim._pad_halted[1] = True
    pre_tsf_sp = w.layout.tsfs[1].setpoint_status
    pre_wp_sp = w.layout.water_ponds[1].setpoint_status

    save_project(w, "v34_apex_hyst", saves_dir=tmp_path)
    w2 = _make_bare_world()
    load_project(w2, "v34_apex_hyst", saves_dir=tmp_path)

    d2 = w2.layout.dumps[1]
    assert np.allclose(d2.max_height, pre_max_h, atol=1e-6)
    assert w2.sim._pit_flooded is True
    assert w2.sim._pad_halted.get(1) is True
    assert w2.layout.tsfs[1].setpoint_status == pre_tsf_sp
    assert w2.layout.water_ponds[1].setpoint_status == pre_wp_sp

    # Further placement on loaded dump preserves exact terrain volume
    d2.place(500.0, tonnes=1000.0)
    assert w2.sim.terrain.volume_change() == pytest.approx(d2.placed_loose_m3, abs=1e-3)


def test_v34_multipit_geotech_and_flooding_parity() -> None:
    """Multi-pit sump water apportionment is consistent across stats, geotech, flooding hold, diagram, preview, and mentor."""
    w = _make_bare_world()
    assert propose_pit(
        w, x=60, y=120, width=80, length=60, depth=25,
        batter_angle_deg=65, berm_width_m=4,
    )["ok"]
    assert confirm_build(w)["ok"]
    assert propose_pit(
        w, x=180, y=120, width=80, length=60, depth=25,
        batter_angle_deg=65, berm_width_m=4,
    )["ok"]
    assert confirm_build(w)["ok"]
    assert propose_dump(w, x=320, y=120, width=90, length=80)["ok"]
    assert confirm_build(w)["ok"]
    assert propose_haul_road(w, [(140, 150), (160, 90), (320, 90), (320, 150)])["ok"]
    assert confirm_build(w)["ok"]
    assert assign_excavator(w, pit_id=1, dump_id=1)["ok"]

    pit1 = w.layout.pits[1]
    pit2 = w.layout.pits[2]
    # 6000 m3 across two 4800 m2 pits (9600 m2 total) -> 0.625 m average depth (< 1.0 m flood limit!).
    # Without multi-pit apportionment, single-pit depth would falsely be 6000/4800 = 1.25 m (> 1.0 m -> FALSE FLOOD HOLD!).
    w.sim.water.pit_water_m3 = 6000.0
    w.sim.dewatering_on = False

    assert w.sim._pit_water_share_m3(pit1) == pytest.approx(3000.0, abs=1e-6)
    assert w.sim._pit_water_share_m3(pit2) == pytest.approx(3000.0, abs=1e-6)
    assert w.sim._pit_water_depth_m(pit1) == pytest.approx(0.625, abs=1e-6)
    assert w.sim._update_pit_flood_state(pit1) is False

    st = w.sim.stats()
    gt1 = w.sim.pit_geotech(pit1)
    assert gt1 is not None
    assert st["pit_water_depth_m"] == pytest.approx(0.625, abs=1e-2)
    assert st["wall_fos"] == pytest.approx(gt1["wall_fos"], abs=1e-6)

    # Wall stability hold must strictly agree with stats()["wall_fos"] < critical_fos
    crit = float(w.cfg.get("pit_design", {}).get("critical_fos", 1.10))
    hold = w.sim._pit_wall_stability_hold(pit1)
    if st["wall_fos"] < crit - 1e-6:
        assert hold is not None and hold["wall_fos"] == pytest.approx(st["wall_fos"], abs=1e-6)
    else:
        assert hold is None

    # Water diagram pit node must match apportioned depth & storage
    diag = w.sim.water_network_state()
    pit_node = next(n for n in diag["nodes"] if n["kind"] == "pit")
    assert pit_node["storage_m3"] == pytest.approx(3000.0, abs=0.2)
    assert pit_node["depth_m"] == pytest.approx(0.625, abs=1e-2)

    # Preview modification FoS must match pit_geotech identically for unchanged geometry
    prev = preview_modification(
        w, kind="pit_redesign", target_id=1,
        depth_m=pit1.depth, batter_angle_deg=pit1.batter_angle_deg, berm_width_m=pit1.berm_width_m,
    )
    assert prev["ok"] is True
    assert prev["new_fos"] == pytest.approx(gt1["wall_fos"], abs=1e-6)

    # Blueprint mentor audit Rule 5 must report the exact same FoS (if < 1.30)
    audit = review_mine_blueprint(w)
    fos_findings = [f for f in audit["findings"] if f["id"] == "pit_fos_low_1"]
    if gt1["wall_fos"] < 1.30:
        assert len(fos_findings) == 1
        assert f"{gt1['wall_fos']:.2f}" in fos_findings[0]["title"]
    else:
        assert len(fos_findings) == 0
