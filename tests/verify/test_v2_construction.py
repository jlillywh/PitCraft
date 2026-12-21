"""Stage V2 — Staged Construction Verification: dependency order, durations, equipment, CAPEX burn & concurrent expansions."""
from __future__ import annotations

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.construction import (
    EQUIPMENT_LABELS,
    STAGE_EARLY_WORKS,
    STAGE_EXPANSION,
    STAGE_FACILITIES,
    STAGE_PAD_PREP,
    STAGE_ROADS_PIPES,
)
from mine.trace import SimTracer
from mine.world import World


def _stage(w: World, tool_name: str, **kwargs) -> dict:
    r1 = tools.TOOLS[tool_name](w, **kwargs)
    assert r1["ok"], f"{tool_name} propose failed: {r1}"
    r2 = tools.confirm_build(w)
    assert r2["ok"], f"{tool_name} confirm failed: {r2}"
    return r2


def test_v2_staged_construction_dependency_order_durations_equipment_and_cost_burn(tmp_path):
    """Step hour-by-hour through Stage 1 -> Stage 4 construction and verify every engineering invariant."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.set_geology_seed(w, seed_code="AU-EASY-101")["ok"]
    assert tools.set_blueprint_mode(w, enabled=True)["ok"]

    _stage(w, "propose_pit", x=155, y=150, width=85, length=75, depth=20)
    _stage(w, "propose_topsoil_stockpile", x=50, y=155, width=65, length=55, lift_height=5)
    _stage(w, "propose_dump", x=325, y=245, width=90, length=80, lift_height=10)
    _stage(w, "propose_stockpile", x=325, y=135, width=80, length=80, lift_height=10)
    _stage(w, "propose_haul_road", points=[[150, 185], [120, 185]])
    _stage(w, "propose_haul_road", points=[[245, 185], [295, 185], [295, 285], [320, 285]])
    _stage(w, "propose_haul_road", points=[[295, 185], [320, 175]])
    _stage(w, "propose_plant", x=185, y=275, width=65, length=45, route="cil", throughput_tpd=4000, recovery=0.92)
    _stage(w, "propose_tsf", x=45, y=265, width=105, length=85, dam_height_m=15)
    _stage(w, "propose_water_pond", x=185, y=55, width=60, length=45, kind="contact_pond", depth_m=6)
    _stage(w, "propose_conveyor", stockpile_id=3, plant_id=1, points=[[325, 195], [250, 295]])
    _stage(w, "propose_pipeline", plant_id=1, tsf_id=1, points=[[185, 295], [150, 295]])
    _stage(w, "propose_water_pipe", points=[[200, 150], [215, 100]], capacity_m3_day=4500)

    assert tools.assign_excavator(w, pit_id=1, dump_id=2, stockpile_id=3)["ok"]
    w.sim.auto_blast = True

    # Approve Blueprint -> auto-queues Stage 1 Early Works (laydown, office, access road)
    r_app = tools.approve_blueprint(w, start_sim=False)
    assert r_app["ok"], r_app
    bp = w.sim.blueprint
    stage1_kinds = {t.kind for t in bp.tasks if t.stage == STAGE_EARLY_WORKS}
    assert stage1_kinds == {"early_works_laydown", "early_works_office", "early_works_access"}

    # Verify every task has an accurate equipment label and positive duration
    for t in bp.tasks:
        assert t.equipment_label == EQUIPMENT_LABELS.get(t.kind, "Civil Crew")
        assert t.duration_s >= 1800.0

    expected_total_h = sum(t.duration_s for t in bp.tasks) / 3600.0
    expected_total_capex = sum(t.capex_usd for t in bp.tasks)

    tracer = SimTracer("V2_construction", scenario="AU-EASY-101")
    built_at: dict[int, float] = {}

    # Step in 2-hour increments until all tasks are built
    max_hours = int(expected_total_h) + 24
    for h in range(0, max_hours, 2):
        tasks_by_id = {t.id: t for t in bp.tasks}
        # Dependency invariant at EVERY step: no task may start building or finish before all depends_on are 'built'
        for t in bp.tasks:
            if t.status in ("building", "built"):
                for dep_id in t.depends_on:
                    dep = tasks_by_id[dep_id]
                    assert dep.status == "built", (
                        f"Dependency violation at t={w.sim.env.now/3600:.1f}h: "
                        f"task {t.id} ({t.kind}, stage {t.stage}) is '{t.status}' before dep {dep.id} ({dep.kind}) is built"
                    )
            if t.status == "built" and t.id not in built_at:
                built_at[t.id] = float(w.sim.env.now)

        # Nothing exists before it's built: mining & milling stay at 0 while prerequisites are unbuilt
        if bp.has_unbuilt_core_works():
            assert w.sim.dug_t == 0.0, f"Mining started early at t={w.sim.env.now/3600:.1f}h before Stage 1-3 finished!"
        if not bp.is_built("plant:1"):
            assert w.sim.ore_processed_t == 0.0, f"Plant milled ore before plant:1 was built!"

        tracer.record_sim(w.sim)
        if all(t.status == "built" for t in bp.tasks):
            break
        w.advance(2 * 3600.0)

    # All tasks must finish at the expected total schedule duration (within 1 step = 2 h)
    assert all(t.status == "built" for t in bp.tasks), "Not all blueprint tasks completed!"
    completion_h = w.sim.env.now / 3600.0
    assert completion_h == pytest.approx(expected_total_h, abs=2.1)

    # Strict stage ordering: Stage 1 <= Stage 2 <= Stage 3 <= Stage 4
    stage_max = {s: max(built_at[t.id] for t in bp.tasks if t.stage == s) for s in (STAGE_EARLY_WORKS, STAGE_ROADS_PIPES, STAGE_PAD_PREP, STAGE_FACILITIES)}
    stage_min = {s: min(built_at[t.id] for t in bp.tasks if t.stage == s) for s in (STAGE_EARLY_WORKS, STAGE_ROADS_PIPES, STAGE_PAD_PREP, STAGE_FACILITIES)}
    assert stage_max[STAGE_EARLY_WORKS] <= stage_min[STAGE_ROADS_PIPES]
    assert stage_max[STAGE_ROADS_PIPES] <= stage_min[STAGE_PAD_PREP]
    assert stage_max[STAGE_PAD_PREP] <= stage_min[STAGE_FACILITIES]

    # Monotonic progress & CAPEX burn with zero double-counting at completion
    assert tracer.is_monotonic_nondecreasing("bp_overall_progress")
    assert tracer.is_monotonic_nondecreasing("capex_usd")
    ec_final = w.sim.economics()
    # Final infra CAPEX = built layout CAPEX + Stage 1 Early Works CAPEX (exact match to sum of task CAPEX!)
    assert ec_final["capex_usd"] == pytest.approx(expected_total_capex + ec_final["equipment_capex_usd"], abs=25.0)
    assert tracer.max_abs("mass_balance_error_t") < 1e-6
    assert tracer.max_abs("water_balance_error_m3") < 1e-6

    assert tracer.write_json(tmp_path / "v2_construction_trace.json").exists()
    assert tracer.write_csv(tmp_path / "v2_construction_trace.csv").exists()


def test_v2_concurrent_blueprint_expansions_build_while_mine_operates(tmp_path):
    """Mid-run pushbacks, dump lift expansions, TSF raises & new dumps build progressively while mining continues."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(24 * 3600.0)

    pit = w.sim.mine_layout.pits[1]
    dump = w.sim.mine_layout.dumps[2]
    tsf = w.sim.mine_layout.tsfs[1]
    orig_pit_l = pit.rect[3]
    orig_dump_lifts = dump.max_lifts
    orig_tsf_h = tsf.dam_height_m
    dug_before_exp = w.sim.dug_t
    assert dug_before_exp > 5000.0

    # Draft 3 Stage 5 expansions in Blueprint Mode (nothing changes yet!)
    r_pb = tools.draft_blueprint_expansion(w, kind="pit_pushback", target_id=1, direction="north", expand_m=10.0)
    assert r_pb["ok"], r_pb
    r_dl = tools.draft_blueprint_expansion(w, kind="dump_lift", target_id=2, extra_lifts=1)
    assert r_dl["ok"], r_dl
    r_tr = tools.draft_blueprint_expansion(w, kind="tsf_raise", target_id=1, raise_m=3.0)
    assert r_tr["ok"], r_tr

    # Invariant: before approval, live geometry is UNCHANGED (no instant pop-in!)
    assert pit.rect[3] == orig_pit_l
    assert dump.max_lifts == orig_dump_lifts
    assert tsf.dam_height_m == orig_tsf_h

    # Approve and step 4 hours at a time while mining continues concurrently!
    assert tools.approve_blueprint(w, start_sim=False)["ok"]
    tracer = SimTracer("V2_expansions", scenario="copper_flotation")
    saw_building_while_mining = False
    for _ in range(18):
        w.advance(4 * 3600.0)
        tracer.record_sim(w.sim)
        exp_tasks = [t for t in w.sim.blueprint.tasks if t.stage == STAGE_EXPANSION]
        if any(t.status == "building" for t in exp_tasks) and w.sim.dug_t > dug_before_exp:
            saw_building_while_mining = True
        if all(t.status == "built" for t in exp_tasks):
            break

    assert saw_building_while_mining, "Mine must keep operating while Stage 5 expansions build!"
    assert all(t.status == "built" for t in w.sim.blueprint.tasks if t.stage == STAGE_EXPANSION)
    # Geometry updated ONLY after each expansion finished building
    assert pit.rect[3] == pytest.approx(orig_pit_l + 10.0, abs=1e-3)
    assert dump.max_lifts == orig_dump_lifts + 1
    assert tsf.dam_height_m == pytest.approx(orig_tsf_h + 3.0, abs=1e-3)
    assert tracer.is_monotonic_nondecreasing("dug_t")
    assert tracer.max_abs("mass_balance_error_t") < 1e-4
    assert tracer.max_abs("water_balance_error_m3") < 1e-3
    assert tracer.write_csv(tmp_path / "v2_expansions_trace.csv").exists()
