"""Stage V7 — Closure Verification: rehab areas, topsoil conservation, closure bond hand-calc & Mission 4 end state."""
from __future__ import annotations

import pytest

from mine import save, tools
from mine.config import load_config, merged
from mine.trace import SimTracer
from mine.world import World


def test_v7_progressive_rehab_topsoil_conservation_closure_bond_and_hand_calc(tmp_path):
    """Verify progressive 50% -> 100% dump rehab against hand calculations, topsoil closure & save round-trip."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(2 * 86400.0)

    cl = cfg.get("closure", {})
    rehab_rate = float(cl.get("rehab_cost_usd_m2", 8.50))
    bond_rate = float(cl.get("closure_bond_usd_m2", 4.00))

    # Pick waste dump 2 (and note total waste dump area if PAF dump 4 is also waste)
    waste_dumps = [d for d in w.sim.mine_layout.dumps.values() if d.kind == "waste"]
    total_waste_area = sum(float(d.cells.size * w.sim.terrain.cell_area) for d in waste_dumps)
    d2 = w.sim.mine_layout.dumps[2]
    d2_area = float(d2.cells.size * w.sim.terrain.cell_area)

    tracer = SimTracer("V7_closure", scenario="copper_flotation")
    lc0 = w.sim.lifecycle_economics()
    assert lc0["rehab_area_m2"] == 0.0
    assert lc0["closure_bond_usd"] == pytest.approx(lc0["disturbed_area_m2"] * bond_rate, abs=1.0)
    tracer.record_sim(w.sim, phase="pre_rehab")

    def _check_topsoil_conservation():
        ts_on_piles = sum(d.placed_tonnes for d in w.sim.mine_layout.dumps.values() if d.kind == "topsoil")
        assert ts_on_piles >= -1e-6
        assert w.sim.topsoil_stripped_t == pytest.approx(ts_on_piles + w.sim.topsoil_rehab_t, abs=1e-2)

    _check_topsoil_conservation()

    # Step 1: 50% progressive rehabilitation of Waste Dump 2
    r50 = tools.rehabilitate_dump(w, dump_id=2, fraction=0.50)
    assert r50["ok"], r50
    _check_topsoil_conservation()
    assert d2.rehab_area_m2 == pytest.approx(0.50 * d2_area, abs=0.5)
    assert w.sim.rehab_cost_usd == pytest.approx(0.50 * d2_area * rehab_rate, abs=1.0)
    lc50 = w.sim.lifecycle_economics()
    assert lc50["closure_bond_usd"] == pytest.approx((lc50["disturbed_area_m2"] - lc50["rehab_area_m2"]) * bond_rate, abs=1.0)
    assert lc50["closure_bond_usd"] < lc0["closure_bond_usd"]
    tracer.record_sim(w.sim, phase="rehab_50pct")

    # Step 2: 100% rehabilitation of all waste/PAF dumps
    for did, d in sorted(w.sim.mine_layout.dumps.items()):
        if d.kind == "waste":
            r100 = tools.rehabilitate_dump(w, dump_id=did, fraction=1.0)
            assert r100["ok"], r100
    _check_topsoil_conservation()
    lc100 = w.sim.lifecycle_economics()
    assert lc100["rehab_area_m2"] == pytest.approx(total_waste_area, abs=1.0)
    assert lc100["waste_rehab_pct"] == pytest.approx(100.0, abs=0.1)
    assert w.sim.rehab_cost_usd == pytest.approx(total_waste_area * rehab_rate, abs=2.0)
    assert lc100["closure_bond_usd"] == pytest.approx(lc0["closure_bond_usd"] - total_waste_area * bond_rate, abs=2.0)
    tracer.record_sim(w.sim, phase="rehab_100pct")

    # Duplicate 100% rehab rejected cleanly (no double-spend)
    dup = tools.rehabilitate_dump(w, dump_id=2, fraction=1.0)
    assert dup["ok"] is False

    # Save & reload preserves end-state closure fields identically
    save.save_project(w, name="v7_closure", saves_dir=tmp_path)
    w2 = World(cfg)
    save.load_project(w2, name="v7_closure", saves_dir=tmp_path)
    lc_loaded = w2.sim.lifecycle_economics()
    assert lc_loaded["waste_rehab_pct"] == pytest.approx(100.0, abs=0.1)
    assert lc_loaded["closure_bond_usd"] == pytest.approx(lc100["closure_bond_usd"], abs=1.0)
    assert w2.sim.topsoil_rehab_t == pytest.approx(w.sim.topsoil_rehab_t, abs=1e-2)
    assert tracer.max_abs("mass_balance_error_t") < 1e-4
    assert tracer.max_abs("water_balance_error_m3") < 1e-3
    assert tracer.write_json(tmp_path / "v7_closure_trace.json").exists()
    assert tracer.write_csv(tmp_path / "v7_closure_trace.csv").exists()


def test_v7_campaign_mission4_responsible_closure_end_state():
    """End-to-end Mission 4 (CU-EASY-404) closure: positive NPV + 100% waste rehab + FoS >= 1.30 + 0 discharge = 3/3 stars."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.set_geology_seed(w, seed_code="CU-EASY-404")["ok"]
    w.sim.active_mission_id = "m4_positive_npv_closure"
    assert tools.set_blueprint_mode(w, enabled=True)["ok"]

    def _st(name, **kw):
        assert tools.TOOLS[name](w, **kw)["ok"]
        assert tools.confirm_build(w)["ok"]

    _st("propose_pit", x=140, y=155, width=90, length=80, depth=35)
    _st("propose_topsoil_stockpile", x=40, y=155, width=65, length=55, lift_height=5)
    _st("propose_dump", x=325, y=245, width=90, length=80, lift_height=10)
    _st("propose_stockpile", x=325, y=135, width=80, length=80, lift_height=10)
    _st("propose_haul_road", points=[[135, 195], [110, 195]])
    _st("propose_haul_road", points=[[235, 195], [295, 195], [295, 285], [320, 285]])
    _st("propose_haul_road", points=[[295, 195], [320, 175]])
    _st("propose_plant", x=190, y=285, width=65, length=45, route="heap_leach", throughput_tpd=8000, recovery=0.80)
    _st("propose_conveyor", stockpile_id=3, plant_id=1, points=[[325, 200], [255, 305]])
    assert tools.assign_excavator(w, pit_id=1, dump_id=2, stockpile_id=3)["ok"]
    assert tools.buy_equipment(w, kind="excavator", count=1)["ok"]
    assert tools.set_fleet(w, count=5)["ok"]
    w.sim.auto_blast = False
    assert tools.approve_blueprint(w, start_sim=False)["ok"]
    w.advance(5 * 86400.0)
    r_ts = tools.strip_topsoil(w, pit_id=1, simulated=False)
    assert r_ts["ok"], r_ts
    r_ob = tools.strip_overburden(w, pit_id=1)
    assert r_ob["ok"], r_ob
    w.sim.auto_blast = True
    w.advance(16 * 86400.0)
    assert tools.rehabilitate_dump(w, dump_id=2, fraction=1.0)["ok"]

    ev = tools.evaluate_campaign_mission(w)
    assert ev["ok"] and ev["completed"] and ev["stars"] == 3
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-4)
    assert w.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-3)
