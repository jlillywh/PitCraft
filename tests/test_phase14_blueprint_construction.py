"""Tests for Phase 14: Blueprint Mode & Dependency-Ordered Staged Construction + Blueprint Expansions."""
import pytest

from mine import save, tools
from mine.config import load_config, merged
from mine.world import World


def test_greenfield_blueprint_to_staged_construction_to_operations_and_save_roundtrip(tmp_path):
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)

    # 1. Enter 2D Blueprint Mode from blank canvas
    r_on = tools.set_blueprint_mode(w, enabled=True)
    assert r_on["ok"] and r_on["mode"] is True

    # Lay out complete mine plan in Blueprint Mode -> nothing built yet, $0 upfront CAPEX!
    assert tools.propose_pit(w, x=155.0, y=150.0, width=80.0, length=70.0, depth=15.0)["ok"]
    r_pit = tools.confirm_build(w)
    assert r_pit["ok"] and r_pit["planned"] is True

    assert tools.propose_dump(w, x=320.0, y=240.0, width=90.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["planned"] is True

    assert tools.propose_stockpile(w, x=320.0, y=135.0, width=80.0, length=75.0)["ok"]
    assert tools.confirm_build(w)["planned"] is True

    assert tools.propose_haul_road(w, points=[[240.0, 185.0], [295.0, 185.0], [315.0, 270.0]])["ok"]
    assert tools.confirm_build(w)["planned"] is True

    assert tools.propose_haul_road(w, points=[[295.0, 185.0], [315.0, 170.0]])["ok"]
    assert tools.confirm_build(w)["planned"] is True

    assert tools.propose_plant(w, x=190.0, y=285.0, width=65.0, length=45.0, route="cil", throughput_tpd=4000.0)["ok"]
    assert tools.confirm_build(w)["planned"] is True

    assert tools.propose_tsf(w, x=45.0, y=260.0, width=105.0, length=85.0, dam_height_m=15.0)["ok"]
    assert tools.confirm_build(w)["planned"] is True

    assert tools.propose_conveyor(w, stockpile_id=2, plant_id=1, points=[[320.0, 200.0], [255.0, 300.0]])["ok"]
    assert tools.confirm_build(w)["planned"] is True

    assert tools.propose_pipeline(w, plant_id=1, tsf_id=1, points=[[190.0, 305.0], [150.0, 305.0]])["ok"]
    assert tools.confirm_build(w)["planned"] is True

    assert tools.assign_excavator(w, pit_id=1, dump_id=1, stockpile_id=2)["ok"]
    assert tools.set_fleet(w, 3)["ok"]
    w.sim.auto_blast = True

    # Nothing built yet -> $0 infrastructure CAPEX spent, operations gated
    econ0 = w.sim.economics()
    assert econ0["capex_usd"] == pytest.approx(0.0, abs=1.0)
    bp0 = w.sim.blueprint.snapshot()
    assert bp0["unapproved_tasks"] == 9
    assert bp0["built_tasks"] == 0
    assert bp0["core_ready"] is False
    assert w.layout.plants[1].state == "planned"

    # Strict pre-approval gate: advancing simulated time without approving builds NOTHING!
    w.advance(48 * 3600)
    bp_unapp = w.sim.blueprint.snapshot()
    assert bp_unapp["built_tasks"] == 0
    assert bp_unapp["unapproved_tasks"] == 9
    assert bp_unapp["early_works"] is None
    assert bp_unapp["core_ready"] is False
    assert w.sim.economics()["capex_usd"] == pytest.approx(0.0, abs=1.0)
    assert w.sim.dug_t == pytest.approx(0.0, abs=1e-6)
    assert w.sim.ore_processed_t == pytest.approx(0.0, abs=1e-6)
    for ref, st in bp_unapp["facility_status"].items():
        assert st == "planned", f"{ref} must remain planned before blueprint approval"

    # 2. Approve blueprint -> auto-inserts Stage 1 Early Works (laydown, office, access road)
    r_app = tools.approve_blueprint(w, start_sim=False)
    assert r_app["ok"]
    bp1 = r_app["blueprint"]
    assert bp1["mode"] is False
    assert bp1["early_works"] is not None
    assert bp1["total_tasks"] == 12  # 3 early works + 9 planned facilities

    # Advance 10 h: Stage 1 Early Works building, Stage 2-4 still planned, zero ore dug yet!
    w.advance(10 * 3600)
    bp_mid = w.sim.blueprint.snapshot()
    assert bp_mid["built_tasks"] >= 1
    assert bp_mid["core_ready"] is False
    assert w.sim.dug_t == pytest.approx(0.0, abs=1e-6)
    assert w.sim.economics()["capex_usd"] > 0.0  # Progressive CAPEX burn!
    # Strict dependency check: no Stage 3 or 4 task has started while Stage 1-2 incomplete
    for t in bp_mid["tasks"]:
        if t["stage"] in (3, 4):
            assert t["status"] == "planned"

    # Save/load roundtrip mid-construction preserves exact blueprint task progress!
    save.save_project(w, "p14_mid_build", tmp_path)
    w2 = World(cfg)
    save.load_project(w2, "p14_mid_build", tmp_path)
    bp_loaded = w2.sim.blueprint.snapshot()
    assert bp_loaded["total_tasks"] == bp_mid["total_tasks"]
    assert bp_loaded["built_tasks"] == bp_mid["built_tasks"]
    assert bp_loaded["overall_progress"] == pytest.approx(bp_mid["overall_progress"], abs=1e-4)

    # 3. Advance through full construction (~10 days) -> all 12 tasks built & operations running!
    w2.advance(10 * 24 * 3600)
    bp_done = w2.sim.blueprint.snapshot()
    assert bp_done["built_tasks"] == bp_done["total_tasks"]
    assert bp_done["core_ready"] is True
    assert w2.sim.dug_t > 10000.0
    assert w2.sim.ore_processed_t > 0.0
    # Exact 0.0 mass, pit volume, and water balance closure!
    mb = w2.sim.mass_balance()
    assert mb["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert mb["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-4)
    assert w2.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)


def test_unified_blueprint_expansions_build_progressively_during_operations():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(24 * 3600)

    pit = w.layout.pits[1]
    sp = w.layout.dumps[3]
    tsf = w.layout.tsfs[1]
    pit_rect_before = pit.rect
    sp_rect_before = sp.rect
    tsf_h_before = tsf.dam_height_m
    dug_before = w.sim.dug_t

    # Draft 3 mid-run blueprint expansions (pit pushback + pad extension + TSF raise) -> zero instant pop-in!
    r1 = tools.draft_blueprint_expansion(w, kind="pit_pushback", target_id=1, direction="north", expand_m=20.0)
    assert r1["ok"], r1
    r2 = tools.draft_blueprint_expansion(w, kind="dump_footprint", target_id=3, direction="east", expand_m=20.0)
    assert r2["ok"], r2
    r3 = tools.draft_blueprint_expansion(w, kind="tsf_raise", target_id=1, raise_m=3.0)
    assert r3["ok"], r3

    # Before approval, NOTHING has mutated — even if simulated time advances 48 h!
    assert pit.rect == pit_rect_before
    assert sp.rect == sp_rect_before
    assert tsf.dam_height_m == pytest.approx(tsf_h_before)
    earthworks_before = w.sim.earthworks_capex_usd
    w.advance(48 * 3600)
    assert pit.rect == pit_rect_before
    assert pit.pushback_count == 0
    assert sp.rect == sp_rect_before
    assert sp.extension_count == 0
    assert tsf.dam_height_m == pytest.approx(tsf_h_before)
    assert w.sim.earthworks_capex_usd == pytest.approx(earthworks_before, abs=1e-6)
    bp_exp_unapp = w.sim.blueprint.snapshot()
    assert bp_exp_unapp["unapproved_tasks"] == 3
    assert bp_exp_unapp["built_tasks"] == 0
    dug_before = w.sim.dug_t

    # Approve blueprint expansions -> build progressively while mining continues!
    assert tools.approve_blueprint(w, start_sim=False)["ok"]
    w.advance(6 * 3600)  # Partial build: pit pushback is 50% built, operations still digging!
    assert w.sim.dug_t > dug_before
    assert pit.rect == pit_rect_before  # Not complete yet at 6 h (12 h duration)

    # Advance 48 h -> all 3 blueprint expansions complete in sequence!
    w.advance(48 * 3600)
    assert pit.pushback_count == 1
    assert pit.rect != pit_rect_before
    assert sp.extension_count == 1
    assert sp.rect != sp_rect_before
    assert tsf.dam_height_m == pytest.approx(tsf_h_before + 3.0)

    mb = w.sim.mass_balance()
    assert mb["error_t"] == pytest.approx(0.0, abs=1e-5)
    assert mb["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-4)
    assert w.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)
