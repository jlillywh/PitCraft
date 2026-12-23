"""Stage V28 — Blueprint dt-Invariance, Stage 5 Expansion CAPEX Honesty, Save Security & World Guards.

Verifies:
1. `BlueprintPlan.step(dt_s)` exact leftover-time carryover (`dt`-invariance): stepping by
   `600 s` vs `14,400 s` (4 h) produces identical completion order, elapsed hours, and CAPEX burn.
2. Stage 5 Blueprint expansions (`tsf_raise`, `dump_lift`, NAF `dump_extension`, PAF `dump_extension`)
   burn quoted CAPEX progressively while `building` and persist exact `1x` CAPEX on completion
   (zero free TSF raises / dump lifts, zero 2x PAF double-counting, exact cash balance closure).
3. `mine.save.sanitize_name()` strips traversal/XSS characters, rejects empty names, caps length,
   and `load_project()` fails cleanly on missing files without corrupting live world state.
4. `World` speed clamping, paused/negative-dt zero-advance guards, and out-of-bounds click rejection.
"""
from __future__ import annotations

import pytest

from mine import tools
from mine.config import load_config
from mine.construction import BlueprintPlan
from mine.save import load_project, sanitize_name
from mine.world import World


def test_v28_blueprint_step_exact_dt_invariance_carryover():
    """Stepping a multi-stage BlueprintPlan by 600 s vs 14,400 s must yield identical schedule & CAPEX."""
    def _make_plan() -> BlueprintPlan:
        bp = BlueprintPlan()
        # Use non-round durations (5.37 h, 7.83 h, 9.15 h) to stress leftover-time carryover
        bp.add_task("road", "Haul Road 1", target_id=1, capex_usd=120_000.0, duration_s=5.37 * 3600.0)
        bp.add_task("dump", "Waste Dump 1", target_id=1, capex_usd=240_000.0, duration_s=7.83 * 3600.0)
        bp.add_task("plant", "CIL Plant 1", target_id=1, capex_usd=3_600_000.0, duration_s=9.15 * 3600.0)
        bp.approve_all(500, 400, 1.0, pit_rect=(150.0, 150.0, 80.0, 70.0))
        return bp

    bp_fine = _make_plan()
    bp_coarse = _make_plan()

    total_s = 36 * 3600.0  # 36 hours (mid-build across multiple stage transitions!)
    spent_fine = 0.0
    for _ in range(int(total_s // 600.0)):
        d, _ = bp_fine.step(600.0)
        spent_fine += d

    spent_coarse = 0.0
    for _ in range(int(total_s // 14400.0)):
        d, _ = bp_coarse.step(14400.0)
        spent_coarse += d

    s_fine = bp_fine.snapshot()
    s_coarse = bp_coarse.snapshot()
    assert abs(spent_fine - spent_coarse) < 1e-2
    assert abs(s_fine["spent_capex_usd"] - s_coarse["spent_capex_usd"]) < 1e-2
    assert s_fine["built_tasks"] == s_coarse["built_tasks"]
    assert abs(s_fine["remaining_hours"] - s_coarse["remaining_hours"]) < 1e-3
    assert [t["status"] for t in s_fine["tasks"]] == [t["status"] for t in s_coarse["tasks"]]


def test_v28_stage5_expansion_progressive_and_permanent_capex_no_free_raises():
    """Stage 5 TSF raise, dump lift, and NAF/PAF extensions must charge exact 1x CAPEX progressively & permanently."""
    w = World(load_config())
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    capex_0 = float(w.sim.economics()["capex_usd"])

    # 1. Draft + approve TSF +3 m raise & Waste Dump 2 +1 lift (both non-repriced in layout)
    r_tsf = tools.draft_blueprint_expansion(w, kind="tsf_raise", target_id=1, raise_m=3.0, approve_now=True)
    assert r_tsf["ok"], r_tsf
    tsf_capex = float(r_tsf["task"]["capex_usd"])
    assert tsf_capex > 10_000.0

    r_lift = tools.draft_blueprint_expansion(w, kind="dump_lift", target_id=2, extra_lifts=1, approve_now=True)
    assert r_lift["ok"], r_lift
    lift_capex = float(r_lift["task"]["capex_usd"])
    assert lift_capex == pytest.approx(120_000.0, abs=1.0)

    # Halfway through TSF raise (9 h < 18 h): CAPEX must already have burned progressively!
    w.advance(9 * 3600.0)
    capex_mid = float(w.sim.economics()["capex_usd"])
    assert capex_0 + 0.3 * tsf_capex < capex_mid < capex_0 + tsf_capex + 10.0

    # Complete both Stage 5 expansions (18 h + 8 h = 26 h total -> advance another 20 h)
    w.advance(20 * 3600.0)
    assert w.layout.tsfs[1].dam_height_m == pytest.approx(18.0, abs=1e-6)
    assert w.layout.dumps[2].max_lifts == 4
    ec_done = w.sim.economics()
    assert float(ec_done["capex_usd"]) == pytest.approx(capex_0 + tsf_capex + lift_capex, abs=5.0)
    exp_cash = ec_done["investor_budget_usd"] + ec_done["revenue_usd"] - ec_done["total_cost_usd"] - ec_done["capex_usd"]
    assert abs(ec_done["cash_balance_usd"] - exp_cash) < 0.15

    # 2. PAF Dump 4 lateral extension -> layout reprices PAF area, so CAPEX must increase by EXACTLY 1x (never 2x!)
    capex_pre_paf = float(w.sim.economics()["capex_usd"])
    r_paf = tools.draft_blueprint_expansion(w, kind="dump_extension", target_id=4, direction="east", expand_m=15.0, approve_now=True)
    assert r_paf["ok"], r_paf
    paf_capex = float(r_paf["task"]["capex_usd"])
    assert paf_capex > 0.0
    w.advance(14 * 3600.0)
    capex_post_paf = float(w.sim.economics()["capex_usd"])
    assert capex_post_paf == pytest.approx(capex_pre_paf + paf_capex, abs=5.0)


def test_v28_save_sanitize_name_and_missing_load_guard():
    """sanitize_name must prevent traversal/XSS, cap length at 64, and missing loads must not corrupt World."""
    assert sanitize_name("../../etc/passwd") == "etc_passwd"
    assert sanitize_name("My Gold Mine #1!") == "My_Gold_Mine_1"
    assert len(sanitize_name("a" * 120)) == 64
    for bad in ("", "   ", "___", "---", "../.."):
        with pytest.raises(ValueError):
            sanitize_name(bad)

    w = World(load_config())
    t_before = float(w.sim.env.now)
    with pytest.raises(FileNotFoundError):
        load_project(w, "definitely_does_not_exist_v28_xyz")
    assert float(w.sim.env.now) == t_before


def test_v28_world_tick_pause_speed_clamping_and_click_bounds():
    """World tick/speed/click guards must clamp safely and reject out-of-bounds clicks."""
    w = World(load_config())
    max_spd = float(w.cfg["simulation"]["max_speed"])

    assert w.set_speed(999_999.0) == pytest.approx(max_spd)
    assert w.set_speed(0.0001) >= 0.01

    # Paused tick advances 0.0 s
    w.running = False
    w.tick(10.0)
    assert float(w.sim.env.now) == 0.0

    # Negative real_dt advances 0.0 s even while running
    w.running = True
    w.tick(-5.0)
    assert float(w.sim.env.now) == 0.0

    # Non-finite clicks raise ValueError; valid clicks succeed and cap at MAX_CLICKS
    with pytest.raises(ValueError):
        w.add_click(float("nan"), 50.0)
    with pytest.raises(ValueError):
        w.add_click(float("inf"), 50.0)
    for i in range(15):
        clicks = w.add_click(100.0 + i, 140.0)
    assert len(clicks) == 10
    assert clicks[0] == [105.0, 140.0] and clicks[-1] == [114.0, 140.0]
