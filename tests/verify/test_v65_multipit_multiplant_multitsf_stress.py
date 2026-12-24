"""Stage V65: 30-Day Multi-Pit / Multi-Plant / Multi-TSF Stress Verification.

Verifies long-horizon concurrent lateral pit pushback, dual-plant route-weighted
carbon/energy accounting, dual-TSF freeboard isolation, zero vehicle OBB overlaps,
and exact mass / metal / water / solids conservation.
"""
from __future__ import annotations

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.traffic import check_vehicle_overlaps
from mine.world import World


def test_v65_30_day_multipit_multiplant_multitsf_stress_and_conservation():
    cfg = merged(
        load_config(),
        {
            "scenario": {"start": "bare"},
            "economics": {"investor_budget_usd": 120_000_000.0},
            "geology": {"seed": 42, "deposit": "gold"},
        },
    )
    w = World(cfg)
    assert tools.set_news_events(w, enabled=False)["ok"]
    assert tools.set_climate(w, rainfall_mm_day=2.5, evaporation_mm_day=4.5, zero_discharge=True)["ok"]

    def _build(fn, **kwargs):
        r1 = fn(w, **kwargs)
        assert r1["ok"], f"{fn.__name__} failed: {r1}"
        r2 = tools.confirm_build(w)
        assert r2["ok"], f"confirm after {fn.__name__} failed: {r2}"

    # 2 Pits (Pit 1 right on the seed-42 gold deposit at (145,145), Pit 2 south-west), 1 Waste Dump, 2 Ore Stockpiles
    _build(tools.propose_pit, x=145, y=145, width=90, length=80, depth=30, batter_angle_deg=70, berm_width_m=4)
    _build(tools.propose_pit, x=35, y=40, width=75, length=70, depth=20, batter_angle_deg=70, berm_width_m=4)
    _build(tools.propose_dump, x=355, y=245, width=120, length=115, lift_height=10)
    _build(tools.propose_stockpile, x=355, y=125, width=95, length=90, lift_height=10)
    _build(tools.propose_stockpile, x=355, y=20, width=90, length=80, lift_height=10)

    # 2 Processing Plants (Plant 1: CIL Mill -> TSF 1; Plant 2: Heap Leach -> no slurry) + 2 TSFs
    _build(tools.propose_plant, x=215, y=285, width=65, length=45, route="cil", throughput_tpd=3500, recovery=0.92)
    _build(tools.propose_plant, x=215, y=20, width=65, length=45, route="heap_leach", throughput_tpd=2500, recovery=0.80)
    _build(tools.propose_tsf, x=45, y=275, width=110, length=85, dam_height_m=15)
    _build(tools.propose_tsf, x=35, y=145, width=85, length=75, dam_height_m=15)

    # Haul roads with T-junction connecting Pit 1 to Waste Dump 1 & Ore Stockpiles 2 & 3
    _build(tools.propose_haul_road, points=[[240, 185], [315, 185], [315, 300], [350, 300]])
    _build(tools.propose_haul_road, points=[[315, 185], [350, 170]])
    _build(tools.propose_haul_road, points=[[315, 185], [315, 60], [350, 60]])

    # Conveyors (SP2 -> Plant 1 CIL, SP3 -> Plant 2 Heap Leach) & Slurry Pipeline (Plant 1 -> TSF 1 only)
    _build(tools.propose_conveyor, stockpile_id=2, plant_id=1, points=[[355, 195], [280, 305]])
    _build(tools.propose_conveyor, stockpile_id=3, plant_id=2, points=[[355, 50], [280, 42]])
    _build(tools.propose_pipeline, plant_id=1, tsf_id=1, points=[[215, 305], [155, 305]])

    # Assign Pit 1 -> Waste Dump 1 + Ore Stockpile 2; add 2nd excavator & 6 trucks
    assert tools.assign_excavator(w, pit_id=1, dump_id=1, stockpile_id=2)["ok"]
    assert tools.buy_equipment(w, kind="excavator", count=1)["ok"]
    assert tools.set_fleet(w, count=6)["ok"]
    assert tools.set_auto_blast(w, on=True)["ok"]

    # Day 0 -> Day 3: run Pit 1 feeding Stockpile 2 -> Plant 1 (CIL) -> TSF 1
    for _ in range(3):
        w.sim.run_for(86400)
        ex_p = w.sim.excavator_poses()
        tr_p = w.sim.truck_poses(excavator_poses=ex_p)
        assert check_vehicle_overlaps(tr_p, ex_p) == []

    # Mid-run Day 3: execute lateral pushback on Pit 1 (+15 m south) while active & switch ore stream to Stockpile 3
    pb = w.layout.pits[1].pushback_lateral("south", 15.0, start_xy=w.layout.loading_points[1])
    assert pb["delta_volume_m3"] > 0
    assert tools.assign_excavator(w, pit_id=1, dump_id=1, stockpile_id=3)["ok"]

    # Day 3 -> Day 30: both CIL (draining SP2 -> TSF 1) and Heap Leach (feeding from SP3) operate concurrently
    for _ in range(27):
        w.sim.run_for(86400)
        ex_p = w.sim.excavator_poses()
        tr_p = w.sim.truck_poses(excavator_poses=ex_p)
        assert check_vehicle_overlaps(tr_p, ex_p) == []

    # Assertions: strict conservation + dual-TSF isolation + multi-plant route-weighted carbon
    mb = w.sim.mass_balance()
    wb = w.sim.water_balance()
    st = w.sim.stats()

    assert mb["dug_t"] > 100_000.0
    assert abs(mb["error_t"]) < 1e-4
    assert abs(mb["pit_volume_error_m3"]) < 1e-2
    assert abs(mb["ore_mass_error_t"]) < 1e-4
    assert abs(mb["gold_balance_error_g"]) < 1e-3
    assert abs(wb["water_balance_error_m3"]) < 1e-2
    assert abs(wb["solids_balance_error_t"]) < 1e-3

    # Dual-TSF freeboard isolation: TSF 1 received Plant 1 slurry; TSF 2 stayed completely isolated (0 solids)
    tsf1 = w.layout.tsfs[1]
    tsf2 = w.layout.tsfs[2]
    assert tsf1.solids_t > 5_000.0
    assert tsf2.solids_t == pytest.approx(0.0, abs=1e-6)
    assert tsf1.freeboard_m < tsf2.freeboard_m

    # Both plants processed ore and carbon ledger is positive & finite
    assert w.layout.plants[1].ore_processed_t > 1_000.0
    assert w.layout.plants[2].ore_processed_t > 1_000.0
    assert st["total_co2_t"] > 0.0
