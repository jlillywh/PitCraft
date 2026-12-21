"""Stage V17 — Campaign Missions (M1-M4), Starter Scenarios & Live Star-Scoring Integrity.

Verifies:
1. Every metric consumed by `evaluate_mission()` is genuinely emitted by live `MineSim.stats()`,
   including real `wall_fos` (regression for the `pit_wall_fos` key mismatch that previously
   defaulted FoS to 2.0 even on failing pit walls!).
2. Exact 0 / 1 / 2 / 3-star boundary rubrics, sequential M1 -> M2 -> M3 -> M4 unlock chain,
   and non-regressing `best_stars` high-water-mark persistence in isolated storage.
3. All 3 real-world commodity starter scenarios (`gold_heap_leach`, `copper_flotation`,
   `iron_beneficiation`) build cleanly, mill ore, earn revenue, and close mass/water balances.
4. All 4 campaign missions launch cleanly with exact `seed_code`, `climate_profile`,
   `investor_budget_usd`, `zero_discharge=True`, `blueprint.mode=True`, and `$0` initial CAPEX.
"""
from __future__ import annotations

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.missions import (
    CAMPAIGN_MISSIONS,
    evaluate_mission,
    list_missions_status,
    load_campaign_progress,
)
from mine.world import World


def test_v17_live_sim_stats_keys_and_real_wall_fos_enforcement():
    """Live sim.stats() must supply every mission metric, and unsafe wall_fos < 1.30 must fail Star 3."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.set_geology_seed(w, seed_code="AU-EASY-101")["ok"]

    # Build an unsafe steep deep pit with dewatering OFF -> real wall_fos < 1.30
    assert tools.propose_pit(
        w, x=150.0, y=150.0, width=85.0, length=75.0, depth=40.0, batter_angle_deg=84.0, berm_width_m=0.5
    )["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.set_dewatering(w, on=False)["ok"]

    st = w.sim.stats()
    required_keys = (
        "sim_time_s",
        "gold_recovered_oz",
        "capex_usd",
        "cash_balance_usd",
        "wall_fos",
        "river_discharge_m3",
        "pit_water_depth_m",
        "productivity_tph",
        "trucks",
        "avg_queue_min_per_load",
        "max_route_grade_pct",
        "mass_balance_error_t",
        "water_balance_error_m3",
        "npv_usd",
        "rehab_pct",
        "waste_rehab_pct",
    )
    for k in required_keys:
        assert k in st, f"Mission metric {k!r} missing from live sim.stats()"

    assert float(st["wall_fos"]) < 1.30, f"Expected unsafe wall_fos < 1.30, got {st['wall_fos']}"

    # Feed live unsafe stats (with passing Star 1 & Star 2 production/cash) into M1, M2, and M4 -> Star 3 MUST FAIL!
    st_m1 = dict(st, gold_recovered_oz=300.0, cash_balance_usd=8_000_000.0, capex_usd=9_000_000.0, sim_time_s=5 * 86400.0)
    ev_unsafe = evaluate_mission("m1_first_gold", st_m1, persist=False)
    assert ev_unsafe["completed"] is True
    assert ev_unsafe["criteria"][2]["passed"] is False, "Unsafe pit wall (FoS < 1.30) must NOT pass M1 Star 3!"
    assert ev_unsafe["stars"] == 2

    st_m2 = dict(st, sim_time_s=12 * 86400.0, river_discharge_m3=0.0, pit_water_depth_m=0.2, gold_recovered_oz=200.0)
    assert evaluate_mission("m2_zero_discharge_monsoon", st_m2, persist=False)["criteria"][2]["passed"] is False

    st_m4 = dict(st, npv_usd=2_000_000.0, waste_rehab_pct=95.0, river_discharge_m3=0.0)
    assert evaluate_mission("m4_positive_npv_closure", st_m4, persist=False)["criteria"][2]["passed"] is False

    # Now enable dewatering & flatten slope so live wall_fos >= 1.30 -> Star 3 PASSES!
    assert tools.set_dewatering(w, on=True)["ok"]
    w.layout.pits[1].batter_angle_deg = 58.0
    w.layout.pits[1].berm_width_m = 6.0
    st_safe = w.sim.stats()
    assert float(st_safe["wall_fos"]) >= 1.30
    st_m1_safe = dict(st_safe, gold_recovered_oz=300.0, cash_balance_usd=8_000_000.0, capex_usd=9_000_000.0, sim_time_s=5 * 86400.0)
    ev_safe = evaluate_mission("m1_first_gold", st_m1_safe, persist=False)
    assert ev_safe["stars"] == 3 and ev_safe["criteria"][2]["passed"] is True


def test_v17_all_4_missions_star_rubrics_and_sequential_unlock_chain(tmp_path):
    """Verify 0/1/2/3 star thresholds, M1->M2->M3->M4 unlock chain, and high-water best_stars."""
    prog_file = tmp_path / "campaign_progress.json"

    # Initially only M1 is unlocked
    initial = list_missions_status(path=prog_file)
    assert [m["unlocked"] for m in initial] == [True, False, False, False]

    # Star 1 failed -> 0 stars even when Star 2 & 3 pass; M2 stays locked
    r_fail = evaluate_mission(
        "m1_first_gold",
        {
            "gold_recovered_oz": 100.0,  # < 250 oz
            "cash_balance_usd": 12_000_000.0,
            "capex_usd": 8_000_000.0,
            "sim_time_s": 5 * 86400.0,
            "wall_fos": 1.80,
            "river_discharge_m3": 0.0,
            "mass_balance_error_t": 0.0,
        },
        persist=True,
        path=prog_file,
    )
    assert r_fail["completed"] is False and r_fail["stars"] == 0 and r_fail["unlocked_next"] is None
    assert load_campaign_progress(path=prog_file)["unlocked"] == ["m1_first_gold"]

    # Complete M1 (3★) -> unlocks M2; then re-score M1 with 1★ -> best_stars stays 3!
    r_m1 = evaluate_mission(
        "m1_first_gold",
        {
            "gold_recovered_oz": 280.0,
            "cash_balance_usd": 7_000_000.0,
            "capex_usd": 11_500_000.0,
            "sim_time_s": 14 * 86400.0,
            "wall_fos": 1.55,
            "river_discharge_m3": 0.0,
            "mass_balance_error_t": 0.0,
        },
        persist=True,
        path=prog_file,
    )
    assert r_m1["completed"] is True and r_m1["stars"] == 3 and r_m1["unlocked_next"] == "m2_zero_discharge_monsoon"

    r_m1_lower = evaluate_mission(
        "m1_first_gold",
        {
            "gold_recovered_oz": 260.0,
            "cash_balance_usd": 5_500_000.0,
            "capex_usd": 15_000_000.0,  # fails Star 2
            "sim_time_s": 30 * 86400.0,
            "wall_fos": 1.15,           # fails Star 3
            "river_discharge_m3": 0.0,
            "mass_balance_error_t": 0.0,
        },
        persist=True,
        path=prog_file,
    )
    assert r_m1_lower["completed"] is True and r_m1_lower["stars"] == 1
    assert load_campaign_progress(path=prog_file)["best_stars"]["m1_first_gold"] == 3

    # Complete M2 (2★: passes Star 1 & 2, misses Star 3 gold) -> unlocks M3
    r_m2 = evaluate_mission(
        "m2_zero_discharge_monsoon",
        {
            "sim_time_s": 11 * 86400.0,
            "river_discharge_m3": 0.0,
            "pit_water_depth_m": 0.4,
            "water_balance_error_m3": 0.0,
            "gold_recovered_oz": 80.0,  # < 150 oz
            "wall_fos": 1.60,
        },
        persist=True,
        path=prog_file,
    )
    assert r_m2["completed"] is True and r_m2["stars"] == 2 and r_m2["unlocked_next"] == "m3_fleet_throughput"

    # Complete M3 (3★) -> unlocks M4
    r_m3 = evaluate_mission(
        "m3_fleet_throughput",
        {
            "productivity_tph": 540.0,
            "trucks": 6,
            "avg_queue_min_per_load": 2.1,
            "max_route_grade_pct": 8.5,
            "mass_balance_error_t": 0.0,
        },
        persist=True,
        path=prog_file,
    )
    assert r_m3["completed"] is True and r_m3["stars"] == 3 and r_m3["unlocked_next"] == "m4_positive_npv_closure"

    # Complete M4 (3★) -> terminal mission (unlocked_next is None)
    r_m4 = evaluate_mission(
        "m4_positive_npv_closure",
        {
            "npv_usd": 3_500_000.0,
            "waste_rehab_pct": 95.0,
            "river_discharge_m3": 0.0,
            "wall_fos": 1.65,
        },
        persist=True,
        path=prog_file,
    )
    assert r_m4["completed"] is True and r_m4["stars"] == 3 and r_m4["unlocked_next"] is None
    final_status = list_missions_status(active_mission_id="m4_positive_npv_closure", path=prog_file)
    assert [m["unlocked"] for m in final_status] == [True, True, True, True]
    assert [m["best_stars"] for m in final_status] == [3, 2, 3, 3]


@pytest.mark.parametrize(
    ("scenario_id", "exp_deposit", "exp_route"),
    [
        ("gold_heap_leach", "gold", "heap_leach"),
        ("copper_flotation", "copper", "flotation"),
        ("iron_beneficiation", "iron", "beneficiation"),
    ],
)
def test_v17_all_3_starter_scenarios_launch_and_48h_conservation(scenario_id: str, exp_deposit: str, exp_route: str):
    """All 3 starter scenarios must launch cleanly, process ore, earn revenue, and close balances."""
    w = World(load_config())
    r = tools.load_scenario(w, scenario_id=scenario_id)
    assert r["ok"], r
    assert w.sim.block_model.deposit == exp_deposit
    assert w.layout.plants[1].route == exp_route
    assert w.sim.active_scenario == scenario_id
    assert w.sim.economics()["capex_usd"] > 0.0

    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    for _ in range(4):
        w.advance(12 * 3600.0)

    mb = w.sim.mass_balance()
    wb = w.sim.water_balance()
    ec = w.sim.economics()
    assert abs(mb["error_t"]) < 1e-4
    assert abs(wb["water_balance_error_m3"]) < 1e-3
    assert w.sim.dug_t > 0.0
    assert w.sim.ore_processed_t > 0.0
    assert ec["revenue_usd"] > 0.0


@pytest.mark.parametrize("mission", CAMPAIGN_MISSIONS, ids=[m.id for m in CAMPAIGN_MISSIONS])
def test_v17_all_4_campaign_missions_launch_cleanly_with_blueprint_and_seed(mission):
    """Each campaign mission must configure exact seed_code, climate, budget, zero_discharge & Blueprint Mode."""
    w = World(load_config())
    r = tools.start_campaign_mission(w, mission_id=mission.id, force_unlock=True)
    assert r["ok"], r
    assert w.sim.block_model.seed_code == mission.seed_code
    assert w.sim.climate_profile == mission.climate_profile
    assert w.sim.economics()["investor_budget_usd"] == pytest.approx(mission.budget_usd, abs=1.0)
    assert w.sim.zero_discharge is True
    assert w.sim.blueprint.mode is True
    assert w.sim.active_mission_id == mission.id
    assert w.sim.economics()["capex_usd"] == pytest.approx(0.0, abs=1e-6)
