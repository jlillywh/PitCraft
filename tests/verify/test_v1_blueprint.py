"""Stage V1 — Blueprint Verification: layout validation, hand-calculated CAPEX & schedule, and seeded determinism."""
from __future__ import annotations

import math

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.construction import DEFAULT_DURATIONS_H
from mine.plant import (
    estimate_conveyor_capex_usd,
    estimate_pipeline_capex_usd,
    estimate_plant_capex_usd,
    estimate_road_capex_usd,
    estimate_tsf_capex_usd,
    estimate_water_pipe_capex_usd,
    estimate_water_pond_capex_usd,
)
from mine.trace import SimTracer
from mine.world import World


def _stage(w: World, tool_name: str, **kwargs) -> dict:
    r1 = tools.TOOLS[tool_name](w, **kwargs)
    assert r1["ok"], f"{tool_name} propose failed: {r1}"
    r2 = tools.confirm_build(w)
    assert r2["ok"], f"{tool_name} confirm failed: {r2}"
    return r2


def test_v1_layout_validation_rules_overlap_bounds_road_and_ore_sterilization():
    """Verify placement rules: out-of-bounds, overlaps, road crossing pit, and ore sterilization warning."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.set_geology_seed(w, seed_code="AU-EASY-101")["ok"]
    assert tools.set_blueprint_mode(w, enabled=True)["ok"]

    # 1. Out-of-bounds pit rejected
    oob = tools.propose_pit(w, x=460, y=360, width=80, length=80, depth=20)
    assert oob["ok"] is False

    # 2. Place Pit 1 cleanly
    _stage(w, "propose_pit", x=155, y=150, width=85, length=75, depth=20)

    # 3. Overlapping waste dump on top of Pit 1 rejected
    ov_dump = tools.propose_dump(w, x=180, y=170, width=60, length=60, lift_height=10)
    assert ov_dump["ok"] is False

    # 4. Overlapping plant on top of Pit 1 rejected
    ov_plant = tools.propose_plant(w, x=170, y=160, width=50, length=40, route="cil", throughput_tpd=4000)
    assert ov_plant["ok"] is False

    # 5. Haul road segment crossing through Pit 1 rejected
    cross_road = tools.propose_haul_road(w, points=[[120, 185], [270, 185]])
    assert cross_road["ok"] is False

    # 6. Ore-body sterilization check: placing a waste dump directly on top of the high-grade core
    w2 = World(cfg)
    assert tools.set_geology_seed(w2, seed_code="AU-EASY-101")["ok"]
    assert tools.set_blueprint_mode(w2, enabled=True)["ok"]
    z0 = w2.sim.block_model.zones[0]
    dx = max(10.0, min(400.0, round(z0.cx - 40.0)))
    dy = max(10.0, min(300.0, round(z0.cy - 35.0)))
    _stage(w2, "propose_dump", x=dx, y=dy, width=80, length=70, lift_height=10)
    rev = tools.review_blueprint(w2)
    assert rev["ok"] is True
    rules = {f["rule"] for f in rev["findings"]}
    assert "ore_sterilization" in rules, f"Expected ore_sterilization finding, got {rev['findings']}"


def test_v1_blueprint_capex_and_schedule_match_independent_hand_calculation(tmp_path):
    """Independent hand calculation of every staged facility's CAPEX and duration vs blueprint preview."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.set_geology_seed(w, seed_code="AU-EASY-101")["ok"]
    assert tools.set_blueprint_mode(w, enabled=True)["ok"]

    tracer = SimTracer("V1_blueprint", scenario="AU-EASY-101")
    tracer.record_sim(w.sim, event="blueprint_start")

    # Stage a full integrated mine in 2D Blueprint Mode ($0 spent upfront!)
    _stage(w, "propose_pit", x=155, y=150, width=85, length=75, depth=20)
    _stage(w, "propose_topsoil_stockpile", x=50, y=155, width=65, length=55, lift_height=5)
    _stage(w, "propose_dump", x=325, y=245, width=90, length=80, lift_height=10)
    _stage(w, "propose_stockpile", x=325, y=135, width=80, length=80, lift_height=10)
    _stage(w, "propose_haul_road", points=[[150, 185], [120, 185]])
    _stage(w, "propose_haul_road", points=[[245, 185], [295, 185], [295, 285], [320, 285]])
    _stage(w, "propose_plant", x=185, y=275, width=65, length=45, route="cil", throughput_tpd=4000, recovery=0.92)
    _stage(w, "propose_tsf", x=45, y=265, width=105, length=85, dam_height_m=15)
    _stage(w, "propose_water_pond", x=185, y=55, width=60, length=45, kind="contact_pond", depth_m=6)
    _stage(w, "propose_conveyor", stockpile_id=3, plant_id=1, points=[[325, 195], [250, 295]])
    _stage(w, "propose_pipeline", plant_id=1, tsf_id=1, points=[[185, 295], [150, 295]])
    _stage(w, "propose_water_pipe", points=[[200, 150], [215, 100]], capacity_m3_day=4500)

    tracer.record_sim(w.sim, event="blueprint_staged")

    # Invariant 1: Zero upfront CAPEX spent & nothing exists as 'built' before approval!
    ec = w.sim.economics()
    assert ec["capex_usd"] == pytest.approx(0.0, abs=1e-6)
    assert ec["cash_balance_usd"] == pytest.approx(ec["investor_budget_usd"], abs=1e-6)
    bp = w.sim.blueprint.snapshot()
    assert bp["built_tasks"] == 0
    assert bp["unapproved_tasks"] == bp["total_tasks"]
    for ref, st in bp["facility_status"].items():
        assert st == "planned", f"Facility {ref} must remain 'planned' before approval, got '{st}'"

    # Invariant 2: Independent hand calculation of CAPEX across every staged component
    road1_len = math.hypot(120 - 150, 185 - 185)  # 30 m
    road2_len = (295 - 245) + (285 - 185) + (320 - 295)  # 50 + 100 + 25 = 175 m
    conv_len = math.hypot(250 - 325, 295 - 195)  # 125 m
    pipe_len = math.hypot(150 - 185, 295 - 295)  # 35 m
    wpipe_len = math.hypot(215 - 200, 100 - 150)  # sqrt(225+2500) = 52.2015 m

    hand_capex = (
        estimate_road_capex_usd(cfg, road1_len)
        + estimate_road_capex_usd(cfg, road2_len)
        + estimate_plant_capex_usd(cfg, "cil", 4000.0)
        + estimate_tsf_capex_usd(cfg, 105.0, 85.0)
        + estimate_water_pond_capex_usd(cfg, 60.0, 45.0)
        + estimate_conveyor_capex_usd(cfg, conv_len)
        + estimate_pipeline_capex_usd(cfg, pipe_len)
        + estimate_water_pipe_capex_usd(cfg, wpipe_len)
    )
    # Note: early works tasks are queued upon approve_blueprint, so pre-approval total_capex_usd equals staged items
    assert bp["total_capex_usd"] == pytest.approx(hand_capex, abs=10.0)

    # Invariant 3: Independent hand calculation of total build duration (hours)
    scale = float(cfg.get("blueprint", {}).get("duration_scale", 1.0))
    lin_h = lambda L: max(3.0, min(36.0, (L / 100.0) * 6.0))
    pad_h = lambda A: max(6.0, min(36.0, 6.0 + (A / 5000.0) * 6.0))
    hand_hours = (
        DEFAULT_DURATIONS_H["pit"]
        + pad_h(65.0 * 55.0)     # topsoil
        + pad_h(90.0 * 80.0)     # waste dump
        + pad_h(80.0 * 80.0)     # ore stockpile
        + lin_h(road1_len)       # road 1
        + lin_h(road2_len)       # road 2
        + DEFAULT_DURATIONS_H["plant"]
        + DEFAULT_DURATIONS_H["tsf"]
        + pad_h(60.0 * 45.0)     # contact water pond
        + lin_h(conv_len)        # ore conveyor
        + lin_h(pipe_len)        # slurry pipeline
        + lin_h(wpipe_len)       # water pipe
    ) * scale
    assert bp["remaining_hours"] == pytest.approx(hand_hours, abs=0.1)

    # Export machine-readable trace (JSON + CSV)
    jpath = tracer.write_json(tmp_path / "v1_trace.json")
    cpath = tracer.write_csv(tmp_path / "v1_trace.csv")
    assert jpath.exists() and cpath.exists()
    assert tracer.max_abs("mass_balance_error_t") == 0.0
    assert tracer.max_abs("water_balance_error_m3") == 0.0


@pytest.mark.parametrize("seed_code,route", [
    ("AU-EASY-101", "heap_leach"),
    ("CU-EASY-404", "flotation"),
    ("FE-STD-303", "beneficiation"),
])
def test_v1_seeded_blueprint_determinism_across_gold_copper_iron(seed_code: str, route: str):
    """Identical seeded layouts produce bit-for-bit identical CAPEX, schedule, and Mentor review."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})

    def _run_once():
        w = World(cfg)
        assert tools.set_geology_seed(w, seed_code=seed_code)["ok"]
        assert tools.set_blueprint_mode(w, enabled=True)["ok"]
        _stage(w, "propose_pit", x=155, y=150, width=85, length=75, depth=20)
        _stage(w, "propose_topsoil_stockpile", x=50, y=155, width=65, length=55, lift_height=5)
        _stage(w, "propose_dump", x=325, y=245, width=90, length=80, lift_height=10)
        _stage(w, "propose_stockpile", x=325, y=135, width=80, length=80, lift_height=10)
        _stage(w, "propose_plant", x=185, y=275, width=65, length=45, route=route, throughput_tpd=4000)
        bp = w.sim.blueprint.snapshot()
        rev = tools.review_blueprint(w)
        return (
            bp["total_capex_usd"],
            bp["remaining_hours"],
            bp["total_tasks"],
            rev["grade"],
            rev["score"],
            [f["id"] for f in rev["findings"]],
        )

    assert _run_once() == _run_once()
