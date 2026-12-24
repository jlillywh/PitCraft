"""Real-world commodity starter scenarios for educational mining engineering (Phase 11).

Provides three authentic, balanced, one-click starter mines built through the exact
same proposal/confirmation tools as user builds so CAPEX, mass, metal, and water
ledgers remain 100% exact:
  - ``gold_heap_leach``: Arid Gold Oxide Heap Leach (zero slurry, sulfide refractory lesson)
  - ``copper_flotation``: Copper Porphyry Sulfide Flotation + PAF encapsulation & TSF reclaim
  - ``iron_beneficiation``: High-Tonnage Banded Iron Ore Beneficiation (Fe spec & bay logistics)
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .world import World

STARTER_SCENARIOS: dict[str, dict] = {
    "gold_heap_leach": {
        "id": "gold_heap_leach",
        "title": "Gold Oxide Heap Leach (Arid Nevada)",
        "deposit": "gold",
        "route": "heap_leach",
        "lesson": "Shallow oxide gold leaches at low CAPEX with zero slurry tailings — watch recovery drop if deep sulfide benches hit the pad!",
    },
    "copper_flotation": {
        "id": "copper_flotation",
        "title": "Copper Porphyry Flotation (Andean Sulfide + PAF)",
        "deposit": "copper",
        "route": "flotation",
        "lesson": "Sulfide copper thrives in Flotation (~88% Cu rec), requires engineered PAF waste encapsulation to curb ARD lime costs, and recycles TSF reclaim water.",
    },
    "iron_beneficiation": {
        "id": "iron_beneficiation",
        "title": "Iron Ore Beneficiation (Pilbara High-Tonnage)",
        "deposit": "iron",
        "route": "beneficiation",
        "lesson": "High-tonnage crush-screen iron logistics: maintain head grade >= 52% Fe to avoid dilution tailings & price penalties, and balance dump-crest tipping bays.",
    },
}


def load_starter_scenario(world: "World", scenario_id: str) -> dict:
    """Reset the world and build one of the 3 real-world commodity starter scenarios."""
    from . import tools

    sid = str(scenario_id or "").strip().lower()
    if sid not in STARTER_SCENARIOS:
        return {
            "ok": False,
            "message": f"Unknown scenario {scenario_id!r}. Choose: {', '.join(STARTER_SCENARIOS)}.",
        }
    meta = STARTER_SCENARIOS[sid]

    def _must_build(fn, **kwargs) -> None:
        r1 = fn(world, **kwargs)
        if not r1.get("ok"):
            raise RuntimeError(f"{fn.__name__} failed: {r1.get('message')}")
        r2 = tools.confirm_build(world)
        if not r2.get("ok"):
            raise RuntimeError(f"confirm_build after {fn.__name__} failed: {r2.get('message')}")

    # Reset cleanly to bare ground, then switch deposit preset
    world.reset()
    r_dep = tools.set_deposit(world, meta["deposit"])
    if not r_dep.get("ok"):
        return r_dep

    if sid == "gold_heap_leach":
        tools.set_climate(world, rainfall_mm_day=0.8, evaporation_mm_day=6.5, zero_discharge=True)
        tools.drill_grid(world, x=155.0, y=150.0, width=80.0, length=80.0, spacing_m=40.0, depth_m=50.0)
        _must_build(tools.propose_pit, x=155.0, y=150.0, width=90.0, length=80.0, depth=25.0, batter_angle_deg=70.0, berm_width_m=4.0)
        _must_build(tools.propose_topsoil_stockpile, x=50.0, y=155.0, width=70.0, length=60.0, lift_height=5.0)
        _must_build(tools.propose_dump, x=330.0, y=260.0, width=100.0, length=90.0, lift_height=10.0)
        _must_build(tools.propose_stockpile, x=330.0, y=140.0, width=85.0, length=85.0, lift_height=10.0)
        _must_build(tools.propose_plant, x=200.0, y=290.0, width=70.0, length=45.0, route="heap_leach", throughput_tpd=8000.0, recovery=0.82)
        _must_build(tools.propose_haul_road, points=[[150.0, 185.0], [125.0, 185.0]])
        _must_build(tools.propose_haul_road, points=[[250.0, 190.0], [295.0, 190.0], [295.0, 305.0], [325.0, 305.0]])
        _must_build(tools.propose_haul_road, points=[[295.0, 190.0], [325.0, 180.0]])
        _must_build(tools.propose_conveyor, stockpile_id=3, plant_id=1, points=[[330.0, 210.0], [270.0, 305.0]])
        _must_build(tools.propose_water_pond, x=215.0, y=40.0, width=55.0, length=48.0, kind="contact_pond", depth_m=4.0)
        _must_build(tools.propose_water_pipe, points=[[200.0, 150.0], [200.0, 118.0], [238.0, 88.0]])
        _must_build(tools.propose_pump, x=200.0, y=146.0, capacity_m3_day=3000.0)
        tools.assign_excavator(world, pit_id=1, dump_id=2, stockpile_id=3)
        tools.buy_equipment(world, kind="truck", count=1)

    elif sid == "copper_flotation":
        tools.set_climate(world, rainfall_mm_day=2.5, evaporation_mm_day=4.5, zero_discharge=True)
        tools.drill_grid(world, x=155.0, y=150.0, width=80.0, length=80.0, spacing_m=40.0, depth_m=60.0)
        _must_build(tools.propose_pit, x=155.0, y=150.0, width=90.0, length=80.0, depth=30.0, batter_angle_deg=68.0, berm_width_m=4.0)
        _must_build(tools.propose_topsoil_stockpile, x=50.0, y=155.0, width=70.0, length=60.0, lift_height=5.0)
        _must_build(tools.propose_dump, x=330.0, y=260.0, width=100.0, length=90.0, lift_height=10.0)
        _must_build(tools.propose_stockpile, x=330.0, y=140.0, width=85.0, length=85.0, lift_height=10.0)
        _must_build(tools.propose_paf_dump, x=330.0, y=30.0, width=80.0, length=75.0, lift_height=10.0)
        _must_build(tools.propose_plant, x=200.0, y=290.0, width=70.0, length=45.0, route="flotation", throughput_tpd=6000.0, recovery=0.88)
        _must_build(tools.propose_tsf, x=45.0, y=265.0, width=115.0, length=95.0, dam_height_m=15.0)
        _must_build(tools.propose_haul_road, points=[[150.0, 185.0], [125.0, 185.0]])
        _must_build(tools.propose_haul_road, points=[[250.0, 190.0], [295.0, 190.0], [295.0, 305.0], [325.0, 305.0]])
        _must_build(tools.propose_haul_road, points=[[295.0, 190.0], [325.0, 180.0]])
        _must_build(tools.propose_haul_road, points=[[295.0, 190.0], [295.0, 70.0], [325.0, 70.0]])
        _must_build(tools.propose_conveyor, stockpile_id=3, plant_id=1, points=[[330.0, 210.0], [270.0, 305.0]])
        _must_build(tools.propose_pipeline, plant_id=1, tsf_id=1, points=[[200.0, 312.0], [160.0, 312.0]])
        _must_build(tools.propose_water_pond, x=215.0, y=40.0, width=55.0, length=48.0, kind="contact_pond", depth_m=4.5)
        _must_build(tools.propose_water_pond, x=125.0, y=40.0, width=55.0, length=48.0, kind="evap_pond", depth_m=4.0)
        _must_build(tools.propose_water_pipe, points=[[200.0, 150.0], [200.0, 118.0], [238.0, 88.0]])
        _must_build(tools.propose_water_pipe, points=[[215.0, 64.0], [180.0, 64.0]])
        _must_build(tools.propose_pump, x=200.0, y=146.0, capacity_m3_day=3500.0)
        _must_build(tools.propose_pump, x=212.0, y=66.0, capacity_m3_day=3000.0)
        tools.assign_excavator(world, pit_id=1, dump_id=2, stockpile_id=3, paf_dump_id=4)
        tools.buy_equipment(world, kind="excavator", count=1)
        tools.buy_equipment(world, kind="truck", count=2)

    elif sid == "iron_beneficiation":
        tools.set_climate(world, rainfall_mm_day=1.2, evaporation_mm_day=5.8, zero_discharge=True)
        tools.drill_grid(world, x=150.0, y=148.0, width=85.0, length=80.0, spacing_m=40.0, depth_m=50.0)
        _must_build(tools.propose_pit, x=150.0, y=148.0, width=95.0, length=82.0, depth=25.0, batter_angle_deg=70.0, berm_width_m=4.0)
        _must_build(tools.propose_topsoil_stockpile, x=45.0, y=155.0, width=70.0, length=60.0, lift_height=5.0)
        _must_build(tools.propose_dump, x=330.0, y=260.0, width=110.0, length=95.0, lift_height=10.0)
        _must_build(tools.propose_stockpile, x=330.0, y=140.0, width=90.0, length=85.0, lift_height=10.0)
        _must_build(tools.propose_plant, x=200.0, y=290.0, width=70.0, length=45.0, route="beneficiation", throughput_tpd=12000.0, recovery=0.90)
        _must_build(tools.propose_tsf, x=45.0, y=265.0, width=115.0, length=95.0, dam_height_m=15.0)
        _must_build(tools.propose_haul_road, points=[[145.0, 185.0], [120.0, 185.0]])
        _must_build(tools.propose_haul_road, points=[[250.0, 190.0], [295.0, 190.0], [295.0, 305.0], [325.0, 305.0]])
        _must_build(tools.propose_haul_road, points=[[295.0, 190.0], [325.0, 180.0]])
        _must_build(tools.propose_conveyor, stockpile_id=3, plant_id=1, points=[[330.0, 210.0], [270.0, 305.0]])
        _must_build(tools.propose_pipeline, plant_id=1, tsf_id=1, points=[[200.0, 312.0], [160.0, 312.0]])
        _must_build(tools.propose_water_pond, x=215.0, y=40.0, width=55.0, length=48.0, kind="sediment_pond", depth_m=4.0)
        _must_build(tools.propose_water_pipe, points=[[200.0, 148.0], [200.0, 118.0], [238.0, 88.0]])
        _must_build(tools.propose_pump, x=200.0, y=144.0, capacity_m3_day=3500.0)
        tools.assign_excavator(world, pit_id=1, dump_id=2, stockpile_id=3)
        tools.buy_equipment(world, kind="excavator", count=1)
        tools.buy_equipment(world, kind="truck", count=3)

    with world.lock:
        world.sim.auto_blast = True
        world.sim.active_scenario = sid
        world.speed = 1.0
        world.running = False
        world.sim.record_cashflow_point(force=True)
        world.queue_ui_action({"type": "camera", "preset": "overview", "x": 240.0, "y": 195.0, "dist": 250.0})

    return {
        "ok": True,
        "reset": True,
        "scenario_id": sid,
        "title": meta["title"],
        "message": (
            f"Loaded starter scenario: {meta['title']}. {meta['lesson']} "
            "Start Day 1 safely: click 'Strip Topsoil' -> 'Free-Dig OB' -> 'Start', or ask the AI Tutor!"
        ),
    }


def compare_starter_scenarios(cfg: dict, sim_hours: float = 24.0) -> dict:
    """V77: Run all 3 commodity starter scenarios identically for `sim_hours` and return a KPI scorecard."""
    from .world import World

    hrs = max(1.0, min(168.0, float(sim_hours)))
    rows: list[dict] = []
    for sid, meta in STARTER_SCENARIOS.items():
        w = World(cfg)
        load_starter_scenario(w, sid)
        w.sim.events.enabled = False
        w.sim.run_for(hrs * 3600.0)
        st = w.sim.stats()
        rows.append({
            "id": sid,
            "title": meta["title"],
            "deposit": meta["deposit"],
            "route": meta["route"],
            "sim_hours": round(hrs, 1),
            "dug_t": round(float(st["tonnes_dug"]), 1),
            "ore_processed_t": round(float(st["ore_processed_t"]), 1),
            "capex_usd": round(float(st.get("capex_usd", 0.0)), 0),
            "revenue_usd": round(float(st.get("revenue_usd", 0.0)), 0),
            "opex_usd": round(float(st.get("total_cost_usd", st.get("operating_cost_usd", 0.0))), 0),
            "net_cashflow_usd": round(float(st.get("net_cashflow_usd", st.get("project_cashflow_usd", 0.0))), 0),
            "co2_kg_per_t": round(float(st.get("co2_kg_per_t", 0.0)), 2),
            "water_balance_error_m3": float(st["water_balance_error_m3"]),
            "mass_balance_error_t": float(st["mass_balance_error_t"]),
        })
    return {
        "ok": True,
        "sim_hours": round(hrs, 1),
        "scenarios": rows,
        "message": f"Benchmarked {len(rows)} starter scenarios over {hrs:.0f} h.",
    }
