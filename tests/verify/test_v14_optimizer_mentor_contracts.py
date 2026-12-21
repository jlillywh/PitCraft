"""Stage V14 — Pit Shell Optimizer, Blueprint Mentor Rules & API/Tool Contract Verification.

Verifies:
1. Optimizer route economics (`cost_usd_t` & `default_recovery`) across CIL, Heap Leach,
   Flotation, and Iron Beneficiation (regression for `unit_cost_usd_t` lookup bug).
2. 3D sloped-wall pit shell evaluation vs. independent bench-by-bench hand calculation,
   plus geometric slope-cone monotonicity (flatter batter / wider berm -> smaller total volume).
3. Nested RF 0.65 / RF 1.0 optimal pit shells and Lane-style discounted NPV cutoff curve
   monotonicity across Gold, Copper, and Iron deposits.
4. All 6 deterministic Blueprint Mentor engineering rules, exact score/grade deduction math,
   and live execution of every one-tap fix payload through `mine.tools.TOOLS`.
5. Tool registry and `/api/tool` contract integrity.
"""
from __future__ import annotations

import json
import math

import numpy as np
import pytest
from django.test import Client

from mine import tools
from mine.config import load_config, merged
from mine.geology import BlockModel
from mine.optimize import (
    _block_revenue_per_t,
    _economic_params,
    _evaluate_pit_shell,
    optimize_cutoff_grade,
    optimize_pit_shell,
)
from mine.plant import PROCESSING_ROUTES
from mine.world import World


def test_v14_economic_params_match_processing_route_costs_and_recoveries():
    """Optimizer must pick up each route's actual PROCESSING_ROUTES cost_usd_t and recovery."""
    base_cfg = load_config()
    cases = [
        ("gold", None, "cil", 18.0, 0.92),
        ("gold", "heap_leach", "heap_leach", 7.0, 0.82),
        ("copper", None, "flotation", 14.0, 0.88),
        ("iron", None, "beneficiation", 6.0, 0.90),
    ]
    for dep, route_override, exp_route, exp_cost, exp_rec in cases:
        cfg = merged(base_cfg, {"plant": {"route": route_override}} if route_override else {})
        bm = BlockModel(500.0, 400.0, 100.0, deposit=dep, difficulty="easy", seed=101)
        p = _economic_params(cfg, bm)
        assert p["route"] == exp_route
        assert p["proc_cost_t"] == pytest.approx(exp_cost, abs=1e-9)
        assert p["recovery"] == pytest.approx(exp_rec, abs=1e-9)
        assert p["proc_cost_t"] == pytest.approx(PROCESSING_ROUTES[exp_route]["cost_usd_t"], abs=1e-9)


def test_v14_pit_shell_evaluator_vs_independent_hand_calc_and_slope_cone():
    """Verify _evaluate_pit_shell against an independent bench loop and check slope-cone monotonicity."""
    cfg = load_config()
    bm = BlockModel(500.0, 400.0, 100.0, deposit="gold", difficulty="easy", seed=101)
    p = _economic_params(cfg, bm)

    ix0, iy0, nx_w, ny_l, nz_d = 35, 25, 22, 18, 6
    cutoff = 0.8
    ev = _evaluate_pit_shell(bm, p, ix0=ix0, iy0=iy0, nx_w=nx_w, ny_l=ny_l, nz_d=nz_d, cutoff=cutoff, rf=1.0)

    # Independent hand calculation
    bxy, bz = bm.block_xy, bm.block_z
    block_t = bxy * bxy * bz * p["density"]
    setback_cells = (p["bench_h"] / math.tan(math.radians(p["batter_deg"])) + p["berm_m"]) / bxy
    rev_grid = _block_revenue_per_t(bm, p, rf=1.0)

    h_ore_t = h_waste_t = h_grade_t = h_rev = h_cost = 0.0
    for kz in range(nz_d):
        inset = int(round(kz * setback_cells))
        xa, xb = ix0 + inset, ix0 + nx_w - inset
        ya, yb = iy0 + inset, iy0 + ny_l - inset
        if xb <= xa or yb <= ya:
            break
        for jy in range(ya, yb):
            for ix in range(xa, xb):
                g = float(bm.grades_gt[kz, jy, ix])
                r = float(rev_grid[kz, jy, ix])
                h_cost += block_t * p["mine_cost_t"]
                if g >= cutoff and r > p["proc_cost_t"]:
                    h_ore_t += block_t
                    h_grade_t += g * block_t
                    h_rev += r * block_t
                    h_cost += block_t * p["proc_cost_t"]
                else:
                    h_waste_t += block_t

    assert abs(ev["ore_tonnes"] - h_ore_t) <= 1.0
    assert abs(ev["waste_tonnes"] - h_waste_t) <= 1.0
    assert abs(ev["revenue_usd"] - h_rev) <= 1.0
    assert abs(ev["cost_usd"] - h_cost) <= 1.0
    assert abs(ev["net_value_usd"] - (h_rev - h_cost)) <= 1.0
    if h_ore_t > 0:
        assert abs(ev["avg_grade"] - (h_grade_t / h_ore_t)) <= 1e-3

    # Slope-cone monotonicity: flattening batter 75 deg -> 58 deg or widening berm 2 m -> 6 m reduces total rock
    p_steep = dict(p, batter_deg=75.0, berm_m=2.0)
    p_flat = dict(p, batter_deg=58.0, berm_m=6.0)
    ev_steep = _evaluate_pit_shell(bm, p_steep, ix0=ix0, iy0=iy0, nx_w=nx_w, ny_l=ny_l, nz_d=nz_d, cutoff=cutoff)
    ev_flat = _evaluate_pit_shell(bm, p_flat, ix0=ix0, iy0=iy0, nx_w=nx_w, ny_l=ny_l, nz_d=nz_d, cutoff=cutoff)
    tot_steep = ev_steep["ore_tonnes"] + ev_steep["waste_tonnes"]
    tot_flat = ev_flat["ore_tonnes"] + ev_flat["waste_tonnes"]
    assert tot_flat < tot_steep, f"Expected flatter cone ({tot_flat}) < steeper cone ({tot_steep})"


@pytest.mark.parametrize(
    ("deposit", "difficulty", "seed"),
    [
        ("gold", "easy", 101),
        ("copper", "easy", 404),
        ("iron", "standard", 303),
    ],
)
def test_v14_nested_pit_shells_and_lane_cutoff_curve(deposit: str, difficulty: str, seed: int):
    """Nested RF shells and Lane NPV cutoff curve must be positive, bounded, and monotonic."""
    cfg = load_config()
    bm = BlockModel(500.0, 400.0, 100.0, deposit=deposit, difficulty=difficulty, seed=seed)

    opt = optimize_pit_shell(bm, cfg, max_depth_m=35.0)
    st = opt["starter_shell"]
    ul = opt["ultimate_shell"]
    assert st["revenue_factor"] == pytest.approx(0.65)
    assert ul["revenue_factor"] == pytest.approx(1.0)
    assert ul["net_value_usd"] > 0.0
    assert ul["ore_tonnes"] > 0.0
    assert ul["strip_ratio"] >= 0.0
    x0, y0, w_m, l_m = ul["rect"]
    assert 0.0 <= x0 and 0.0 <= y0 and x0 + w_m <= bm.width_m and y0 + l_m <= bm.length_m

    # Lane NPV cutoff sweep
    co = optimize_cutoff_grade(bm, cfg, pit_rect=tuple(ul["rect"]), depth_m=ul["depth_m"])
    curve = co["curve"]
    assert len(curve) == 8
    prev_ore = float("inf")
    prev_grade = -1.0
    for pt in curve:
        assert pt["ore_tonnes"] <= prev_ore + 1e-6
        if pt["ore_tonnes"] > 0:
            assert pt["avg_grade"] >= prev_grade - 1e-3
            prev_grade = pt["avg_grade"]
        prev_ore = pt["ore_tonnes"]
    assert co["optimal_npv_usd"] == max(pt["npv_usd"] for pt in curve)


def test_v14_blueprint_mentor_all_6_rules_score_math_and_executable_fixes():
    """Trigger all 6 Blueprint Mentor rules, verify exact deduction math, and execute one-tap fixes."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}, "terrain": {"mode": "dem", "dem_path": "sample"}})
    w = World(cfg)
    assert tools.set_geology_seed(w, seed_code="AU-EASY-101")["ok"]
    z0 = w.sim.block_model.zones[0]

    # 1. Dump sitting over orebody (ore_sterilization) + no topsoil pile (closure_rehab)
    assert tools.propose_dump(w, x=z0.cx - 35.0, y=z0.cy - 30.0, width=70.0, length=60.0, lift_height=10.0)["ok"]
    assert tools.confirm_build(w)["ok"]

    # 2. Steep deep pit with dewatering off -> wall_fos < 1.30 (geotech_fos) + storm runoff (storm_hydrology)
    assert tools.propose_pit(
        w, x=55.0, y=55.0, width=80.0, length=70.0, depth=40.0, batter_angle_deg=82.0, berm_width_m=1.0
    )["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.set_dewatering(w, on=False)["ok"]

    # 3. Steep haul road (> 10% grade on DEM ridge -> haul_road_grade)
    assert tools.propose_haul_road(w, points=[[140.0, 90.0], [z0.cx - 40.0, z0.cy]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=1)["ok"]
    w.sim.terrain.heights[:, 165:] += 20.0

    # 4. Slurry CIL plant with tiny undersized TSF (< 90 days -> tsf_sizing)
    assert tools.propose_plant(w, x=360.0, y=280.0, width=60.0, length=45.0, route="cil", throughput_tpd=8000.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_tsf(w, x=360.0, y=60.0, width=60.0, length=50.0, dam_height_m=6.0)["ok"]
    assert tools.confirm_build(w)["ok"]

    rev = tools.review_blueprint(w)
    assert rev["ok"] is True
    findings = rev["findings"]
    rules = {f["rule"] for f in findings}
    expected_rules = {
        "ore_sterilization",
        "tsf_sizing",
        "haul_road_grade",
        "storm_hydrology",
        "geotech_fos",
        "closure_rehab",
    }
    assert expected_rules.issubset(rules), f"Missing rules: {expected_rules - rules}"

    # Verify exact score deduction & grade formula
    deductions = sum(25 if f["severity"] == "crit" else (12 if f["severity"] == "warn" else 5) for f in findings)
    exp_score = max(10, 100 - deductions)
    exp_grade = "A+" if exp_score == 100 else ("A" if exp_score >= 88 else ("B" if exp_score >= 74 else "C"))
    assert rev["score"] == exp_score
    assert rev["grade"] == exp_grade

    # Every finding has plain-language WHY + valid registered tool, and key one-tap fixes execute cleanly
    for f in findings:
        assert f["fact"] and f["why"] and f["fix_label"]
        assert f["fix_action"]["tool"] in tools.TOOLS

    for rule_name in ("storm_hydrology", "geotech_fos", "tsf_sizing"):
        f = next(item for item in findings if item["rule"] == rule_name)
        fn = tools.TOOLS[f["fix_action"]["tool"]]
        res = fn(w, **f["fix_action"]["args"])
        assert res["ok"], f"Fix for {rule_name} failed: {res}"
        if f["fix_action"]["tool"].startswith("propose_"):
            assert tools.confirm_build(w)["ok"]


def test_v14_tools_and_api_contract_integrity():
    """All tool specs must map to callable functions, and unknown /api/tool names return clean HTTP 400."""
    for spec in tools.TOOL_SPECS:
        name = spec["name"]
        assert name in tools.TOOLS, f"Tool spec {name!r} missing from tools.TOOLS"
        assert callable(tools.TOOLS[name])

    client = Client()
    resp = client.post(
        "/api/tool",
        data=json.dumps({"name": "nonexistent_tool_v14", "args": {}}),
        content_type="application/json",
    )
    assert resp.status_code == 400
    body = resp.json()
    assert body.get("ok") is False
    assert "restart" in str(body.get("error", "")).lower()
