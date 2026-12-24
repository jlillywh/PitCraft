"""SimPy discrete-event model of the load-haul-dump-return cycle.

One excavator (a SimPy Resource with capacity 1) loads a fleet of trucks.
Each truck loops: queue -> spot -> load (pass by pass) -> haul -> dump ->
return. Material leaves the pit the moment a bucket is dug and enters the
truck at once, so at every instant:

    tonnes dug from pit == tonnes on trucks + tonnes placed on the dump
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import simpy

from .config import bucket_payload_t, kmh_to_ms
from .construction import BlueprintPlan, STAGE_EARLY_WORKS, STAGE_EXPANSION
from .energy_blast import compute_energy_carbon_ledger, compute_kuz_ram
from .events import EventEngine
from .geology import TROY_OZ_G, BlockModel, Drillhole, grams_to_oz
from .geotech import evaluate_pit_stability
from .layout import MineLayout
from .plant import (
    compute_economics,
    compute_layout_capex,
    compute_lifecycle_economics,
)
from .route import Route
from .terrain import EPS, Dump, Pit, Terrain
from .traffic import resolve_fleet_poses
from .water import (
    CLIMATE_PROFILES,
    TailingsFacility,
    WaterBalance,
    seasonal_rates_at_day,
    storm_depth_mm_in_interval,
    storm_intensity_mm_day,
)


@dataclass
class Truck:
    id: int
    state: str = "queue"
    payload_t: float = 0.0
    gold_g: float = 0.0
    cu_t: float = 0.0
    fe_t: float = 0.0
    paf_t: float = 0.0
    domains: dict[str, float] = field(
        default_factory=lambda: {"overburden": 0.0, "oxide": 0.0, "transition": 0.0, "sulfide": 0.0}
    )
    material: str = "waste"
    t0: float = 0.0          # start of current activity (s)
    t1: float = 0.0          # planned end of current activity (s)
    loads: int = 0
    queue_time_s: float = 0.0
    dump_queue_time_s: float = 0.0
    retire: bool = False
    park_slot: int = 0
    history: list = field(default_factory=list)  # (state, t0, t1) for tests and stats
    route: Route | None = field(default=None, repr=False)
    dest_dump: Dump | None = field(default=None, repr=False)
    in_pit: bool = False
    excavator_slot: int = 0
    ramp_rim: tuple[float, float, float] | None = field(default=None, repr=False)
    ramp_ex: tuple[float, float, float] | None = field(default=None, repr=False)

    def set(self, state: str, now: float, duration: float = 0.0) -> None:
        self.state, self.t0, self.t1 = state, now, now + duration
        self.history.append((state, now, now + duration))
        if len(self.history) > 200:
            del self.history[:100]


@dataclass
class TopsoilDozer:
    """Crawler bulldozer sweeping systematic parallel lanes across a pit to push topsoil into a windrow."""
    id: int
    state: str = "travel"  # travel | push | deposit | done
    p0: tuple[float, float] = (0.0, 0.0)
    p1: tuple[float, float] = (0.0, 0.0)
    t0: float = 0.0
    t1: float = 0.0
    heading: float = 0.0
    blade_m3: float = 0.0
    blade_t: float = 0.0
    lane_id: int | None = None

    def move(self, state: str, p0: tuple[float, float], p1: tuple[float, float], now: float, duration: float, heading: float | None = None) -> None:
        self.state = state
        self.p0 = (float(p0[0]), float(p0[1]))
        self.p1 = (float(p1[0]), float(p1[1]))
        self.t0 = float(now)
        self.t1 = float(now + duration)
        if heading is not None:
            self.heading = float(heading)
        elif math.hypot(p1[0] - p0[0], p1[1] - p0[1]) > EPS:
            self.heading = math.atan2(p1[1] - p0[1], p1[0] - p0[0])

    def xy_at(self, now: float) -> tuple[float, float]:
        if self.t1 <= self.t0:
            return self.p1
        f = min(max((now - self.t0) / (self.t1 - self.t0), 0.0), 1.0)
        return (
            self.p0[0] + f * (self.p1[0] - self.p0[0]),
            self.p0[1] + f * (self.p1[1] - self.p0[1]),
        )


@dataclass
class TopsoilTruck:
    """Articulated haul truck cycling organic topsoil from the pit loading bay to strategic rows on Topsoil Pile."""
    id: int
    state: str = "queue"  # queue | load | haul | dump | return | done
    payload_t: float = 0.0
    bank_m3: float = 0.0
    t0: float = 0.0
    t1: float = 0.0
    loads: int = 0
    dump_xy: tuple[float, float] | None = None

    def set(self, state: str, now: float, duration: float = 0.0) -> None:
        self.state, self.t0, self.t1 = state, now, now + duration


class MineSim:
    """Mine simulation: terrain, layout (pits, dumps, road network), excavator and trucks."""

    def __init__(self, cfg: dict):
        """Build the Phase 1 demo mine from pitcraft.toml."""
        terrain = Terrain.from_config(cfg)
        layout = MineLayout.demo(cfg, terrain)
        self._init_from_layout(cfg, terrain, layout, is_demo=True)
        self.assign_excavator(1, 1, spawn_trucks=True)

    @classmethod
    def from_layout(cls, cfg: dict, terrain: Terrain, layout: MineLayout) -> "MineSim":
        """Build a simulation from an existing terrain and layout, with no trucks running yet."""
        sim = cls.__new__(cls)
        sim._init_from_layout(cfg, terrain, layout, is_demo=False)
        return sim

    def _init_from_layout(
        self,
        cfg: dict,
        terrain: Terrain,
        layout: MineLayout,
        is_demo: bool = False,
    ) -> None:
        self.cfg = cfg
        self.env = simpy.Environment()
        self.terrain = terrain
        self.mine_layout = layout
        self.active_pit_id: int | None = None
        self.active_dump_id: int | None = None
        self.active_stockpile_id: int | None = None
        self.active_paf_dump_id: int | None = None
        self.pit: Pit | None = None
        self.dump: Dump | None = None
        self.stockpile: Dump | None = None
        self.paf_dump: Dump | None = None
        self.route: Route | None = None
        self.route_ore: Route | None = None
        self.route_paf: Route | None = None

        self.density = cfg["material"]["bank_density_t_m3"]
        self.swell = cfg["material"]["swell_factor"]
        self.topsoil_depth_m = float(cfg["material"].get("topsoil_depth_m", 0.5))
        self.topsoil_density = float(cfg["material"].get("topsoil_density_t_m3", 1.6))
        self.topsoil_swell = float(cfg["material"].get("topsoil_swell_factor", 1.25))
        self.topsoil_crew_cfg = dict(cfg.get("topsoil_crew", {}))
        self.topsoil_ops: dict | None = None
        self.base_bucket_t = bucket_payload_t(cfg)
        self.bucket_t = self.base_bucket_t
        self.base_pass_time_s = float(cfg["excavator"]["pass_time_s"])
        self.pass_time_s = self.base_pass_time_s
        self.bucket_upgrade_level = 0
        self.equipment_capex_usd = 0.0
        self.earthworks_cut_m3 = 0.0
        self.earthworks_fill_m3 = 0.0
        self.earthworks_capex_usd = 0.0
        tk = cfg["trucks"]
        self.payload_t = tk["payload_t"]
        self.v_loaded = kmh_to_ms(tk["speed_loaded_kmh"])
        self.v_empty = kmh_to_ms(tk["speed_empty_kmh"])
        self.grade_up_loaded_k = float(tk.get("grade_uphill_loaded_k", 10.0))
        self.grade_dn_loaded_k = float(tk.get("grade_downhill_loaded_k", 4.0))
        self.grade_up_empty_k = float(tk.get("grade_uphill_empty_k", 5.0))
        self.grade_dn_empty_k = float(tk.get("grade_downhill_empty_k", 2.0))
        self.max_recommended_grade_pct = float(tk.get("max_recommended_grade_pct", 10.0))

        rmp = cfg.get("ramp", {})
        self.ramp_grade = float(rmp.get("grade", 0.10))
        if self.ramp_grade <= 0.0:
            raise ValueError("ramp.grade must be positive")
        self.v_ramp_loaded = kmh_to_ms(float(rmp.get("speed_loaded_kmh", 10.0)))
        self.v_ramp_empty = kmh_to_ms(float(rmp.get("speed_empty_kmh", 20.0)))

        bl = cfg.get("blasting", {})
        self.powder_factor = float(bl.get("powder_factor_kg_t", 0.25))
        self.default_blast_bank_m3 = float(bl.get("default_blast_bank_m3", 20000.0))
        self.auto_blast = True if is_demo else bool(bl.get("auto_blast", True))
        self._blast_event: simpy.Event = self.env.event()

        geo = cfg.get("geology", {})
        top_z = float(terrain.original.max())
        base_z = float(cfg["terrain"]["ground_elevation_m"])
        if top_z > base_z + EPS:
            extra_d = top_z - float(terrain.original.min())
            bm_cfg = {
                **cfg,
                "terrain": {**cfg["terrain"], "ground_elevation_m": top_z},
                "geology": {**geo, "max_depth_m": float(geo.get("max_depth_m", 100.0)) + extra_d},
            }
            self.block_model = BlockModel.from_config(bm_cfg)
        else:
            self.block_model = BlockModel.from_config(cfg)
        self.cutoff_grade_gt = float(geo.get("cutoff_grade_gt", 0.8))
        dr = cfg.get("drilling", {})
        self.default_drill_depth_m = float(dr.get("default_depth_m", 50.0))
        self.drill_interval_m = float(dr.get("interval_m", 5.0))
        self.max_drill_depth_m = float(dr.get("max_depth_m", self.block_model.max_depth_m))

        self.excavator_count = 1
        self._excavator_pool: simpy.Store = simpy.Store(self.env)
        self._excavator_pool.put(0)
        self._excavator_slots: list[dict] = [
            {"id": 1, "state": "idle", "busy_s": 0.0, "truck_id": None}
        ]
        self.excavator_state = "idle"
        self.excavator_busy_s = 0.0
        self.load_queue: list[Truck] = []
        self.trucks: list[Truck] = []
        self._next_id = 1

        # Mass, gold, processing and blasting ledger
        self.dug_t = 0.0
        self.dumped_t = 0.0
        self.ore_dug_t = 0.0
        self.waste_dug_t = 0.0
        self.ore_dumped_t = 0.0
        self.waste_dumped_t = 0.0
        self.gold_dug_g = 0.0
        self.gold_ore_g = 0.0
        self.gold_waste_g = 0.0
        self.cu_dug_t = 0.0
        self.cu_ore_t = 0.0
        self.cu_waste_t = 0.0
        self.cu_processed_t = 0.0
        self.cu_recovered_t = 0.0
        self.cu_tailings_t = 0.0
        self.fe_dug_t = 0.0
        self.fe_ore_t = 0.0
        self.fe_waste_t = 0.0
        self.fe_processed_t = 0.0
        self.fe_recovered_t = 0.0
        self.fe_tailings_t = 0.0
        self.ore_processed_t = 0.0
        self.gold_processed_g = 0.0
        self.gold_recovered_g = 0.0
        self.gold_tailings_g = 0.0
        self.tailings_solids_t = 0.0
        self.haul_tkm = 0.0
        self.loads_dumped = 0
        self.blasted_bank_m3 = 0.0
        self.explosives_kg = 0.0
        self.topsoil_stripped_m3 = 0.0
        self.topsoil_stripped_t = 0.0
        self.free_dig_bank_m3 = 0.0
        self._pad_halted: dict[int, bool] = {}
        self._dump_bay_resources: dict[int, simpy.Resource] = {}
        self.dump_queue_s: float = 0.0
        self.active_scenario: str = ""
        self.active_mission_id: str | None = None
        self.expansion_actions_count: int = 0
        # Phase 13C: Progressive rehabilitation, closure bonding & shift availability
        cl_cfg = cfg.get("closure", {})
        self.rehab_cost_usd: float = 0.0
        self.topsoil_rehab_t: float = 0.0
        self.availability_factor: float = max(0.5, min(1.0, float(cl_cfg.get("availability_factor", 1.0))))
        # Phase 14: Blueprint Mode & Staged Construction
        bp_cfg = cfg.get("blueprint", {})
        self.blueprint: BlueprintPlan = BlueprintPlan(cfg=cfg)
        self.construction_step_s: float = float(bp_cfg.get("step_s", 600.0))
        self._last_construction_t: float = 0.0
        # Phase 15: Student Campaign Missions state
        self.active_mission_id: str | None = None
        self.unlocked_missions: list[str] = ["m1_first_gold"]
        self.mission_best_stars: dict[str, int] = {}
        # Phase 16a & 16b: Optimised pit shell overlay & truck dispatch mode
        self.optimal_pit_shell: dict | None = None
        self.dispatch_mode: str = "fixed"  # "fixed" | "queue_aware"
        # Phase 18A: Living Mine News Ticker (deterministic market & weather events)
        self.events: EventEngine = EventEngine(
            seed=int(self.block_model.seed),
            deposit=str(self.block_model.deposit),
            enabled=True,
        )
        self.event_revenue_delta_usd: float = 0.0
        self.event_opex_delta_usd: float = 0.0
        self._last_event_dug_t: float = 0.0
        self._construction_process_started: bool = False

        pl = cfg.get("plant", {})
        self.plant_step_s = float(pl.get("step_s", 300.0))
        self.require_plant_connections = bool(pl.get("require_connections", True))
        self._last_plant_t = 0.0
        self._plant_process_started = False

        tl = cfg.get("tailings", {})
        self.slurry_solids_pct = float(tl.get("slurry_solids_pct", 45.0))
        self.tsf_dry_density = float(tl.get("dry_density_t_m3", 1.40))
        self.reclaim_pump_m3_day = float(tl.get("reclaim_pump_m3_day", 6000.0))
        wt = cfg.get("water", {})
        self.climate_profile: str = str(wt.get("climate_profile", "steady")).strip().lower()
        if self.climate_profile not in CLIMATE_PROFILES:
            self.climate_profile = "steady"
        self.custom_monthly_rain: list[float] | None = None
        self.custom_monthly_evap: list[float] | None = None
        self.active_storm: dict | None = None
        self.storm_events_triggered: int = 0
        self.last_water_rates: dict[str, float] = {}
        self.rainfall_mm_day = float(wt.get("rainfall_mm_day", 2.5))
        self.evaporation_mm_day = float(wt.get("evaporation_mm_day", 4.5))
        self.tsf_beach_evap_factor = max(0.0, min(1.0, float(wt.get("tsf_beach_evap_factor", 0.25))))
        self.tsf_full_pool_depth_m = max(0.2, float(wt.get("tsf_full_pool_depth_m", 1.6)))
        self.tsf_seepage_m3_day = float(wt.get("tsf_seepage_m3_day", 30.0))
        self.pit_inflow_m3_day_per_m = float(wt.get("pit_inflow_m3_day_per_m", 25.0))
        self.dewatering_capacity_m3_day = float(wt.get("dewatering_capacity_m3_day", 2000.0))
        self.dewatering_on = bool(wt.get("dewatering_on", True))
        self._pit_flooded = False
        self.zero_discharge = bool(wt.get("zero_discharge", True))
        self.runoff_coeff_pad = float(wt.get("runoff_coeff_pad", 0.45))
        self.runoff_coeff_topsoil = float(wt.get("runoff_coeff_topsoil", 0.30))
        self.diversion_reduction = float(wt.get("diversion_reduction", 0.50))
        self.default_pump_m3_day = float(wt.get("default_pump_m3_day", 3000.0))
        self.default_channel_m3_day = float(wt.get("default_channel_m3_day", 15000.0))
        self.ard_rate_kg_t_day = float(wt.get("ard_rate_kg_t_day", 0.004))
        self.paf_cover_efficiency = float(wt.get("paf_cover_efficiency", 0.90))
        self.lime_stoich_ratio = float(wt.get("lime_stoich_ratio", 0.74))
        self.ard_treatment_on = bool(wt.get("ard_treatment_on", True))
        self.water_step_s = float(wt.get("step_s", 300.0))
        self.water = WaterBalance()
        self._last_water_t = 0.0
        self._water_process_started = False

        ec = cfg.get("economics", {})
        self.investor_budget_usd = float(ec.get("investor_budget_usd", 25000000.0))
        self.cashflow_history: list[dict] = []
        self.record_cashflow_point(force=True)

        if self.mine_layout.plants:
            self.ensure_plant_process()
        if self.mine_layout.tsfs or self.mine_layout.water_ponds:
            self.ensure_water_process()

        self.terrain.pop_dirty()  # the initial surface is sent whole, not as a diff
        self.terrain.pop_blasted_dirty()

    @property
    def ready(self) -> bool:
        """True when an excavator is assigned to a pit and dump connected by a road."""
        return self.pit is not None and self.dump is not None and self.route is not None

    def _resolve_route(self) -> Route | None:
        if self.active_pit_id is None or self.active_dump_id is None:
            return None
        return self.mine_layout.route_between(self.active_pit_id, self.active_dump_id)

    def _resolve_ore_route(self) -> Route | None:
        if self.active_pit_id is None or self.active_stockpile_id is None:
            return None
        return self.mine_layout.route_between(self.active_pit_id, self.active_stockpile_id)

    def _resolve_paf_route(self) -> Route | None:
        if self.active_pit_id is None or self.active_paf_dump_id is None:
            return None
        return self.mine_layout.route_between(self.active_pit_id, self.active_paf_dump_id)

    def assign_excavator(
        self,
        pit_id: int,
        dump_id: int,
        stockpile_id: int | None = None,
        paf_dump_id: int | None = None,
        spawn_trucks: bool = True,
    ) -> Route:
        """Assign the excavator to dig pit_id and haul waste to dump_id (and ore/PAF if given)."""
        if pit_id not in self.mine_layout.pits:
            raise ValueError(f"Unknown pit id {pit_id}")
        if dump_id not in self.mine_layout.dumps:
            raise ValueError(f"Unknown dump id {dump_id}")
        route = self.mine_layout.route_between(pit_id, dump_id)
        if route is None:
            raise ValueError(f"No road connects pit {pit_id} to dump {dump_id}")

        stockpile: Dump | None = None
        route_ore: Route | None = None
        if stockpile_id is not None:
            if stockpile_id not in self.mine_layout.dumps:
                raise ValueError(f"Unknown stockpile id {stockpile_id}")
            cand = self.mine_layout.dumps[stockpile_id]
            if cand.kind != "ore":
                raise ValueError(f"Dump {stockpile_id} is a waste dump, not an ore stockpile")
            route_ore = self.mine_layout.route_between(pit_id, stockpile_id)
            if route_ore is None:
                raise ValueError(f"No road connects pit {pit_id} to ore stockpile {stockpile_id}")
            stockpile = cand

        paf_dump: Dump | None = None
        route_paf: Route | None = None
        if paf_dump_id is not None:
            if paf_dump_id not in self.mine_layout.dumps:
                raise ValueError(f"Unknown PAF dump id {paf_dump_id}")
            cand_p = self.mine_layout.dumps[paf_dump_id]
            if cand_p.waste_class != "paf":
                raise ValueError(f"Dump {paf_dump_id} is not an engineered PAF dump")
            route_paf = self.mine_layout.route_between(pit_id, paf_dump_id)
            if route_paf is None:
                raise ValueError(f"No road connects pit {pit_id} to PAF dump {paf_dump_id}")
            paf_dump = cand_p

        self.active_pit_id = pit_id
        self.active_dump_id = dump_id
        self.active_stockpile_id = stockpile_id
        self.active_paf_dump_id = paf_dump_id
        self.pit = self.mine_layout.pits[pit_id]
        self.dump = self.mine_layout.dumps[dump_id]
        self.stockpile = stockpile
        self.paf_dump = paf_dump
        self.route = route
        self.route_ore = route_ore
        self.route_paf = route_paf
        # Align pit's active loading portal & dig start order to the assigned haul road entrance
        # (so an earlier topsoil-only road on the opposite side never pulls excavators/trucks across uncut ground)
        if self.pit.removed_bank_m3 <= EPS:
            self.mine_layout.set_loading_point(pit_id, route.start)
        if spawn_trucks and self.active_trucks == 0:
            for _ in range(int(self.cfg["trucks"]["count"])):
                self.add_truck()
        self._notify_blast()
        return route

    def set_cutoff(self, grade_gt: float) -> float:
        """Update the gold cutoff grade (g/t Au) separating ore from waste."""
        g = float(grade_gt)
        if g < 0.0 or not math.isfinite(g):
            raise ValueError("Cutoff grade must be a non-negative finite number")
        self.cutoff_grade_gt = g
        return self.cutoff_grade_gt

    # --- processing plant -------------------------------------------------
    def ensure_plant_process(self) -> None:
        """Start the continuous SimPy plant loop once a processing plant exists."""
        if not self._plant_process_started:
            self._plant_process_started = True
            self._last_plant_t = self.env.now
            self.env.process(self._plant_loop())

    def _reclaim_ore_for_plant(
        self,
        want_t: float,
        allowed_ids: list[int] | None = None,
    ) -> tuple[float, dict[str, float], dict[str, float]]:
        taken_t = 0.0
        metals = {"Au_g": 0.0, "Cu_t": 0.0, "Fe_t": 0.0}
        domains = {"overburden": 0.0, "oxide": 0.0, "transition": 0.0, "sulfide": 0.0}
        allowed_set = set(allowed_ids) if allowed_ids is not None else None
        for did, dump in sorted(self.mine_layout.dumps.items()):
            if allowed_set is not None and did not in allowed_set:
                continue
            if dump.kind != "ore" or dump.placed_tonnes <= EPS:
                continue
            need = want_t - taken_t
            if need <= EPS:
                break
            t_got, m_got, d_got = dump.reclaim_multi(need, self.density, self.swell)
            taken_t += t_got
            for k in metals:
                metals[k] += m_got[k]
            for k in domains:
                domains[k] += d_got[k]
        return taken_t, metals, domains

    def _primary_tsf(self) -> TailingsFacility | None:
        if not self.mine_layout.tsfs:
            return None
        return self.mine_layout.tsfs[min(self.mine_layout.tsfs)]

    def ensure_water_process(self) -> None:
        """Start the continuous SimPy water balance loop once needed."""
        if not self._water_process_started:
            self._water_process_started = True
            self._last_water_t = self.env.now
            self.env.process(self._water_loop())

    def ensure_construction_process(self) -> None:
        """Start the continuous SimPy Phase 14 staged construction loop once needed."""
        if not self._construction_process_started:
            self._construction_process_started = True
            self._last_construction_t = self.env.now
            self.env.process(self._construction_loop())

    def _apply_completed_blueprint_task(self, task) -> None:
        """Execute Stage 5 blueprint expansion payload once staged construction reaches 100%."""
        if task.stage != STAGE_EXPANSION:
            return
        pl = task.payload or {}
        k = str(task.kind or "").lower()
        tid = int(task.target_id) if task.target_id is not None else 1
        if k == "pit_pushback":
            pit = self.mine_layout.pits.get(tid)
            if pit is not None:
                lp = self.mine_layout.loading_points.get(tid)
                pit.pushback_lateral(
                    str(pl.get("direction", "north")),
                    float(pl.get("expand_m", 20.0)),
                    start_xy=lp,
                )
                self.expansion_actions_count += 1
        elif k == "pit_redesign":
            pit = self.mine_layout.pits.get(tid)
            if pit is not None:
                pit.redesign(
                    depth=pl.get("depth_m"),
                    batter_angle_deg=pl.get("batter_angle_deg"),
                    berm_width_m=pl.get("berm_width_m"),
                )
                self.expansion_actions_count += 1
        elif k == "dump_extension":
            dump = self.mine_layout.dumps.get(tid)
            if dump is not None:
                tp = self.mine_layout.tip_points.get(tid)
                dump.expand_footprint(
                    str(pl.get("direction", "east")),
                    float(pl.get("expand_m", 20.0)),
                    tip_xy=tp,
                )
                self._dump_bay_resources.pop(tid, None)
                self._pad_halted[tid] = False
                self.expansion_actions_count += 1
        elif k == "dump_lift":
            dump = self.mine_layout.dumps.get(tid)
            if dump is not None:
                dump.expand_lifts(int(pl.get("extra_lifts", 1)))
                self._pad_halted[tid] = False
                self.expansion_actions_count += 1
        elif k == "tsf_raise":
            tsf = self.mine_layout.tsfs.get(tid)
            if tsf is not None:
                tsf.raise_embankment(float(pl.get("raise_m", 3.0)), staged=False)
                self.expansion_actions_count += 1
        elif k == "plant_expansion":
            plant = self.mine_layout.plants.get(tid)
            if plant is not None:
                delta = float(pl.get("add_tpd", 2000.0))
                if delta > 0.0:
                    plant.throughput_tpd += delta
                    self.expansion_actions_count += 1
        elif k == "road_reroute":
            pts = [(float(p[0]), float(p[1])) for p in (pl.get("points") or [])]
            if len(pts) >= 2 and tid in self.mine_layout.roads.roads:
                self.mine_layout.roads.replace_road(tid, pts)
                roads_cfg = self.cfg.get("roads", {})
                excl = (
                    [p.rect for p in self.mine_layout.pits.values()]
                    + [d.rect for d in self.mine_layout.dumps.values()]
                    + [p.rect for p in self.mine_layout.plants.values()]
                    + [t.rect for t in self.mine_layout.tsfs.values()]
                    + [w.rect for w in self.mine_layout.water_ponds.values()]
                )
                g = self.terrain.grade_road_corridor(
                    pts,
                    width_m=float(roads_cfg.get("corridor_width_m", 12.0)),
                    skirt_m=4.0,
                    exclude_rects=excl,
                    max_grade=float(roads_cfg.get("max_grade", 0.10)),
                )
                if g.get("graded"):
                    ew_m3 = float(g.get("earthworks_m3", 0.0))
                    rate = float(self.cfg.get("economics", {}).get("earthworks_capex_usd_m3", 4.50))
                    self.earthworks_cut_m3 += float(g.get("cut_m3", 0.0))
                    self.earthworks_fill_m3 += float(g.get("fill_m3", 0.0))
                    self.earthworks_capex_usd += ew_m3 * rate
                new_route = self._resolve_route()
                if new_route is not None:
                    self.route = new_route
                new_ore = self._resolve_ore_route()
                if new_ore is not None:
                    self.route_ore = new_ore
                new_paf = self._resolve_paf_route()
                if new_paf is not None:
                    self.route_paf = new_paf
                self.expansion_actions_count += 1
        elif k == "pipe_reroute":
            pts = [[round(float(p[0]), 2), round(float(p[1]), 2)] for p in (pl.get("points") or [])]
            wp = self.mine_layout.water_pipes.get(tid)
            if wp is not None and len(pts) >= 2:
                wp["points"] = pts
                wp["length_m"] = round(sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:])), 1)
                self.expansion_actions_count += 1

    def _apply_deferred_blueprint_grading(self, task) -> None:
        """Apply deferred DEM pad/road earthworks grading when a Blueprint build task completes."""
        k = str(task.kind).lower()
        geom = task.geometry or {}
        rate = float(self.cfg.get("economics", {}).get("earthworks_capex_usd_m3", 4.50))
        excl: list[tuple[float, float, float, float]] = []
        own_ref = task.facility_ref
        for pid, p in self.mine_layout.pits.items():
            if f"pit:{pid}" != own_ref:
                excl.append(p.rect)
        for did, d in self.mine_layout.dumps.items():
            if f"dump:{did}" != own_ref:
                excl.append(d.rect)
        for plid, pl in self.mine_layout.plants.items():
            if f"plant:{plid}" != own_ref:
                excl.append(pl.rect)
        for tid, tsf in self.mine_layout.tsfs.items():
            if f"tsf:{tid}" != own_ref:
                excl.append(tsf.rect)
        for wpid, wp in self.mine_layout.water_ponds.items():
            if f"pond:{wpid}" != own_ref:
                excl.append(wp.rect)

        if k == "road":
            pts = geom.get("points") or []
            if len(pts) < 2:
                return
            roads_cfg = self.cfg.get("roads", {})
            g = self.terrain.grade_road_corridor(
                pts,
                width_m=float(roads_cfg.get("corridor_width_m", 12.0)),
                skirt_m=4.0,
                exclude_rects=excl,
                max_grade=float(roads_cfg.get("max_grade", 0.10)),
            )
        elif k in ("dump", "stockpile", "paf_dump", "topsoil", "water_pond", "plant", "tsf"):
            rect = geom.get("rect")
            if not rect or len(rect) < 4:
                return
            skirt_m = float(self.cfg.get("roads", {}).get("pad_skirt_m", 6.0))
            g = self.terrain.grade_pad(rect[0], rect[1], rect[2], rect[3], skirt_m=skirt_m, exclude_rects=excl)
            if g.get("graded") and task.target_id is not None:
                tid = int(task.target_id)
                if k in ("dump", "stockpile", "paf_dump", "topsoil") and tid in self.mine_layout.dumps:
                    dmp = self.mine_layout.dumps[tid]
                    if dmp.placed_loose_m3 <= EPS:
                        dmp.base = self.terrain.flat[dmp.order].copy()
                elif k == "water_pond" and tid in self.mine_layout.water_ponds:
                    wp = self.mine_layout.water_ponds[tid]
                    wp.base_elevation_m = float(self.terrain.flat[wp.cells].mean())
                elif k == "tsf" and tid in self.mine_layout.tsfs:
                    tsf = self.mine_layout.tsfs[tid]
                    tsf.base_elevation_m = float(self.terrain.flat[tsf.cells].mean())
        else:
            return

        if g.get("graded"):
            ew_m3 = float(g.get("earthworks_m3", 0.0))
            self.earthworks_cut_m3 += float(g.get("cut_m3", 0.0))
            self.earthworks_fill_m3 += float(g.get("fill_m3", 0.0))
            self.earthworks_capex_usd += ew_m3 * rate

    def _route_uses_unbuilt_road(self, route: Route | None) -> bool:
        """True if ``route`` traverses a road segment belonging only to an unbuilt Blueprint road."""
        if route is None or not self.blueprint.tasks:
            return False
        rn = self.mine_layout.roads
        unbuilt_rids = [
            rid for rid in rn.roads
            if not self.blueprint.is_built(f"road:{rid}")
        ]
        if not unbuilt_rids:
            return False
        # Build edge sets (quantized endpoints) for built vs unbuilt roads
        def _seg_key(a: tuple[float, float], b: tuple[float, float]):
            pa = (round(float(a[0]), 2), round(float(a[1]), 2))
            pb = (round(float(b[0]), 2), round(float(b[1]), 2))
            return (pa, pb) if pa <= pb else (pb, pa)

        built_edges = set()
        unbuilt_edges = set()
        for rid, nids in rn.roads.items():
            target = built_edges if self.blueprint.is_built(f"road:{rid}") else unbuilt_edges
            for u, v in zip(nids, nids[1:]):
                if u in rn.nodes and v in rn.nodes:
                    target.add(_seg_key(rn.nodes[u], rn.nodes[v]))
        unbuilt_only = unbuilt_edges - built_edges
        if not unbuilt_only:
            return False
        pts = route.points
        for a, b in zip(pts, pts[1:]):
            if _seg_key(a, b) in unbuilt_only:
                return True
        return False

    def _active_haulage_blocked_by_blueprint(self, pit: Pit | None = None) -> bool:
        """True if active pit-to-dump haulage depends on any still-unbuilt Blueprint facility or road.

        Allows already-built mines to keep operating uninterrupted while the player drafts or
        constructs new mid-run expansion facilities (e.g. a new pond, 2nd dump, or expansion road).
        """
        bp = self.blueprint
        if not bp.tasks:
            return False
        # Before initial greenfield mine commissioning, all Stage 1-3 core works must complete first
        if not bp.core_commissioned and bp.has_unbuilt_core_works():
            return True
        if any(t.stage == STAGE_EARLY_WORKS and t.status != "built" for t in bp.tasks):
            return True
        pid = self.active_pit_id
        if pid is None and pit is not None:
            for k, p_obj in self.mine_layout.pits.items():
                if p_obj is pit:
                    pid = k
                    break
        if pid is not None and not bp.is_built(f"pit:{pid}"):
            return True
        if self.active_dump_id is not None and not bp.is_built(f"dump:{self.active_dump_id}"):
            return True
        if self.active_stockpile_id is not None and not bp.is_built(f"dump:{self.active_stockpile_id}"):
            return True
        if self.active_paf_dump_id is not None and not bp.is_built(f"dump:{self.active_paf_dump_id}"):
            return True
        if self._route_uses_unbuilt_road(self.route):
            return True
        if self._route_uses_unbuilt_road(self.route_ore):
            return True
        if self._route_uses_unbuilt_road(self.route_paf):
            return True
        return False

    def _advance_construction(self, dt: float) -> None:
        if dt <= EPS or not self.blueprint.has_pending_approved():
            return
        was_blocked = self._active_haulage_blocked_by_blueprint() or self.blueprint.has_unbuilt_core_works()
        capex_delta, completed = self.blueprint.step(dt)
        for task in completed:
            if task.stage == STAGE_EXPANSION:
                # Layout-repriced expansions (road_reroute, pipe_reroute, and PAF dump_extension) are
                # priced automatically by compute_layout_capex() once applied — never double-count them!
                repriced = task.kind in ("road_reroute", "pipe_reroute") or bool((task.payload or {}).get("repriced_in_layout"))
                if not repriced:
                    self.earthworks_capex_usd += float(task.capex_usd)
                self._apply_completed_blueprint_task(task)
            elif (task.payload or {}).get("defer_grading"):
                self._apply_deferred_blueprint_grading(task)
        if was_blocked and not self._active_haulage_blocked_by_blueprint():
            # Active pit, dumps, and haul roads are built -> wake any waiting excavators!
            if not self._blast_event.triggered:
                self._blast_event.succeed()
            self._blast_event = self.env.event()
        if completed or capex_delta > 1.0:
            self.record_cashflow_point(force=False)

    def _construction_loop(self):
        step = max(60.0, self.construction_step_s)
        while True:
            yield self.env.timeout(step)
            dt = self.env.now - self._last_construction_t
            self._last_construction_t = self.env.now
            self._advance_construction(dt)

    def set_dewatering(self, on: bool) -> bool:
        self.dewatering_on = bool(on)
        return self.dewatering_on

    def set_ard_treatment(self, on: bool) -> bool:
        self.ard_treatment_on = bool(on)
        return self.ard_treatment_on

    def set_climate(
        self,
        *,
        rainfall_mm_day: float | None = None,
        evaporation_mm_day: float | None = None,
        zero_discharge: bool | None = None,
    ) -> dict:
        if rainfall_mm_day is not None:
            r = float(rainfall_mm_day)
            if r < 0.0 or r > 500.0:
                raise ValueError("rainfall_mm_day must be between 0 and 500 mm/day")
            self.rainfall_mm_day = r
        if evaporation_mm_day is not None:
            e = float(evaporation_mm_day)
            if e < 0.0 or e > 100.0:
                raise ValueError("evaporation_mm_day must be between 0 and 100 mm/day")
            self.evaporation_mm_day = e
        if zero_discharge is not None:
            self.zero_discharge = bool(zero_discharge)
        self.ensure_water_process()
        return {
            "rainfall_mm_day": round(self.rainfall_mm_day, 2),
            "evaporation_mm_day": round(self.evaporation_mm_day, 2),
            "climate_profile": self.climate_profile,
            "eff_rainfall_mm_day": round(self.effective_climate_rates()[0], 2),
            "eff_evaporation_mm_day": round(self.effective_climate_rates()[1], 2),
            "storm_active": bool(
                self.active_storm is not None
                and float(self.env.now) < float(self.active_storm["start_s"]) + float(self.active_storm["duration_s"]) - EPS
            ),
            "storm_events_triggered": int(self.storm_events_triggered),
            "zero_discharge": self.zero_discharge,
        }

    def set_climate_profile(
        self,
        profile: str = "temperate_seasonal",
        *,
        monthly_rain_mm_day: list[float] | None = None,
        monthly_evap_mm_day: list[float] | None = None,
    ) -> dict:
        """Phase 13A: Switch seasonal climate hydrology regime or install a custom 12-month curve."""
        p = str(profile or "steady").strip().lower()
        if p not in CLIMATE_PROFILES:
            raise ValueError(f"Unknown climate profile {profile!r}. Choose from: {', '.join(CLIMATE_PROFILES)}")
        if p == "custom":
            if not monthly_rain_mm_day or len(monthly_rain_mm_day) != 12:
                raise ValueError("Custom climate profile requires 12 monthly rainfall values (mm/day).")
            if not monthly_evap_mm_day or len(monthly_evap_mm_day) != 12:
                raise ValueError("Custom climate profile requires 12 monthly evaporation values (mm/day).")
            r_list = [float(v) for v in monthly_rain_mm_day]
            e_list = [float(v) for v in monthly_evap_mm_day]
            if any(v < 0.0 or v > 500.0 for v in r_list):
                raise ValueError("Monthly rainfall values must be between 0 and 500 mm/day.")
            if any(v < 0.0 or v > 100.0 for v in e_list):
                raise ValueError("Monthly evaporation values must be between 0 and 100 mm/day.")
            self.custom_monthly_rain = r_list
            self.custom_monthly_evap = e_list
        self.climate_profile = p
        self.ensure_water_process()
        eff_r, eff_e, storm_r = self.effective_climate_rates()
        return {
            "profile": self.climate_profile,
            "label": CLIMATE_PROFILES[self.climate_profile]["label"],
            "eff_rainfall_mm_day": round(eff_r, 2),
            "eff_evaporation_mm_day": round(eff_e, 2),
            "storm_mm_day": round(storm_r, 2),
        }

    def trigger_storm_event(
        self,
        *,
        depth_mm: float | None = None,
        duration_hours: float | None = None,
        label: str | None = None,
    ) -> dict:
        """Phase 13A: Trigger a design storm surge event (default 1-in-100-year 24-hr storm, 120 mm)."""
        wt = self.cfg.get("water", {})
        d_mm = float(wt.get("storm_100yr_depth_mm", 120.0) if depth_mm is None else depth_mm)
        dur_h = float(wt.get("storm_100yr_duration_h", 24.0) if duration_hours is None else duration_hours)
        if not (5.0 <= d_mm <= 600.0):
            raise ValueError("Storm depth_mm must be between 5 and 600 mm.")
        if not (1.0 <= dur_h <= 168.0):
            raise ValueError("Storm duration_hours must be between 1 and 168 hours.")
        lbl = str(label or f"100-yr Design Storm ({d_mm:g} mm / {dur_h:g} h)")
        self.active_storm = {
            "label": lbl,
            "start_s": float(self.env.now),
            "duration_s": dur_h * 3600.0,
            "depth_mm": d_mm,
        }
        self.storm_events_triggered += 1
        self.ensure_water_process()
        peak_mm_day = 2.0 * d_mm / (dur_h / 24.0)
        return {
            "label": lbl,
            "depth_mm": round(d_mm, 1),
            "duration_hours": round(dur_h, 1),
            "peak_mm_day": round(peak_mm_day, 1),
            "start_s": round(float(self.env.now), 1),
        }

    def effective_climate_rates(
        self,
        t0_s: float | None = None,
        t1_s: float | None = None,
    ) -> tuple[float, float, float]:
        """Return (effective_rain_mm_day, effective_evap_mm_day, storm_component_mm_day).

        When [t0_s, t1_s] is supplied, storm precipitation is analytically integrated over the
        interval so total storm depth is conserved identically for any timestep size.
        """
        now_s = float(self.env.now) if t1_s is None else float(t1_s)
        mid_s = now_s if t0_s is None else 0.5 * (float(t0_s) + float(t1_s))
        day_of_year = mid_s / 86400.0
        base_r, base_e = seasonal_rates_at_day(
            day_of_year,
            self.climate_profile,
            self.rainfall_mm_day,
            self.evaporation_mm_day,
            custom_rain=self.custom_monthly_rain,
            custom_evap=self.custom_monthly_evap,
        )
        if t0_s is not None and t1_s is not None and t1_s > t0_s:
            dt_days = (t1_s - t0_s) / 86400.0
            storm_mm = storm_depth_mm_in_interval(self.active_storm, t0_s, t1_s)
            storm_mm_day = storm_mm / dt_days if dt_days > EPS else 0.0
        else:
            storm_mm_day = storm_intensity_mm_day(self.active_storm, now_s)
        return base_r + storm_mm_day, base_e, storm_mm_day

    def _on_tailings_generated(
        self,
        tailings_t: float,
        dt_s: float,
        tsf_id: int | None = None,
    ) -> None:
        """Route plant tailings slurry into the TSF (solids beach + supernatant + reclaim)."""
        if tailings_t <= EPS:
            return
        c_s = self.slurry_solids_pct / 100.0
        slurry_water_m3 = tailings_t * (1.0 - c_s) / c_s
        tsf = self.mine_layout.tsfs.get(tsf_id) if tsf_id is not None else self._primary_tsf()
        if tsf is None:
            self.water.makeup_m3 += slurry_water_m3
            self.water.entrained_m3 += slurry_water_m3
            self.water.uncontained_tailings_t += tailings_t
            return

        dt_days = max(0.0, dt_s) / 86400.0
        reclaim_cap = self.reclaim_pump_m3_day * dt_days if dt_days > 0 else slurry_water_m3
        reclaim = min(slurry_water_m3, tsf.pond_volume_m3, reclaim_cap)
        tsf.pond_volume_m3 -= reclaim
        tsf.flux["reclaim_out_m3"] += reclaim
        self.water.reclaim_m3 += reclaim

        # Also reclaim captured contact/sediment pond water before drawing fresh make-up water
        need_more = slurry_water_m3 - reclaim
        if need_more > EPS:
            for _, wp in sorted(self.mine_layout.water_ponds.items()):
                if wp.kind in ("contact_pond", "sediment_pond") and wp.volume_m3 > EPS:
                    take = min(need_more, wp.volume_m3, max(0.0, reclaim_cap - reclaim))
                    if take > EPS:
                        wp.volume_m3 -= take
                        self.water.reclaim_m3 += take
                        reclaim += take
                        need_more -= take
                    if need_more <= EPS:
                        break

        makeup = slurry_water_m3 - reclaim
        self.water.makeup_m3 += makeup

        beach_vol = tsf.deposit_solids(tailings_t, self.tsf_dry_density)
        porosity = max(0.0, 1.0 - self.tsf_dry_density / self.density)
        entrained = min(slurry_water_m3, beach_vol * porosity)
        supernatant = slurry_water_m3 - entrained
        self.water.entrained_m3 += entrained
        tsf.flux["slurry_water_in_m3"] += slurry_water_m3
        tsf.flux["entrained_out_m3"] += entrained
        tsf.pond_volume_m3 += supernatant
        if dt_days > EPS:
            self.last_water_rates["slurry_m3_day"] = round(slurry_water_m3 / dt_days, 1)
            self.last_water_rates["reclaim_m3_day"] = round(reclaim / dt_days, 1)
            self.last_water_rates["makeup_m3_day"] = round(makeup / dt_days, 1)
            self.last_water_rates["entrained_m3_day"] = round(entrained / dt_days, 1)

    def _water_node_avail(self, node: str | None) -> float:
        if not node or ":" not in node:
            return 0.0
        kind, raw_id = node.split(":", 1)
        nid = int(raw_id)
        if kind == "pit":
            return max(0.0, self.water.pit_water_m3)
        if kind == "pond" and nid in self.mine_layout.water_ponds:
            if not self.blueprint.is_built(f"pond:{nid}"):
                return 0.0
            return max(0.0, self.mine_layout.water_ponds[nid].volume_m3)
        if kind == "tsf" and nid in self.mine_layout.tsfs:
            if not self.blueprint.is_built(f"tsf:{nid}"):
                return 0.0
            return max(0.0, self.mine_layout.tsfs[nid].pond_volume_m3)
        return 0.0

    def _water_node_spare(self, node: str | None) -> float:
        if not node or ":" not in node:
            return 0.0
        kind, raw_id = node.split(":", 1)
        nid = int(raw_id)
        if kind == "pit":
            return 1e12
        if kind == "pond" and nid in self.mine_layout.water_ponds:
            if not self.blueprint.is_built(f"pond:{nid}"):
                return 0.0
            wp = self.mine_layout.water_ponds[nid]
            return max(0.0, wp.usable_capacity_m3 - wp.volume_m3)
        if kind == "tsf" and nid in self.mine_layout.tsfs:
            if not self.blueprint.is_built(f"tsf:{nid}"):
                return 0.0
            tsf = self.mine_layout.tsfs[nid]
            return max(0.0, tsf.max_pond_volume_m3 - tsf.pond_volume_m3)
        return 0.0

    def _water_node_transfer(self, src: str | None, dst: str | None, amount: float) -> float:
        if amount <= EPS or not src or not dst or src == dst:
            return 0.0
        moved = min(amount, self._water_node_avail(src), self._water_node_spare(dst))
        if moved <= EPS:
            return 0.0
        sk, sid = src.split(":", 1)
        dk, did = dst.split(":", 1)
        sid_i, did_i = int(sid), int(did)
        if sk == "pit":
            self.water.pit_water_m3 -= moved
        elif sk == "pond" and sid_i in self.mine_layout.water_ponds:
            self.mine_layout.water_ponds[sid_i].volume_m3 -= moved
        elif sk == "tsf" and sid_i in self.mine_layout.tsfs:
            self.mine_layout.tsfs[sid_i].pond_volume_m3 -= moved
            self.mine_layout.tsfs[sid_i].flux["transfer_out_m3"] += moved
        else:
            return 0.0

        if dk == "pit":
            self.water.pit_water_m3 += moved
        elif dk == "pond" and did_i in self.mine_layout.water_ponds:
            self.mine_layout.water_ponds[did_i].volume_m3 += moved
        elif dk == "tsf" and did_i in self.mine_layout.tsfs:
            self.mine_layout.tsfs[did_i].pond_volume_m3 += moved
            if sk == "pit":
                self.water.dewater_to_tsf_m3 += moved
                self.mine_layout.tsfs[did_i].flux["dewater_in_m3"] += moved
            else:
                self.mine_layout.tsfs[did_i].flux["transfer_in_m3"] += moved
        return moved

    def _deposit_to_pond_or_pit(
        self,
        vol: float,
        *,
        preferred_kinds: tuple[str, ...] = ("contact_pond", "sediment_pond", "evap_pond"),
        exclude_pond_id: int | None = None,
        allow_tsf: bool = False,
        dt_days: float = 0.0,
    ) -> float:
        """Store ``vol`` in available engineered ponds (optionally TSF), overflowing to mine pit under zero discharge."""
        rem = max(0.0, float(vol))
        if rem <= EPS:
            return 0.0
        for kind in preferred_kinds:
            for pid, wp in sorted(self.mine_layout.water_ponds.items()):
                if pid == exclude_pond_id or wp.kind != kind or not self.blueprint.is_built(f"pond:{pid}"):
                    continue
                spare = max(0.0, wp.usable_capacity_m3 - wp.volume_m3)
                take = min(rem, spare)
                if take > EPS:
                    wp.volume_m3 += take
                    rem -= take
                if rem <= EPS:
                    return 0.0
        if allow_tsf:
            for tid, tsf in sorted(self.mine_layout.tsfs.items()):
                if not self.blueprint.is_built(f"tsf:{tid}"):
                    continue
                spare = max(0.0, tsf.max_pond_volume_m3 - tsf.pond_volume_m3)
                take = min(rem, spare)
                if take > EPS:
                    tsf.pond_volume_m3 += take
                    tsf.flux["transfer_in_m3"] += take
                    rem -= take
                if rem <= EPS:
                    return 0.0
        if rem > EPS:
            # Attribute excess incoming runoff to the full receiving built pond(s) for cause-and-effect telemetry
            if exclude_pond_id is None:
                cands = [
                    wp for pid, wp in sorted(self.mine_layout.water_ponds.items())
                    if wp.kind in preferred_kinds and self.blueprint.is_built(f"pond:{pid}")
                ]
                if cands:
                    share = rem / len(cands)
                    for wp in cands:
                        wp.overflow_m3 += share
                        if dt_days > EPS:
                            wp.last_overflow_m3_day += share / dt_days
            if self.zero_discharge:
                self.water.pit_water_m3 += rem
                self.water.overflow_to_pit_m3 += rem
            else:
                self.water.river_discharge_m3 += rem
        return rem

    def _advance_water(self, dt: float) -> None:
        if dt <= EPS:
            return
        built_tsfs = [
            (tid, tsf) for tid, tsf in sorted(self.mine_layout.tsfs.items())
            if self.blueprint.is_built(f"tsf:{tid}")
        ]
        built_ponds = [
            (wpid, wp) for wpid, wp in sorted(self.mine_layout.water_ponds.items())
            if self.blueprint.is_built(f"pond:{wpid}")
        ]
        built_dumps = [
            (did, d) for did, d in sorted(self.mine_layout.dumps.items())
            if self.blueprint.is_built(f"dump:{did}")
        ]
        built_plants = [
            (pid_pl, pl) for pid_pl, pl in sorted(self.mine_layout.plants.items())
            if self.blueprint.is_built(f"plant:{pid_pl}")
        ]
        built_channels = [
            (cid, ch) for cid, ch in sorted(self.mine_layout.channels.items())
            if self.blueprint.is_built(f"channel:{cid}")
        ]
        built_pipes = [
            (pipe_id, wp) for pipe_id, wp in sorted(self.mine_layout.water_pipes.items())
            if self.blueprint.is_built(f"water_pipe:{pipe_id}")
        ]
        built_pumps = [
            pm for pmid, pm in sorted(self.mine_layout.pumps.items())
            if self.blueprint.is_built(f"pump:{pmid}")
        ]
        has_tsf = bool(built_tsfs)
        has_ponds = bool(built_ponds)
        has_dumps = bool(built_dumps)
        has_plants = bool(built_plants)
        all_pits = [
            p for pid, p in sorted(self.mine_layout.pits.items())
            if self.blueprint.is_built(f"pit:{pid}")
        ]
        excavated_pits = [p for p in all_pits if p.removed_bank_m3 > EPS]
        has_paf = (self.water.paf_waste_unsegregated_t + self.water.paf_waste_segregated_t) > EPS
        if not (has_tsf or has_ponds or has_dumps or has_plants or excavated_pits or has_paf):
            return

        dt_days = dt / 86400.0
        t1_s = float(self.env.now)
        t0_s = max(0.0, t1_s - dt)
        eff_rain_mm_day, eff_evap_mm_day, storm_mm_day = self.effective_climate_rates(t0_s, t1_s)
        rain_m = (eff_rain_mm_day / 1000.0) * dt_days
        evap_m = (eff_evap_mm_day / 1000.0) * dt_days

        # Track step deltas for GoldSim-style instantaneous m3/day link rates
        w_rain0 = self.water.rainfall_m3
        w_evap0 = self.water.evaporation_m3
        w_gw0 = self.water.groundwater_m3
        w_runoff0 = self.water.runoff_in_m3
        w_div0 = self.water.diverted_runoff_m3
        w_seep0 = self.water.seepage_m3
        w_dewater0 = self.water.dewater_to_tsf_m3
        w_pump0 = self.water.pump_transfer_m3
        w_river0 = self.water.river_discharge_m3

        for ch in self.mine_layout.channels.values():
            ch["last_flow_m3_day"] = 0.0
        for wp in self.mine_layout.water_pipes.values():
            wp["last_flow_m3_day"] = 0.0
        for pm in self.mine_layout.pumps.values():
            pm["last_flow_m3_day"] = 0.0

        # 1. Direct rainfall, evaporation & seepage on TSFs
        for _, tsf in built_tsfs:
            rain = rain_m * tsf.area_m2
            tsf.pond_volume_m3 += rain
            tsf.flux["rain_in_m3"] += rain
            self.water.rainfall_m3 += rain

            eff_evap_area = tsf.effective_evap_area_m2(
                self.tsf_beach_evap_factor,
                self.tsf_full_pool_depth_m,
            )
            evap = min(tsf.pond_volume_m3, evap_m * eff_evap_area)
            tsf.pond_volume_m3 -= evap
            tsf.flux["evap_out_m3"] += evap
            self.water.evaporation_m3 += evap

            seep = min(tsf.pond_volume_m3, self.tsf_seepage_m3_day * dt_days)
            tsf.pond_volume_m3 -= seep
            tsf.flux["seepage_out_m3"] += seep
            self.water.seepage_m3 += seep

        # 2. Direct rainfall, evaporation & seepage on Water Management Ponds
        for _, wp in built_ponds:
            wp.last_overflow_m3_day = 0.0
            rain = rain_m * wp.area_m2
            wp.volume_m3 += rain
            self.water.rainfall_m3 += rain

            evap = min(wp.volume_m3, evap_m * wp.area_m2 * float(wp.spec["evap_factor"]))
            wp.volume_m3 -= evap
            self.water.evaporation_m3 += evap

            seep_rate = float(wp.spec.get("seepage_m3_day", 0.0))
            if seep_rate > EPS:
                seep = min(wp.volume_m3, seep_rate * dt_days)
                wp.volume_m3 -= seep
                self.water.seepage_m3 += seep

        # 3. Direct rainfall, groundwater inflow & pit-lake evaporation on Pits
        for pit in excavated_pits:
            pit_area = float(pit.cells.size * self.terrain.cell_area)
            pit_depth = max(0.0, float(pit.surface.mean()) - pit.floor_elevation())
            gw = self.pit_inflow_m3_day_per_m * pit_depth * dt_days
            self.water.pit_water_m3 += gw
            self.water.groundwater_m3 += gw

            rain_p = rain_m * pit_area
            self.water.pit_water_m3 += rain_p
            self.water.rainfall_m3 += rain_p

            evap_p = min(self.water.pit_water_m3, evap_m * pit_area)
            self.water.pit_water_m3 -= evap_p
            self.water.evaporation_m3 += evap_p

        # 4. Zero-discharge surface runoff from dumps, stockpiles, topsoil piles & plant pads
        has_diversion = any(ch.get("kind") == "diversion" for _, ch in built_channels)
        div_frac = self.diversion_reduction if has_diversion else 0.0
        if rain_m > EPS and (has_dumps or has_plants):
            pad_sources: list[tuple[str, float, float]] = []
            for did, d in built_dumps:
                area = float(d.rect[2] * d.rect[3])
                c_r = self.runoff_coeff_topsoil if d.kind == "topsoil" else self.runoff_coeff_pad
                pad_sources.append((f"dump:{did}", area, c_r))
            for pid_pl, pl in built_plants:
                area = float(pl.rect[2] * pl.rect[3])
                pad_sources.append((f"plant:{pid_pl}", area, self.runoff_coeff_pad))

            drainage_chans = [
                ch for _, ch in built_channels
                if ch.get("kind") == "drainage"
            ]
            for src_key, area, c_r in pad_sources:
                gross = rain_m * area * c_r
                if gross <= EPS:
                    continue
                diverted = gross * div_frac
                net = gross - diverted
                self.water.diverted_runoff_m3 += diverted
                self.water.runoff_in_m3 += net

                rem = net
                # Prefer drainage channel specifically connected to this pad
                for ch in drainage_chans:
                    if ch.get("source") == src_key and ch.get("dest"):
                        cap_rem = max(0.0, float(ch["capacity_m3_day"]) * dt_days - float(ch["last_flow_m3_day"]) * dt_days)
                        spare = self._water_node_spare(ch["dest"])
                        flow = min(rem, cap_rem, spare)
                        if flow > EPS:
                            dk, did_s = ch["dest"].split(":", 1)
                            did_i = int(did_s)
                            if dk == "pond" and did_i in self.mine_layout.water_ponds:
                                self.mine_layout.water_ponds[did_i].volume_m3 += flow
                            elif dk == "tsf" and did_i in self.mine_layout.tsfs:
                                self.mine_layout.tsfs[did_i].pond_volume_m3 += flow
                                self.mine_layout.tsfs[did_i].flux["runoff_in_m3"] += flow
                            else:
                                self.water.pit_water_m3 += flow
                            self.water.channel_flow_m3 += flow
                            ch["last_flow_m3_day"] = round(float(ch["last_flow_m3_day"]) + flow / dt_days, 1)
                            rem -= flow
                        if rem <= EPS:
                            break
                if rem > EPS:
                    # Capture in any available Contact / Sediment Pond, else route into Mine Pit (zero discharge!)
                    self._deposit_to_pond_or_pit(
                        rem, preferred_kinds=("contact_pond", "sediment_pond"), dt_days=dt_days,
                    )

        # 5. Active gravity Drainage Channels between storage nodes (pond/tsf -> pond/tsf)
        for _, ch in built_channels:
            if ch.get("kind") != "drainage":
                continue
            src, dst = ch.get("source"), ch.get("dest")
            if not src or not dst or not src.startswith(("pond:", "tsf:")):
                continue
            avail = self._water_node_avail(src)
            if avail <= EPS:
                continue
            cap = float(ch.get("capacity_m3_day", self.default_channel_m3_day)) * dt_days
            moved = self._water_node_transfer(src, dst, min(avail * 0.5, cap))
            if moved > EPS:
                self.water.channel_flow_m3 += moved
                ch["last_flow_m3_day"] = round(float(ch["last_flow_m3_day"]) + moved / dt_days, 1)

        # 6. Pressurized Water Pipes & Pump Stations (respects Phase 11.1 operator water-level setpoints!)
        pumped_from_node: dict[str, float] = {}
        for pipe_id, wp in built_pipes:
            src, dst = wp.get("source"), wp.get("dest")
            if not src or not dst:
                continue
            attached_pumps = [
                pm for pm in built_pumps
                if pm.get("active", True) and (pm.get("pipe_id") == pipe_id or (src and pm.get("node") == src))
            ]
            if attached_pumps:
                rate_m3_day = sum(float(pm.get("capacity_m3_day", self.default_pump_m3_day)) for pm in attached_pumps)
            elif src.startswith("pit:"):
                rate_m3_day = self.dewatering_capacity_m3_day if self.dewatering_on else 0.0
            else:
                rate_m3_day = float(wp.get("capacity_m3_day", self.default_pump_m3_day)) * 0.35
            if rate_m3_day <= EPS:
                continue
            want_move = rate_m3_day * dt_days
            # Respect operator water-level setpoint on source pond or TSF
            sk, sid_s = src.split(":", 1) if ":" in src else ("", "")
            sid_i = int(sid_s) if sid_s.isdigit() else -1
            if sk == "pond" and sid_i in self.mine_layout.water_ponds:
                src_p = self.mine_layout.water_ponds[sid_i]
                if src_p.target_depth_m is not None:
                    excess = max(0.0, (src_p.water_depth_m - src_p.target_depth_m) * src_p.area_m2)
                    want_move = min(want_move, excess)
            elif sk == "tsf" and sid_i in self.mine_layout.tsfs:
                src_t = self.mine_layout.tsfs[sid_i]
                if src_t.target_freeboard_m is not None:
                    excess = max(0.0, min(src_t.pond_volume_m3, (src_t.target_freeboard_m - src_t.freeboard_m) * src_t.area_m2))
                    want_move = min(want_move, excess)
            if want_move <= EPS:
                continue
            moved = self._water_node_transfer(src, dst, want_move)
            if moved > EPS:
                self.water.pump_transfer_m3 += moved
                pumped_from_node[src] = pumped_from_node.get(src, 0.0) + moved
                flow_day = moved / dt_days
                wp["last_flow_m3_day"] = round(flow_day, 1)
                if attached_pumps:
                    per_p = flow_day / len(attached_pumps)
                    for pm in attached_pumps:
                        pm["last_flow_m3_day"] = round(float(pm["last_flow_m3_day"]) + per_p, 1)

        # 6b. Phase 11.1 Active Water-Level Setpoint Status & Permitted Discharge Drawdown
        for pid_wp, wp_pond in built_ponds:
            if wp_pond.target_depth_m is None:
                wp_pond.setpoint_status = "none"
                continue
            key = f"pond:{pid_wp}"
            excess = max(0.0, (wp_pond.water_depth_m - wp_pond.target_depth_m) * wp_pond.area_m2)
            moved_out = pumped_from_node.get(key, 0.0)
            if excess > EPS and not self.zero_discharge:
                p_pumps = [pm for pm in built_pumps if pm.get("active", True) and pm.get("node") == key]
                if p_pumps:
                    cap_m3 = sum(float(pm.get("capacity_m3_day", self.default_pump_m3_day)) for pm in p_pumps) * dt_days
                    dis = min(excess, cap_m3)
                    if dis > EPS:
                        wp_pond.volume_m3 -= dis
                        self.water.river_discharge_m3 += dis
                        moved_out += dis
                        excess -= dis
                        per_p = (dis / dt_days) / len(p_pumps)
                        for pm in p_pumps:
                            pm["last_flow_m3_day"] = round(float(pm["last_flow_m3_day"]) + per_p, 1)
            if excess <= 1.0:
                wp_pond.setpoint_status = "holding"
            elif moved_out > EPS:
                wp_pond.setpoint_status = "pumping"
            else:
                wp_pond.setpoint_status = "blocked"

        for tid, tsf in built_tsfs:
            if tsf.target_freeboard_m is None:
                tsf.setpoint_status = "none"
                continue
            key = f"tsf:{tid}"
            excess = max(0.0, min(tsf.pond_volume_m3, (tsf.target_freeboard_m - tsf.freeboard_m) * tsf.area_m2))
            moved_out = pumped_from_node.get(key, 0.0)
            if excess > EPS and not self.zero_discharge:
                t_pumps = [pm for pm in built_pumps if pm.get("active", True) and pm.get("node") == key]
                if t_pumps:
                    cap_m3 = sum(float(pm.get("capacity_m3_day", self.default_pump_m3_day)) for pm in t_pumps) * dt_days
                    dis = min(excess, cap_m3)
                    if dis > EPS:
                        tsf.pond_volume_m3 -= dis
                        tsf.flux["discharge_out_m3"] += dis
                        self.water.river_discharge_m3 += dis
                        moved_out += dis
                        excess -= dis
                        per_p = (dis / dt_days) / len(t_pumps)
                        for pm in t_pumps:
                            pm["last_flow_m3_day"] = round(float(pm["last_flow_m3_day"]) + per_p, 1)
            if excess <= 1.0:
                tsf.setpoint_status = "holding"
            elif moved_out > EPS:
                tsf.setpoint_status = "pumping"
            else:
                tsf.setpoint_status = "blocked"

        # 6c. Phase 11.3 Staged TSF Embankment Raise Construction (progressive earthworks over simulated time)
        for _, tsf in built_tsfs:
            tsf.advance_embankment_raise(dt)

        # 7. Automatic pit sump dewatering (when dewatering is ON)
        if self.dewatering_on and self.water.pit_water_m3 > EPS:
            pit_pumps = [
                pm for pm in built_pumps
                if pm.get("active", True) and str(pm.get("node") or "").startswith("pit:")
            ]
            extra_cap = sum(float(pm.get("capacity_m3_day", 0.0)) for pm in pit_pumps)
            pump_cap = (self.dewatering_capacity_m3_day + extra_cap) * dt_days
            want = min(self.water.pit_water_m3, pump_cap)
            if want > EPS:
                # Prefer Evaporation / Contact Ponds with spare capacity, then primary built TSF
                rem = want
                for kind in ("evap_pond", "contact_pond", "sediment_pond"):
                    for _, wp_pond in built_ponds:
                        if wp_pond.kind != kind:
                            continue
                        spare = max(0.0, wp_pond.usable_capacity_m3 - wp_pond.volume_m3)
                        take = min(rem, spare)
                        if take > EPS:
                            self.water.pit_water_m3 -= take
                            wp_pond.volume_m3 += take
                            self.water.pump_transfer_m3 += take
                            rem -= take
                        if rem <= EPS:
                            break
                    if rem <= EPS:
                        break
                if rem > EPS:
                    tsf = built_tsfs[0][1] if built_tsfs else None
                    if tsf is not None:
                        spare_tsf = max(0.0, tsf.max_pond_volume_m3 - tsf.pond_volume_m3)
                        take = min(rem, spare_tsf) if self.zero_discharge else rem
                        if take > EPS:
                            self.water.pit_water_m3 -= take
                            tsf.pond_volume_m3 += take
                            tsf.flux["dewater_in_m3"] += take
                            self.water.dewater_to_tsf_m3 += take
                            rem -= take
                    elif not self.zero_discharge:
                        self.water.pit_water_m3 -= rem
                        self.water.river_discharge_m3 += rem
                        rem = 0.0
                # Under zero_discharge with no spare pond or TSF space, remaining water stays in pit!

        # 8. Freeboard enforcement on Water Ponds and TSFs (zero-discharge overflows to Evap Pond -> Mine Pit)
        for pid_wp, wp_pond in built_ponds:
            excess = wp_pond.volume_m3 - wp_pond.usable_capacity_m3
            if excess > EPS:
                wp_pond.volume_m3 -= excess
                wp_pond.overflow_m3 += excess
                if dt_days > EPS:
                    wp_pond.last_overflow_m3_day += excess / dt_days
                if self.zero_discharge:
                    self._deposit_to_pond_or_pit(
                        excess,
                        preferred_kinds=("evap_pond", "contact_pond", "sediment_pond"),
                        exclude_pond_id=pid_wp,
                        allow_tsf=True,
                    )
                else:
                    self.water.river_discharge_m3 += excess

        for _, tsf in built_tsfs:
            excess = tsf.pond_volume_m3 - tsf.max_pond_volume_m3
            if excess > EPS:
                tsf.pond_volume_m3 -= excess
                if self.zero_discharge:
                    tsf.flux["overflow_out_m3"] += excess
                    self._deposit_to_pond_or_pit(
                        excess,
                        preferred_kinds=("evap_pond", "contact_pond", "sediment_pond"),
                        allow_tsf=False,
                    )
                else:
                    tsf.flux["discharge_out_m3"] += excess
                    self.water.river_discharge_m3 += excess

        # 9. Acid Rock Drainage (ARD) generation from exposed PAF waste & lime neutralization
        if has_paf:
            rain_factor = max(0.1, eff_rain_mm_day / 2.5)
            unseg_acid = self.water.paf_waste_unsegregated_t * self.ard_rate_kg_t_day * rain_factor * dt_days
            seg_acid = (
                self.water.paf_waste_segregated_t
                * self.ard_rate_kg_t_day
                * (1.0 - self.paf_cover_efficiency)
                * rain_factor
                * dt_days
            )
            acid = unseg_acid + seg_acid
            if acid > EPS:
                self.water.ard_acidity_kg += acid
                if self.ard_treatment_on:
                    self.water.ard_neutralized_kg += acid
                    self.water.lime_consumed_kg += acid * self.lime_stoich_ratio
                else:
                    self.water.ard_untreated_kg += acid

        # Record instantaneous m3/day rates for Phase 13A GoldSim-style Water Balance Diagram
        if dt_days > EPS:
            self.last_water_rates.update({
                "eff_rain_mm_day": round(eff_rain_mm_day, 2),
                "eff_evap_mm_day": round(eff_evap_mm_day, 2),
                "storm_mm_day": round(storm_mm_day, 2),
                "rain_m3_day": round((self.water.rainfall_m3 - w_rain0) / dt_days, 1),
                "evap_m3_day": round((self.water.evaporation_m3 - w_evap0) / dt_days, 1),
                "gw_m3_day": round((self.water.groundwater_m3 - w_gw0) / dt_days, 1),
                "runoff_m3_day": round((self.water.runoff_in_m3 - w_runoff0) / dt_days, 1),
                "diverted_m3_day": round((self.water.diverted_runoff_m3 - w_div0) / dt_days, 1),
                "seepage_m3_day": round((self.water.seepage_m3 - w_seep0) / dt_days, 1),
                "dewater_m3_day": round((self.water.dewater_to_tsf_m3 - w_dewater0) / dt_days, 1),
                "pump_m3_day": round((self.water.pump_transfer_m3 - w_pump0) / dt_days, 1),
                "river_m3_day": round((self.water.river_discharge_m3 - w_river0) / dt_days, 1),
            })

        # Expire completed storm event cleanly
        if self.active_storm is not None:
            end_s = float(self.active_storm["start_s"]) + float(self.active_storm["duration_s"])
            if t1_s >= end_s - EPS:
                self.active_storm = None

    def _water_loop(self):
        step = max(1.0, self.water_step_s)
        while True:
            yield self.env.timeout(step)
            dt = self.env.now - self._last_water_t
            self._last_water_t = self.env.now
            self._advance_water(dt)
            self._advance_news_events()

    def _advance_news_events(self) -> None:
        """Phase 18A: Accrue fuel-spike OPEX incrementally and trigger scheduled seeded events."""
        now_s = float(self.env.now)
        delta_dug = max(0.0, self.dug_t - self._last_event_dug_t)
        self._last_event_dug_t = self.dug_t
        if delta_dug > EPS:
            fm = self.events.fuel_mult(now_s)
            if fm > 1.0001:
                ec = self.cfg.get("economics", {})
                fuel_base_usd_t = float(ec.get("mining_cost_usd_t", 3.20)) * 0.50
                self.event_opex_delta_usd += delta_dug * fuel_base_usd_t * (fm - 1.0)
        self.events.maybe_trigger(now_s, mine_operating=(self.dug_t > 1000.0))

    def trigger_market_event(self, kind: str | None = None) -> dict:
        """Trigger a deterministic (or specific) Phase 18A market/weather news event."""
        ev = self.events.trigger(float(self.env.now), kind=kind)
        return ev.to_dict(float(self.env.now))

    def respond_market_event(self, event_id: int | None = None, choice: str = "a") -> dict:
        """Apply a student's engineering decision (Option A or B) to a pending news event."""
        ev = self.events.get_event(event_id)
        if ev is None:
            raise ValueError("No pending news event to respond to.")
        ch = str(choice or "a").strip().lower()
        if ch not in ("a", "b"):
            raise ValueError("choice must be 'a' or 'b'.")
        now_s = float(self.env.now)
        ev.chosen = ch
        if self.events.pending_event_id == ev.id:
            self.events.pending_event_id = None

        if ev.kind == "metal_rally":
            if ch == "a":
                ev.plant_rate_mult = 1.15
                ev.plant_wear_usd_t = 0.80
                ev.resolution_note = "Ramped mill throughput +15% (+$0.80/t wear) to capture the +18% price rally."
            else:
                ev.resolution_note = "Held steady throughput with zero extra wear while banking the +18% rally."
        elif ev.kind == "metal_dip":
            if ch == "a":
                new_cut = round(self.cutoff_grade_gt * 1.20, 3)
                self.cutoff_grade_gt = new_cut
                ev.resolution_note = f"High-graded mine plan: raised cutoff grade +20% to {new_cut:.2f} {self.block_model.unit}."
            else:
                ev.resolution_note = "Kept current cutoff grade and steady mill feed through the dip."
        elif ev.kind == "fuel_spike":
            if ch == "a":
                self.dispatch_mode = "queue_aware"
                ev.fuel_mult = 1.22
                ev.resolution_note = "Enabled Queue-Aware GPS Dispatch — trimmed idle fuel surcharge from +35% to +22%."
            else:
                ev.resolution_note = "Kept current dispatch mode and absorbed the +35% diesel surcharge."
        elif ev.kind == "cloudburst":
            if ch == "a":
                self.dewatering_on = True
                self.trigger_storm_event(
                    depth_mm=ev.storm_depth_mm,
                    duration_hours=ev.storm_duration_h,
                    label=f"Cloudburst ({ev.storm_depth_mm:.0f} mm / {ev.storm_duration_h:.0f} h)",
                )
                ev.resolution_note = "Activated Pit Dewatering Surge ahead of the 85 mm / 12 h cloudburst."
            else:
                self.trigger_storm_event(
                    depth_mm=ev.storm_depth_mm,
                    duration_hours=ev.storm_duration_h,
                    label=f"Cloudburst ({ev.storm_depth_mm:.0f} mm / {ev.storm_duration_h:.0f} h)",
                )
                ev.resolution_note = "Left pump settings unchanged as the 85 mm / 12 h cloudburst arrived."
        elif ev.kind == "truck_breakdown":
            if ch == "a":
                self.event_opex_delta_usd += 35000.0
                ev.end_s = min(ev.end_s, now_s + 2.0 * 3600.0)
                ev.availability_mult = 0.85
                ev.resolution_note = "Paid $35,000 for expedited field repair — downtime cut from 12 h to 2 h."
            else:
                ev.resolution_note = "Scheduled standard workshop repair ($0 extra, 75% fleet availability for 12 h)."

        self.record_cashflow_point(force=True)
        return ev.to_dict(now_s)

    def water_balance(self) -> dict:
        tsf_pond = sum(t.pond_volume_m3 for t in self.mine_layout.tsfs.values())
        tsf_solids = sum(t.solids_t for t in self.mine_layout.tsfs.values())
        water_ponds = sum(wp.volume_m3 for wp in self.mine_layout.water_ponds.values())
        return self.water.check(
            tsf_pond,
            tsf_solids,
            self.tailings_solids_t,
            waste_dumped_t=self.waste_dumped_t,
            water_ponds_m3=water_ponds,
        )

    def water_network_state(self) -> dict:
        """Phase 13A: GoldSim-style node-link water balance schematic data with live rates & closure."""
        wb = self.water_balance()
        rates = self.last_water_rates
        eff_r, eff_e, storm_r = self.effective_climate_rates()
        now_s = float(self.env.now)
        day_of_year = (now_s / 86400.0) % 365.0
        month_idx = int((day_of_year / 365.0) * 12.0) % 12
        storm = self.active_storm
        storm_rem_h = 0.0
        storm_active = False
        if storm is not None:
            end_s = float(storm["start_s"]) + float(storm["duration_s"])
            if now_s < end_s - EPS:
                storm_active = True
                storm_rem_h = round(max(0.0, (end_s - now_s) / 3600.0), 1)

        if self.climate_profile == "steady":
            m_rain = [round(self.rainfall_mm_day, 2)] * 12
            m_evap = [round(self.evaporation_mm_day, 2)] * 12
        elif self.climate_profile == "custom" and self.custom_monthly_rain and self.custom_monthly_evap:
            m_rain = [round(v, 2) for v in self.custom_monthly_rain]
            m_evap = [round(v, 2) for v in self.custom_monthly_evap]
        else:
            spec = CLIMATE_PROFILES.get(self.climate_profile, CLIMATE_PROFILES["steady"])
            m_rain = list(spec["monthly_rain_mm_day"] or [self.rainfall_mm_day] * 12)
            m_evap = list(spec["monthly_evap_mm_day"] or [self.evaporation_mm_day] * 12)

        nodes: list[dict] = []
        pit_for_geo = self.pit or (next(iter(self.mine_layout.pits.values())) if self.mine_layout.pits else None)
        pit_id = self.active_pit_id or (min(self.mine_layout.pits) if self.mine_layout.pits else None)
        if pit_for_geo is not None:
            p_area = max(100.0, float(pit_for_geo.rect[2] * pit_for_geo.rect[3]))
            p_water = self._pit_water_share_m3(pit_for_geo)
            p_depth = p_water / p_area
            flood_lim = self._feedback_cfg("pit_flood_depth_m", 1.0)
            p_cap = flood_lim * p_area
            p_status = "crit" if p_depth >= flood_lim else ("warn" if p_depth >= flood_lim * 0.5 else "ok")
            nodes.append({
                "id": f"pit:{pit_id}",
                "kind": "pit",
                "target_id": pit_id,
                "label": f"Pit {pit_id} Sump",
                "storage_m3": round(p_water, 1),
                "capacity_m3": round(p_cap, 1),
                "fill_pct": round(min(100.0, (p_depth / max(flood_lim, EPS)) * 100.0), 1),
                "depth_m": round(p_depth, 2),
                "freeboard_m": None,
                "target_m": None,
                "setpoint_status": "on" if self.dewatering_on else "off",
                "status": p_status,
            })

        for wpid, wp in sorted(self.mine_layout.water_ponds.items()):
            pct = wp.fill_pct
            st = (
                "crit"
                if (wp.last_overflow_m3_day > 0.5 or wp.freeboard_m < wp.min_freeboard_m * 0.5)
                else ("warn" if pct >= 80.0 else "ok")
            )
            nodes.append({
                "id": f"pond:{wpid}",
                "kind": "water_pond",
                "pond_kind": wp.kind,
                "target_id": wpid,
                "label": f"{wp.label.replace(' Water ', ' ')} {wpid}",
                "storage_m3": round(wp.volume_m3, 1),
                "capacity_m3": round(wp.usable_capacity_m3, 1),
                "fill_pct": round(pct, 1),
                "depth_m": round(wp.water_depth_m, 2),
                "freeboard_m": round(wp.freeboard_m, 2),
                "overflow_m3": round(wp.overflow_m3, 1),
                "last_overflow_m3_day": round(wp.last_overflow_m3_day, 1),
                "target_m": None if wp.target_depth_m is None else round(wp.target_depth_m, 2),
                "setpoint_status": wp.setpoint_status,
                "status": st,
            })

        fb_halt = self._feedback_cfg("tsf_halt_freeboard_m", 0.5)
        fb_thr = self._feedback_cfg("tsf_throttle_freeboard_m", 2.0)
        for tid, tsf in sorted(self.mine_layout.tsfs.items()):
            cap = max(1.0, tsf.max_pond_volume_m3)
            pct = min(100.0, (tsf.pond_volume_m3 / cap) * 100.0)
            st = "crit" if tsf.freeboard_m < fb_halt else ("warn" if tsf.freeboard_m < fb_thr else "ok")
            nodes.append({
                "id": f"tsf:{tid}",
                "kind": "tsf",
                "target_id": tid,
                "label": f"TSF {tid}",
                "storage_m3": round(tsf.pond_volume_m3, 1),
                "capacity_m3": round(cap, 1),
                "fill_pct": round(pct, 1),
                "depth_m": round(tsf.pond_depth_m, 2),
                "freeboard_m": round(tsf.freeboard_m, 2),
                "target_m": None if tsf.target_freeboard_m is None else round(tsf.target_freeboard_m, 2),
                "setpoint_status": tsf.setpoint_status,
                "status": st,
            })

        for plid, pl in sorted(self.mine_layout.plants.items()):
            st = "ok" if pl.state == "running" else ("crit" if "halt" in pl.state else "warn")
            nodes.append({
                "id": f"plant:{plid}",
                "kind": "plant",
                "target_id": plid,
                "label": f"Plant {plid} ({pl.route_spec['label']})",
                "storage_m3": 0.0,
                "capacity_m3": 0.0,
                "fill_pct": 0.0,
                "depth_m": None,
                "freeboard_m": None,
                "target_m": None,
                "setpoint_status": pl.state,
                "status": st,
            })

        links: list[dict] = [
            {"id": "rain", "from": "atmosphere", "to": "site", "label": "Rainfall", "flow_m3_day": float(rates.get("rain_m3_day", 0.0)), "cumulative_m3": round(wb["rainfall_m3"], 1), "kind": "inflow"},
            {"id": "runoff", "from": "catchment", "to": "ponds", "label": "Pad Runoff", "flow_m3_day": float(rates.get("runoff_m3_day", 0.0)), "cumulative_m3": round(wb["runoff_in_m3"], 1), "kind": "inflow"},
            {"id": "gw", "from": "groundwater", "to": f"pit:{pit_id}" if pit_id else "site", "label": "Groundwater", "flow_m3_day": float(rates.get("gw_m3_day", 0.0)), "cumulative_m3": round(wb["groundwater_m3"], 1), "kind": "inflow"},
            {"id": "makeup", "from": "makeup_source", "to": "plant", "label": "Fresh Makeup", "flow_m3_day": float(rates.get("makeup_m3_day", 0.0)), "cumulative_m3": round(wb["makeup_m3"], 1), "kind": "inflow"},
            {"id": "slurry", "from": "plant", "to": "tsf", "label": "Slurry Water", "flow_m3_day": float(rates.get("slurry_m3_day", 0.0)), "cumulative_m3": round(wb["reclaim_m3"] + wb["makeup_m3"], 1), "kind": "internal"},
            {"id": "reclaim", "from": "tsf", "to": "plant", "label": "TSF Reclaim", "flow_m3_day": float(rates.get("reclaim_m3_day", 0.0)), "cumulative_m3": round(wb["reclaim_m3"], 1), "kind": "internal"},
            {"id": "dewater", "from": "pit", "to": "ponds", "label": "Pit Dewatering", "flow_m3_day": float(rates.get("pump_m3_day", 0.0)) + float(rates.get("dewater_m3_day", 0.0)), "cumulative_m3": round(wb["pump_transfer_m3"] + wb["dewater_to_tsf_m3"], 1), "kind": "internal"},
            {"id": "evap", "from": "site", "to": "atmosphere", "label": "Evaporation", "flow_m3_day": float(rates.get("evap_m3_day", 0.0)), "cumulative_m3": round(wb["evaporation_m3"], 1), "kind": "outflow"},
            {"id": "seepage", "from": "tsf", "to": "groundwater", "label": "Basal Seepage", "flow_m3_day": float(rates.get("seepage_m3_day", 0.0)), "cumulative_m3": round(wb["seepage_m3"], 1), "kind": "outflow"},
            {"id": "entrained", "from": "tsf", "to": "beach_pores", "label": "Beach Entrained", "flow_m3_day": float(rates.get("entrained_m3_day", 0.0)), "cumulative_m3": round(wb["entrained_m3"], 1), "kind": "outflow"},
            {"id": "river", "from": "site", "to": "river", "label": "River Discharge", "flow_m3_day": float(rates.get("river_m3_day", 0.0)), "cumulative_m3": round(wb["river_discharge_m3"], 1), "kind": "outflow"},
        ]

        for pipe_id, wp_pipe in sorted(self.mine_layout.water_pipes.items()):
            links.append({
                "id": f"water_pipe:{pipe_id}",
                "from": str(wp_pipe.get("source") or "site"),
                "to": str(wp_pipe.get("dest") or "site"),
                "label": f"Water Pipe {pipe_id}",
                "flow_m3_day": float(wp_pipe.get("last_flow_m3_day", 0.0)),
                "cumulative_m3": round(wb["pump_transfer_m3"], 1),
                "kind": "pipe",
            })

        for ch_id, ch in sorted(self.mine_layout.channels.items()):
            links.append({
                "id": f"channel:{ch_id}",
                "from": str(ch.get("source") or "catchment"),
                "to": str(ch.get("dest") or "ponds"),
                "label": f"{str(ch.get('kind', 'channel')).title()} Ch {ch_id}",
                "flow_m3_day": float(ch.get("last_flow_m3_day", 0.0)),
                "cumulative_m3": round(wb["channel_flow_m3"], 1),
                "kind": "channel",
            })

        return {
            "climate": {
                "profile": self.climate_profile,
                "label": CLIMATE_PROFILES.get(self.climate_profile, CLIMATE_PROFILES["steady"])["label"],
                "day_of_year": round(day_of_year, 1),
                "month_index": month_idx,
                "eff_rain_mm_day": round(eff_r, 2),
                "eff_evap_mm_day": round(eff_e, 2),
                "storm_active": storm_active,
                "storm_label": storm["label"] if storm_active and storm else None,
                "storm_remaining_h": storm_rem_h,
                "storm_mm_day": round(storm_r, 1),
                "monthly_rain": m_rain,
                "monthly_evap": m_evap,
            },
            "nodes": nodes,
            "links": links,
            "totals": {
                "inflows_m3": round(wb["inflows_m3"], 1),
                "outflows_m3": round(wb["outflows_m3"], 1),
                "storage_m3": round(wb["storage_m3"], 1),
                "diverted_runoff_m3": round(wb["diverted_runoff_m3"], 1),
                "water_balance_error_m3": wb["water_balance_error_m3"],
                "zero_discharge": self.zero_discharge,
            },
        }

    def _advance_plant(self, dt: float) -> None:
        if dt <= EPS or not self.mine_layout.plants:
            return
        for pid, plant in sorted(self.mine_layout.plants.items()):
            if not self.blueprint.is_built(f"plant:{pid}"):
                plant.state = self.blueprint.get_status(f"plant:{pid}")
                continue
            allowed_sp: list[int] | None = None
            target_tsf_id: int | None = None
            if self.require_plant_connections:
                allowed_sp = self.mine_layout.connected_stockpile_ids_for_plant(pid)
                if not allowed_sp:
                    plant.state = "needs_conveyor"
                    continue
                if plant.route_spec["generates_slurry"]:
                    target_tsf_id = self.mine_layout.connected_tsf_id_for_plant(pid)
                    if target_tsf_id is None:
                        plant.state = "needs_pipeline"
                        continue
            want_t = plant.rate_t_per_s * dt
            # Stage V4 / Phase 16c: Couple Kuz-Ram blast fragmentation to live mill throughput (1.00x at baseline 0.25 kg/t)
            base_pf = float(self.cfg.get("blasting", {}).get("powder_factor_kg_t", 0.25))
            if abs(self.powder_factor - base_pf) > 1e-6:
                kr_cur = compute_kuz_ram(self.powder_factor)["mill_throughput_mult"]
                kr_base = max(0.1, compute_kuz_ram(base_pf)["mill_throughput_mult"])
                want_t *= (kr_cur / kr_base)
            # Phase 10.4: ROM stockpile buffer hours & <4 h mill starvation turndown
            sp_candidates = (
                [self.mine_layout.dumps[sid] for sid in allowed_sp if sid in self.mine_layout.dumps]
                if allowed_sp is not None
                else [d for d in self.mine_layout.dumps.values() if d.kind == "ore"]
            )
            avail_ore_t = sum(max(0.0, float(d.placed_tonnes)) for d in sp_candidates)
            tph_rate = max(plant.throughput_tpd / 24.0, EPS)
            plant.rom_buffer_hours = avail_ore_t / tph_rate
            low_feed_h = max(0.5, self._feedback_cfg("mill_low_feed_hours", 4.0))
            low_feed = avail_ore_t > EPS and plant.rom_buffer_hours < low_feed_h - 1e-6
            if low_feed and plant.route_spec["generates_slurry"]:
                want_t *= 0.75
            # Phase 18A: Apply active event plant throughput multiplier (e.g. +15% rally ramp)
            want_t *= self.events.plant_rate_mult(float(self.env.now))

            tsf_throttled = False
            if plant.route_spec["generates_slurry"]:
                tsf_obj = (
                    self.mine_layout.tsfs.get(target_tsf_id)
                    if target_tsf_id is not None else self._primary_tsf()
                )
                if tsf_obj is not None:
                    fb = tsf_obj.freeboard_m
                    fb_halt = self._feedback_cfg("tsf_halt_freeboard_m", 0.5)
                    fb_thr = self._feedback_cfg("tsf_throttle_freeboard_m", 2.0)
                    if fb < fb_halt - EPS:
                        plant.state = "tsf_full_halt"
                        continue
                    if fb < fb_thr - EPS:
                        want_t *= 0.5
                        tsf_throttled = True
            ore_t, metals, domains = self._reclaim_ore_for_plant(want_t, allowed_ids=allowed_sp)
            ec = self.cfg.get("economics", {})
            res = plant.process_multi(
                ore_t,
                metals,
                domains,
                dt,
                iron_spec_fe_pct=self._feedback_cfg("iron_spec_fe_pct", 52.0),
                iron_price_usd_t=float(ec.get("iron_price_usd_t", 110.0)),
                iron_penalty_max=self._feedback_cfg("iron_dilution_price_penalty", 0.20),
                mismatch_frac=self._feedback_cfg("domain_mismatch_frac", 0.35),
            )
            if tsf_throttled and res["ore_t"] > EPS:
                plant.state = "tsf_freeboard_throttle"
            plant.low_feed = bool(low_feed and res["ore_t"] > EPS)
            if res["ore_t"] > EPS:
                self.ore_processed_t += res["ore_t"]
                self.gold_processed_g += metals["Au_g"]
                self.gold_recovered_g += res["gold_recovered_g"]
                self.gold_tailings_g += res["gold_tailings_g"]
                self.cu_processed_t += metals["Cu_t"]
                self.cu_recovered_t += res["cu_recovered_t"]
                self.cu_tailings_t += res["cu_tailings_t"]
                self.fe_processed_t += metals["Fe_t"]
                self.fe_recovered_t += res["fe_recovered_t"]
                self.fe_tailings_t += res["fe_tailings_t"]
                self.tailings_solids_t += res["tailings_t"]
                # Phase 18A: Strictly incremental revenue/wear deltas during active market events
                now_s = float(self.env.now)
                pm = self.events.price_mult(now_s)
                if abs(pm - 1.0) > 1e-6:
                    au_base = (res["gold_recovered_g"] / 31.1034768) * float(ec.get("gold_price_usd_oz", 2600.0))
                    cu_base = res["cu_recovered_t"] * float(ec.get("copper_price_usd_t", 9000.0))
                    fe_base = res["fe_recovered_t"] * float(ec.get("iron_price_usd_t", 110.0))
                    self.event_revenue_delta_usd += (au_base + cu_base + fe_base) * (pm - 1.0)
                wear = self.events.plant_wear_usd_t(now_s)
                if wear > EPS:
                    self.event_opex_delta_usd += res["ore_t"] * wear
                if res["tailings_t"] > EPS and res["generates_slurry"]:
                    self._on_tailings_generated(res["tailings_t"], dt, tsf_id=target_tsf_id)

    def _plant_loop(self):
        step = max(1.0, self.plant_step_s)
        while True:
            yield self.env.timeout(step)
            dt = self.env.now - self._last_plant_t
            self._last_plant_t = self.env.now
            self._advance_plant(dt)

    def set_budget(self, amount_usd: float) -> float:
        """Set total investor equity funding budget (USD)."""
        amt = float(amount_usd)
        if amt < 0.0 or not math.isfinite(amt):
            raise ValueError("Budget must be a non-negative finite number")
        self.investor_budget_usd = amt
        self.record_cashflow_point(force=True)
        return self.investor_budget_usd

    def add_investment(self, amount_usd: float) -> float:
        """Raise additional investor capital (USD) and add it to the budget."""
        amt = float(amount_usd)
        if amt <= 0.0 or not math.isfinite(amt):
            raise ValueError("Investment amount must be a positive finite number")
        self.investor_budget_usd += amt
        self.record_cashflow_point(force=True)
        return self.investor_budget_usd

    def record_cashflow_point(self, force: bool = False) -> None:
        """Append a compact cashflow time-series point when time or cash moves."""
        econ = self.economics()
        t_h = round(self.env.now / 3600.0, 2)
        min_fb = min(
            (tsf.freeboard_m for tid, tsf in self.mine_layout.tsfs.items() if self.blueprint.is_built(f"tsf:{tid}")),
            default=None,
        )
        pt = {
            "t_h": t_h,
            "cash": round(econ["cash_balance_usd"], 0),
            "rev": round(econ["revenue_usd"], 0),
            "opex": round(econ["total_cost_usd"], 0),
            "capex": round(econ["capex_usd"], 0),
            "cf": round(econ["project_cashflow_usd"], 0),
            "dug_t": round(self.dug_t, 1),
            "ore_proc_t": round(self.ore_processed_t, 1),
            "tsf_fb_m": round(min_fb, 3) if min_fb is not None else None,
        }
        if not self.cashflow_history:
            self.cashflow_history.append(pt)
            return
        last = self.cashflow_history[-1]
        if (
            not force
            and abs(t_h - last["t_h"]) < 2.0
            and abs(pt["cash"] - last["cash"]) < 25000.0
        ):
            return
        # Avoid duplicate consecutive identical points
        if (
            abs(t_h - last["t_h"]) < 1e-4
            and abs(pt["cash"] - last["cash"]) < 1.0
            and abs(pt["capex"] - last["capex"]) < 1.0
        ):
            return
        self.cashflow_history.append(pt)
        if len(self.cashflow_history) > 160:
            # Keep first point + thin middle evenly + recent tail
            self.cashflow_history = [self.cashflow_history[0]] + self.cashflow_history[2::2]

    def rehabilitate_dump(self, dump_id: int, fraction: float = 1.0) -> dict:
        """Phase 13C: Progressively rehabilitate a Waste or PAF Dump by re-spreading salvaged organic topsoil."""
        dump = self.mine_layout.dumps.get(dump_id)
        if dump is None:
            raise ValueError(f"Unknown dump id {dump_id}.")
        if not self.blueprint.is_built(f"dump:{dump_id}"):
            st = self.blueprint.get_status(f"dump:{dump_id}")
            raise ValueError(
                f"Dump {dump_id} is still '{st}' in the Blueprint. Approve the blueprint and complete "
                f"staged construction before rehabilitating."
            )
        if dump.kind not in ("waste",):
            raise ValueError("Only Waste Dumps and PAF Dumps can be rehabilitated.")
        target_frac = max(0.05, min(1.0, float(fraction)))
        if target_frac <= dump.rehab_frac + 1e-4:
            raise ValueError(f"Dump {dump_id} is already rehabilitated to {dump.rehab_frac * 100:.0f}%.")

        delta_frac = target_frac - dump.rehab_frac
        pad_area = float(dump.cells.size * self.terrain.cell_area)
        delta_area = pad_area * delta_frac
        cl = self.cfg.get("closure", {})
        unit_cost = float(cl.get("rehab_cost_usd_m2", 8.50))
        cover_m = float(cl.get("rehab_topsoil_thickness_m", 0.30))

        # Reclaim organic topsoil from any Topsoil Pile (exact mass balance!)
        want_ts_t = delta_area * cover_m * self.topsoil_density
        used_ts_t = 0.0
        for d_ts in self.mine_layout.dumps.values():
            if d_ts.kind != "topsoil" or d_ts.placed_tonnes <= EPS:
                continue
            need = max(0.0, want_ts_t - used_ts_t)
            if need <= EPS:
                break
            got_t, _ = d_ts.reclaim(need, self.topsoil_density, self.topsoil_swell)
            used_ts_t += got_t

        cost_usd = round(delta_area * unit_cost, 2)
        dump.rehab_frac = target_frac
        dump.rehab_area_m2 = round(pad_area * target_frac, 1)
        dump.rehab_topsoil_t = round(dump.rehab_topsoil_t + used_ts_t, 1)
        self.topsoil_rehab_t += used_ts_t
        self.rehab_cost_usd += cost_usd
        self.earthworks_capex_usd += cost_usd
        self.expansion_actions_count += 1
        self.record_cashflow_point(force=True)
        lc = self.lifecycle_economics()
        return {
            "dump_id": dump_id,
            "rehab_frac": round(dump.rehab_frac, 3),
            "rehab_area_m2": dump.rehab_area_m2,
            "topsoil_used_t": round(used_ts_t, 1),
            "rehab_cost_usd": cost_usd,
            "closure_bond_usd": lc["closure_bond_usd"],
            "rehab_pct": lc["rehab_pct"],
        }

    def set_shift_availability(self, availability: float) -> float:
        """Set equipment shift availability factor (0.5..1.0; e.g. 0.85 for two 12h shifts)."""
        val = float(availability)
        if not (0.5 <= val <= 1.0):
            raise ValueError("availability must be between 0.50 and 1.00.")
        self.availability_factor = val
        return val

    def lifecycle_economics(self, econ: dict | None = None) -> dict:
        """Compute Phase 13C closure bond, rehab progress, mine-life NPV (@8%), IRR & payback."""
        ec = econ if econ is not None else self.economics()
        area_cell = self.terrain.cell_area
        disturbed = 0.0
        waste_dump_area = 0.0
        rehab = 0.0
        for pid, p in self.mine_layout.pits.items():
            if self.blueprint.is_built(f"pit:{pid}"):
                disturbed += float(p.rect[2] * p.rect[3])
        for did, d in self.mine_layout.dumps.items():
            if not self.blueprint.is_built(f"dump:{did}"):
                continue
            a = float(d.cells.size * area_cell)
            disturbed += a
            if d.kind == "waste":
                waste_dump_area += a
            rehab += float(getattr(d, "rehab_area_m2", 0.0))
        for plid, pl in self.mine_layout.plants.items():
            if self.blueprint.is_built(f"plant:{plid}"):
                disturbed += float(pl.rect[2] * pl.rect[3])
        for tid, tsf in self.mine_layout.tsfs.items():
            if self.blueprint.is_built(f"tsf:{tid}"):
                disturbed += float(tsf.rect[2] * tsf.rect[3])

        rem_pit_m3 = sum(max(0.0, p.design_volume_m3 - p.removed_bank_m3) for p in self.mine_layout.pits.values())
        ore_sp_t = sum(d.placed_tonnes for d in self.mine_layout.dumps.values() if d.kind == "ore")
        plant_tpd = sum(pl.throughput_tpd for pl in self.mine_layout.plants.values())
        lc = compute_lifecycle_economics(
            self.cfg,
            econ=ec,
            sim_time_s=self.env.now,
            disturbed_area_m2=disturbed,
            rehab_area_m2=rehab,
            rehab_cost_usd=self.rehab_cost_usd,
            remaining_pit_bank_m3=rem_pit_m3,
            dug_t=self.dug_t,
            ore_stockpile_t=ore_sp_t,
            plant_tpd=plant_tpd,
        )
        lc["waste_dump_area_m2"] = round(waste_dump_area, 1)
        lc["waste_rehab_pct"] = round((min(waste_dump_area, rehab) / waste_dump_area * 100.0), 1) if waste_dump_area > EPS else 0.0
        return lc

    def economics(self) -> dict:
        """Compute live revenue, OPEX, CAPEX, cash balance, cashflow, and unit cash cost."""
        drilled_m = sum(dh.depth_m for dh in self.mine_layout.drillholes.values())
        proc_override = (
            sum(p.processing_cost_usd for p in self.mine_layout.plants.values())
            if self.mine_layout.plants
            else None
        )
        capex = compute_layout_capex(self.cfg, self.mine_layout, blueprint=self.blueprint)
        # Note: compute_layout_capex() already includes progressive WIP spend on building Stage 2-5
        # blueprint tasks via blueprint.building_and_early_works_capex_spent_usd(); never add twice!
        capex["earthworks_capex_usd"] = round(self.earthworks_capex_usd, 0)
        capex["capex_usd"] = round(capex["capex_usd"] + self.earthworks_capex_usd, 0)
        return compute_economics(
            self.cfg,
            sim_time_s=self.env.now,
            dug_t=self.dug_t,
            haul_tkm=self.haul_tkm,
            explosives_kg=self.explosives_kg,
            ore_processed_t=self.ore_processed_t,
            gold_recovered_g=self.gold_recovered_g,
            drilled_metres=drilled_m,
            cu_recovered_t=self.cu_recovered_t,
            fe_recovered_t=self.fe_recovered_t,
            processing_cost_override_usd=proc_override,
            lime_consumed_kg=getattr(self.water, "lime_consumed_kg", 0.0),
            investor_budget_usd=self.investor_budget_usd,
            capex_breakdown=capex,
            equipment_capex_usd=self.equipment_capex_usd,
            topsoil_stripped_t=self.topsoil_stripped_t,
            iron_revenue_penalty_usd=sum(p.iron_revenue_penalty_usd for p in self.mine_layout.plants.values()),
            event_revenue_delta_usd=self.event_revenue_delta_usd,
            event_opex_delta_usd=self.event_opex_delta_usd,
        )

    # --- blasting ---------------------------------------------------------
    def _notify_blast(self) -> None:
        if not self._blast_event.triggered:
            self._blast_event.succeed()
        self._blast_event = self.env.event()

    def notify_pit_changed(self) -> None:
        """Wake waiting/parked equipment after a mid-run Phase 11 pit redesign."""
        self._notify_blast()
        if self.pit is not None and not self.pit.complete:
            for t in self.trucks:
                if t.state == "parked" and not t.retire:
                    self.env.process(self._truck_cycle(t))

    def _record_blast(self, volume_m3: float) -> tuple[float, float]:
        kg = volume_m3 * self.density * self.powder_factor
        self.blasted_bank_m3 += volume_m3
        self.explosives_kg += kg
        return volume_m3, kg

    def _auto_blast(self, pit: Pit) -> float:
        vol = pit.blast(self.default_blast_bank_m3)
        if vol > 0.0:
            self._record_blast(vol)
        return vol

    def blast_pit(self, pit_id: int, volume_m3: float | None = None) -> tuple[float, float]:
        """Blast the next in-situ volume in dig order in pit_id; return (bank_m3, explosives_kg)."""
        if pit_id not in self.mine_layout.pits:
            raise ValueError(f"Unknown pit id {pit_id}")
        if not self.blueprint.is_built(f"pit:{pit_id}"):
            st = self.blueprint.get_status(f"pit:{pit_id}")
            raise ValueError(
                f"Pit {pit_id} is still '{st}' in the Blueprint. Approve the blueprint and complete "
                f"staged construction before blasting."
            )
        pit = self.mine_layout.pits[pit_id]
        target = self.default_blast_bank_m3 if volume_m3 is None else float(volume_m3)
        vol = pit.blast(target)
        if vol <= 0.0:
            return 0.0, 0.0
        vol, kg = self._record_blast(vol)
        if pit_id == self.active_pit_id:
            self._notify_blast()
        return vol, kg

    def blast_strip(
        self,
        pit_id: int,
        x: float,
        y: float,
        width: float,
        length: float,
    ) -> tuple[float, float]:
        """Blast current-bench cells inside (x, y, width, length) in pit_id."""
        if pit_id not in self.mine_layout.pits:
            raise ValueError(f"Unknown pit id {pit_id}")
        if not self.blueprint.is_built(f"pit:{pit_id}"):
            st = self.blueprint.get_status(f"pit:{pit_id}")
            raise ValueError(
                f"Pit {pit_id} is still '{st}' in the Blueprint. Approve the blueprint and complete "
                f"staged construction before blasting."
            )
        pit = self.mine_layout.pits[pit_id]
        vol = pit.blast_rect(x, y, width, length)
        if vol <= 0.0:
            return 0.0, 0.0
        vol, kg = self._record_blast(vol)
        if pit_id == self.active_pit_id:
            self._notify_blast()
        return vol, kg

    def set_auto_blast(self, on: bool) -> bool:
        self.auto_blast = bool(on)
        if self.auto_blast:
            self._notify_blast()
        return self.auto_blast

    # --- pre-strip earthworks (topsoil & free-dig overburden) -------------
    @property
    def topsoil_on_trucks_t(self) -> float:
        """Total stripped topsoil currently in transit (on dozer blades + windrow + loader bucket + haul trucks)."""
        if not self.topsoil_ops:
            return 0.0
        ops = self.topsoil_ops
        on_dozers = sum(d.blade_t for d in ops.get("dozers", []))
        in_windrow = float(ops.get("windrow_t", 0.0))
        on_loader = float(ops.get("loader_bucket_t", 0.0))
        on_trucks = sum(tr.payload_t for tr in ops.get("trucks", []))
        return float(on_dozers + in_windrow + on_loader + on_trucks)

    def _resolve_topsoil_route(
        self, pit_id: int, topsoil_id: int | None = None, *, allow_active_flush: bool = False
    ) -> tuple[Pit, int, Route]:
        if pit_id not in self.mine_layout.pits:
            raise ValueError(f"Unknown pit id {pit_id}")
        if not self.blueprint.is_built(f"pit:{pit_id}"):
            st = self.blueprint.get_status(f"pit:{pit_id}")
            raise ValueError(
                f"Pit {pit_id} is still '{st}' in the Blueprint. Approve the blueprint and complete "
                f"staged construction before stripping topsoil."
            )
        pit = self.mine_layout.pits[pit_id]
        has_active_flush = bool(
            allow_active_flush
            and self.topsoil_ops
            and self.topsoil_ops.get("pit_id") == pit_id
            and self.topsoil_ops.get("active")
        )
        if pit.topsoil_stripped and not has_active_flush:
            raise ValueError(f"Topsoil has already been stripped from pit {pit_id}")
        if (pit.removed_bank_m3 > EPS or pit.blasted_bank_m3 > EPS) and not has_active_flush:
            raise ValueError(
                f"Cannot strip topsoil from pit {pit_id} after rock blasting or excavation has begun"
            )

        topsoil_piles = [
            (did, d) for did, d in self.mine_layout.dumps.items() if d.kind == "topsoil"
        ]
        if not topsoil_piles:
            raise ValueError(
                f"No Topsoil Stockpile exists yet. Build a Topsoil Pile and connect it to pit {pit_id} "
                f"with a Haul Road before stripping topsoil."
            )

        chosen_id: int | None = None
        chosen_route: Route | None = None
        if topsoil_id is not None:
            if topsoil_id not in self.mine_layout.dumps:
                raise ValueError(f"Unknown topsoil stockpile id {topsoil_id}")
            cand = self.mine_layout.dumps[topsoil_id]
            if cand.kind != "topsoil":
                raise ValueError(f"Dump {topsoil_id} is not a Topsoil Stockpile")
            route = self.mine_layout.route_between(pit_id, topsoil_id)
            if route is None:
                raise ValueError(
                    f"No Haul Road connects pit {pit_id} to Topsoil Stockpile {topsoil_id}. "
                    f"Build a connecting haul road first so topsoil can be hauled to the pile."
                )
            chosen_id, chosen_route = topsoil_id, route
        else:
            best_len = math.inf
            for did, _ in topsoil_piles:
                r = self.mine_layout.route_between(pit_id, did)
                if r is not None and r.length < best_len:
                    best_len = r.length
                    chosen_id, chosen_route = did, r
            if chosen_id is None or chosen_route is None:
                raise ValueError(
                    f"No Haul Road connects pit {pit_id} to any Topsoil Stockpile. "
                    f"Draw a haul road from pit {pit_id} to your Topsoil Pile first."
                )
        if chosen_id is not None and not self.blueprint.is_built(f"dump:{chosen_id}"):
            st = self.blueprint.get_status(f"dump:{chosen_id}")
            raise ValueError(
                f"Topsoil Stockpile {chosen_id} is still '{st}' in the Blueprint. "
                f"Complete staged construction before stripping topsoil."
            )
        return pit, chosen_id, chosen_route

    def strip_topsoil(self, pit_id: int, topsoil_id: int | None = None) -> dict:
        """Strip organic topsoil from pit_id immediately and place it on a road-connected Topsoil Stockpile."""
        pit, chosen_id, chosen_route = self._resolve_topsoil_route(
            pit_id, topsoil_id, allow_active_flush=True
        )
        bank_m3 = 0.0 if pit.topsoil_stripped else pit.strip_topsoil(self.topsoil_depth_m)
        tonnes = bank_m3 * self.topsoil_density
        loose_m3 = bank_m3 * self.topsoil_swell
        pile = self.mine_layout.dumps[chosen_id]
        if bank_m3 > EPS:
            pile.place(loose_m3, tonnes=tonnes)
        # Flush any in-transit topsoil (dozers + windrow + loader + trucks) if progressive stripping was active
        if self.topsoil_ops and self.topsoil_ops.get("pit_id") == pit_id:
            ops = self.topsoil_ops
            flush_m3 = float(ops.get("windrow_m3", 0.0)) + float(ops.get("loader_bucket_m3", 0.0))
            flush_t = float(ops.get("windrow_t", 0.0)) + float(ops.get("loader_bucket_t", 0.0))
            ops["windrow_m3"] = 0.0
            ops["windrow_t"] = 0.0
            ops["loader_bucket_m3"] = 0.0
            ops["loader_bucket_t"] = 0.0
            for dz in ops.get("dozers", []):
                flush_m3 += dz.blade_m3
                flush_t += dz.blade_t
                dz.blade_m3 = 0.0
                dz.blade_t = 0.0
                dz.state = "done"
            for tr in ops.get("trucks", []):
                if tr.payload_t > EPS:
                    flush_m3 += tr.bank_m3
                    flush_t += tr.payload_t
                    tr.payload_t = 0.0
                    tr.bank_m3 = 0.0
                tr.set("done", self.env.now)
            if flush_t > EPS:
                pile.place(flush_m3 * self.topsoil_swell, tonnes=flush_t)
            ops["active"] = False
            ev = ops.get("windrow_event")
            if ev is not None and not ev.triggered:
                ev.succeed()
        self.topsoil_stripped_m3 += bank_m3
        self.topsoil_stripped_t += tonnes
        self.haul_tkm += tonnes * (chosen_route.length / 1000.0)
        self.record_cashflow_point(force=True)
        return {
            "pit_id": pit_id,
            "topsoil_id": chosen_id,
            "bank_m3": round(bank_m3, 1),
            "loose_m3": round(loose_m3, 1),
            "tonnes": round(tonnes, 1),
            "road_m": round(chosen_route.length, 1),
            "explosives_kg": 0.0,
        }

    def _build_topsoil_ops(
        self,
        pit_id: int,
        chosen_id: int,
        chosen_route: Route,
        lane_info: dict,
        *,
        windrow_m3: float = 0.0,
        windrow_t: float = 0.0,
        dozers_done: bool = False,
        started_t: float | None = None,
    ) -> dict:
        target_m3 = float(lane_info["target_m3"])
        target_t = target_m3 * self.topsoil_density
        windrow_xy = lane_info["windrow_xy"]
        push_ux, push_uy = lane_info["push_dir"]
        lat_ux, lat_uy = -push_uy, push_ux  # perpendicular to push direction

        # Position truck loading bay cleanly separated from the windrow so loader runs a realistic zero-clip V-pattern
        rx, ry = chosen_route.start
        spot_xy = (rx + push_ux * 1.0 - lat_ux * 3.8, ry + push_uy * 1.0 - lat_uy * 3.8)
        loader_home = (
            0.5 * (windrow_xy[0] + spot_xy[0]) - push_ux * 1.8,
            0.5 * (windrow_xy[1] + spot_xy[1]) + lat_uy * 3.4,
        )
        # Loader dump spot sits cleanly 7.0 m beside the truck's bed (zero cab/bed overlap!)
        loader_dump_xy = (
            spot_xy[0] + lat_ux * 7.0 - push_ux * 1.2,
            spot_xy[1] + lat_uy * 7.0 - push_uy * 1.2,
        )
        # Loader scoop spot stops 4.5 m in front of the windrow center, facing directly into the pile
        loader_scoop_xy = (
            windrow_xy[0] + push_ux * 4.5,
            windrow_xy[1] + push_uy * 4.5,
        )

        tc = self.topsoil_crew_cfg
        n_dozers = max(1, int(tc.get("dozer_count", 2)))
        n_trucks = max(1, int(tc.get("truck_count", 2)))
        dozers = [
            TopsoilDozer(
                id=i + 1,
                state="done" if dozers_done else "idle",
                p0=windrow_xy,
                p1=windrow_xy,
                t0=float(self.env.now),
                t1=float(self.env.now),
                heading=math.atan2(push_uy, push_ux),
            )
            for i in range(n_dozers)
        ]
        trucks = [TopsoilTruck(id=i + 1) for i in range(n_trucks)]
        ops = {
            "active": True,
            "pit_id": pit_id,
            "topsoil_id": chosen_id,
            "route": chosen_route,
            "lanes": lane_info["lanes"],
            "push_dir": (push_ux, push_uy),
            "side": lane_info["side"],
            "windrow_xy": windrow_xy,
            "spot_xy": spot_xy,
            "loader_home": loader_home,
            "loader_scoop_xy": loader_scoop_xy,
            "loader_dump_xy": loader_dump_xy,
            "windrow_m3": float(windrow_m3),
            "windrow_t": float(windrow_t),
            "windrow_event": self.env.event(),
            "dozers": dozers,
            "dozers_done": bool(dozers_done),
            "loader_res": simpy.Resource(self.env, capacity=1),
            "loader_state": "idle",  # idle | approach_pile | scoop | carry_to_truck | dump_truck | return_pile | done
            "loader_p0": loader_home,
            "loader_p1": loader_home,
            "loader_t0": float(self.env.now),
            "loader_t1": float(self.env.now),
            "loader_heading": math.atan2(windrow_xy[1] - loader_home[1], windrow_xy[0] - loader_home[0]),
            "loader_bucket_m3": 0.0,
            "loader_bucket_t": 0.0,
            "loader_truck_id": None,
            "trucks": trucks,
            "target_m3": target_m3,
            "target_t": target_t,
            "started_t": float(self.env.now if started_t is None else started_t),
        }
        self.topsoil_ops = ops
        if not dozers_done:
            for dz in dozers:
                self.env.process(self._topsoil_dozer_cycle(dz, ops))
        for tr in trucks:
            self.env.process(self._topsoil_truck_cycle(tr, ops))
        return ops

    def start_topsoil_stripping(self, pit_id: int, topsoil_id: int | None = None) -> dict:
        """Start progressive 3-stage SimPy topsoil stripping:
        Bulldozers (systematic line-by-line lanes) -> Windrow Pile -> Wheel Loader V-cycle ->
        Haul Trucks -> Strategic row layering inside Topsoil Pile."""
        if self.topsoil_ops and self.topsoil_ops.get("active"):
            raise ValueError("Topsoil stripping is already running — watch the dozers, loader, and trucks work or use Speed/Skip.")
        pit, chosen_id, chosen_route = self._resolve_topsoil_route(pit_id, topsoil_id)
        lane_info = pit.init_topsoil_lanes(chosen_route.start, self.topsoil_depth_m, lane_width_m=6.0)
        ops = self._build_topsoil_ops(pit_id, chosen_id, chosen_route, lane_info)
        return {
            "pit_id": pit_id,
            "topsoil_id": chosen_id,
            "target_bank_m3": round(float(ops["target_m3"]), 1),
            "target_tonnes": round(float(ops["target_t"]), 1),
            "road_m": round(chosen_route.length, 1),
            "dozers": len(ops["dozers"]),
            "trucks": len(ops["trucks"]),
            "lanes": len(ops["lanes"]),
            "explosives_kg": 0.0,
            "simulated": True,
        }

    def resume_topsoil_stripping(
        self,
        pit_id: int,
        topsoil_id: int,
        *,
        windrow_m3: float = 0.0,
        windrow_t: float = 0.0,
        lanes_cleared_to: list[float] | None = None,
        lanes_done: list[bool] | None = None,
        started_t: float | None = None,
    ) -> dict | None:
        """Restore an active progressive topsoil stripping operation losslessly after save/load."""
        if pit_id not in self.mine_layout.pits or topsoil_id not in self.mine_layout.dumps:
            return None
        pit = self.mine_layout.pits[pit_id]
        chosen_route = self.mine_layout.route_between(pit_id, topsoil_id)
        if chosen_route is None:
            # Fallback: deposit any in-transit topsoil directly so zero mass is ever lost
            if windrow_t > EPS:
                self.mine_layout.dumps[topsoil_id].place(
                    float(windrow_m3) * self.topsoil_swell, tonnes=float(windrow_t)
                )
            return None
        lane_info = pit.init_topsoil_lanes(
            chosen_route.start,
            self.topsoil_depth_m,
            lane_width_m=6.0,
            preserve_done=True,
            allow_completed=True,
        )
        lanes = lane_info["lanes"]
        for idx_l, ln in enumerate(lanes):
            if lanes_cleared_to is not None and idx_l < len(lanes_cleared_to):
                ln["cleared_to"] = float(lanes_cleared_to[idx_l])
            if pit.topsoil_stripped:
                ln["done"] = True
            elif lanes_done is not None and idx_l < len(lanes_done):
                ln["done"] = bool(lanes_done[idx_l])
            elif all(int(c) in pit.topsoil_cell_done for c in ln["cells"]):
                ln["done"] = True
        dozers_done = bool(pit.topsoil_stripped or all(ln["done"] for ln in lanes))
        if dozers_done and float(windrow_t) <= EPS:
            return None
        return self._build_topsoil_ops(
            pit_id,
            topsoil_id,
            chosen_route,
            lane_info,
            windrow_m3=float(windrow_m3),
            windrow_t=float(windrow_t),
            dozers_done=dozers_done,
            started_t=started_t,
        )

    def _wake_topsoil_loader(self, ops: dict) -> None:
        ev = ops.get("windrow_event")
        if ev is not None and not ev.triggered:
            ops["windrow_event"] = self.env.event()
            ev.succeed()

    def _topsoil_dozer_cycle(self, dz: TopsoilDozer, ops: dict):
        """Each bulldozer claims lanes systematically and slot-dozes in ~28 m strokes from near to far,
        cutting cells live under its blade and depositing pushed soil into the collection windrow."""
        env = self.env
        pit = self.mine_layout.pits[ops["pit_id"]]
        wx, wy = ops["windrow_xy"]
        push_ux, push_uy = ops["push_dir"]
        push_hdg = math.atan2(push_uy, push_ux)
        back_hdg = math.atan2(-push_uy, -push_ux)
        v_push = 1.65    # ~6 km/h steady dozing push speed
        v_travel = 3.2   # ~11.5 km/h unloaded positioning / reverse
        stroke_len = 28.0
        sub_step_m = 4.0

        cur_xy = dz.p1
        while ops["active"]:
            # Claim next unclaimed unstripped lane systematically
            lane = next((ln for ln in ops["lanes"] if not ln["claimed"] and not ln["done"]), None)
            if lane is None:
                break
            lane["claimed"] = True
            dz.lane_id = lane["id"]

            col_x, col_y = lane["collection_xy"]
            lane_len = float(lane["length_m"])
            cleared = float(lane["cleared_to"])

            while ops["active"] and cleared < lane_len - EPS:
                seg_end = min(lane_len, cleared + stroke_len)
                # Point at the far end of this push stroke (recall push_dir points FROM far -> collection)
                start_pt = (col_x - push_ux * max(0.0, seg_end - 11.0), col_y - push_uy * max(0.0, seg_end - 11.0))
                dist_tr = math.hypot(start_pt[0] - cur_xy[0], start_pt[1] - cur_xy[1])
                if dist_tr > 0.5:
                    dur = max(1.5, dist_tr / v_travel)
                    dz.move("travel", cur_xy, start_pt, env.now, dur, heading=math.atan2(start_pt[1] - cur_xy[1], start_pt[0] - cur_xy[0]))
                    yield env.timeout(dur)
                    cur_xy = start_pt
                if not ops["active"]:
                    break

                # Push forward systematically toward collection edge, stripping cells right under the blade!
                d_cur = seg_end
                while ops["active"] and d_cur > 0.0:
                    d_next = max(0.0, d_cur - sub_step_m)
                    p_next = (col_x - push_ux * max(0.0, d_next - 11.0), col_y - push_uy * max(0.0, d_next - 11.0))
                    seg_d = max(0.5, math.hypot(p_next[0] - cur_xy[0], p_next[1] - cur_xy[1]))
                    dur_p = max(0.8, seg_d / v_push)
                    dz.move("push", cur_xy, p_next, env.now, dur_p, heading=push_hdg)
                    yield env.timeout(dur_p)
                    # Cut the exact terrain band the blade just swept over!
                    got_m3 = pit.strip_topsoil_lane_band(lane, d_next, d_cur)
                    if got_m3 > EPS:
                        got_t = got_m3 * self.topsoil_density
                        dz.blade_m3 += got_m3
                        dz.blade_t += got_t
                        self.topsoil_stripped_m3 += got_m3
                        self.topsoil_stripped_t += got_t
                    cur_xy = p_next
                    d_cur = d_next

                # Push the full blade load across to the Windrow Pile and deposit it!
                if ops["active"]:
                    d_to_w = math.hypot(wx - cur_xy[0], wy - cur_xy[1])
                    if d_to_w > 1.0:
                        dur_w = max(1.2, d_to_w / v_push)
                        dz.move("deposit", cur_xy, (wx, wy), env.now, dur_w, heading=math.atan2(wy - cur_xy[1], wx - cur_xy[0]))
                        yield env.timeout(dur_w)
                        cur_xy = (wx, wy)
                    if dz.blade_t > EPS:
                        ops["windrow_m3"] += dz.blade_m3
                        ops["windrow_t"] += dz.blade_t
                        dz.blade_m3 = 0.0
                        dz.blade_t = 0.0
                        self._wake_topsoil_loader(ops)

                cleared = seg_end
                lane["cleared_to"] = cleared

            # Ensure any tiny trailing edge cells in the lane are finished
            rem_m3 = pit.strip_topsoil_lane_band(lane, 0.0, lane_len + 2.0)
            if rem_m3 > EPS:
                rem_t = rem_m3 * self.topsoil_density
                self.topsoil_stripped_m3 += rem_m3
                self.topsoil_stripped_t += rem_t
                ops["windrow_m3"] += rem_m3
                ops["windrow_t"] += rem_t
                self._wake_topsoil_loader(ops)
            lane["done"] = True

        dz.move("done", cur_xy, cur_xy, env.now, 0.0, heading=back_hdg)
        if all(d.state == "done" for d in ops["dozers"]):
            ops["dozers_done"] = True
            self._wake_topsoil_loader(ops)

    def _set_loader_move(self, ops: dict, state: str, p0: tuple[float, float], p1: tuple[float, float], duration: float, heading: float) -> None:
        ops["loader_state"] = state
        ops["loader_p0"] = (float(p0[0]), float(p0[1]))
        ops["loader_p1"] = (float(p1[0]), float(p1[1]))
        ops["loader_t0"] = float(self.env.now)
        ops["loader_t1"] = float(self.env.now + duration)
        ops["loader_heading"] = float(heading)

    def _topsoil_truck_cycle(self, tr: TopsoilTruck, ops: dict):
        """Topsoil haul truck: queue -> V-pattern wheel-loader loading from windrow ->
        haul out road -> drive INSIDE Topsoil Pile to strategic layering cell -> dump -> return."""
        env = self.env
        tc = self.topsoil_crew_cfg
        payload_t = float(tc.get("truck_payload_t", 40.0))
        bucket_t = float(tc.get("loader_bucket_t", 10.0))
        pass_s = float(tc.get("loader_pass_time_s", 18.0))
        dump_s = float(tc.get("dump_time_s", 35.0))
        v_load = kmh_to_ms(float(tc.get("speed_loaded_kmh", 18.0)))
        v_empty = kmh_to_ms(float(tc.get("speed_empty_kmh", 28.0)))
        bucket_m3 = bucket_t / max(self.topsoil_density, EPS)

        pile = self.mine_layout.dumps[ops["topsoil_id"]]
        route: Route = ops["route"]
        loader_res: simpy.Resource = ops["loader_res"]
        wx, wy = ops["windrow_xy"]
        sx, sy = ops["spot_xy"]
        ld_home = ops["loader_home"]
        ld_scoop = ops["loader_scoop_xy"]
        ld_dump = ops["loader_dump_xy"]
        hdg_to_pile = math.atan2(wy - ld_scoop[1], wx - ld_scoop[0])
        hdg_to_truck = math.atan2(sy - ld_dump[1], sx - ld_dump[0])

        while ops["active"]:
            if ops["dozers_done"] and ops["windrow_t"] <= EPS:
                break
            tr.set("queue", env.now)
            with loader_res.request() as req:
                yield req
                if not ops["active"] or (ops["dozers_done"] and ops["windrow_t"] <= EPS):
                    break

                tr.set("load", env.now, max(1, int(round(payload_t / max(bucket_t, EPS)))) * pass_s)
                ops["loader_truck_id"] = tr.id

                while ops["active"] and tr.payload_t < payload_t - 0.5 * bucket_t:
                    # Wait for bulldozers to push fresh soil into the Windrow Pile
                    while ops["active"] and ops["windrow_t"] <= EPS and not ops["dozers_done"]:
                        self._set_loader_move(ops, "idle", ld_home, ld_home, 0.0, hdg_to_pile)
                        yield ops["windrow_event"]
                    if not ops["active"] or ops["windrow_t"] <= EPS:
                        break

                    # V-Cycle 1: Approach Windrow Pile & scoop dark organic topsoil!
                    t_app = pass_s * 0.28
                    self._set_loader_move(ops, "approach_pile", ld_home, ld_scoop, t_app, hdg_to_pile)
                    yield env.timeout(t_app)
                    if not ops["active"]:
                        break

                    take_m3 = min(bucket_m3, ops["windrow_m3"])
                    take_t = min(take_m3 * self.topsoil_density, ops["windrow_t"])
                    ops["windrow_m3"] = max(0.0, ops["windrow_m3"] - take_m3)
                    ops["windrow_t"] = max(0.0, ops["windrow_t"] - take_t)
                    ops["loader_bucket_m3"] = take_m3
                    ops["loader_bucket_t"] = take_t

                    t_sc = pass_s * 0.20
                    self._set_loader_move(ops, "scoop", ld_scoop, ld_scoop, t_sc, hdg_to_pile)
                    yield env.timeout(t_sc)

                    # V-Cycle 2: Back out & carry raised full bucket to truck's side bed!
                    t_car = pass_s * 0.26
                    self._set_loader_move(ops, "carry_to_truck", ld_scoop, ld_dump, t_car, hdg_to_truck)
                    yield env.timeout(t_car)

                    # V-Cycle 3: Tilt bucket & pour dark organic soil into the truck bed!
                    t_dmp = pass_s * 0.16
                    self._set_loader_move(ops, "dump_truck", ld_dump, ld_dump, t_dmp, hdg_to_truck)
                    yield env.timeout(t_dmp)
                    tr.bank_m3 += ops["loader_bucket_m3"]
                    tr.payload_t += ops["loader_bucket_t"]
                    ops["loader_bucket_m3"] = 0.0
                    ops["loader_bucket_t"] = 0.0

                    # V-Cycle 4: Return to home staging point
                    t_ret = pass_s * 0.10
                    self._set_loader_move(ops, "return_pile", ld_dump, ld_home, t_ret, hdg_to_pile)
                    yield env.timeout(t_ret)
                    tr.t1 = env.now + pass_s

                ops["loader_truck_id"] = None
                self._set_loader_move(ops, "idle", ld_home, ld_home, 0.0, hdg_to_pile)

            if tr.payload_t <= EPS:
                if ops["dozers_done"] and ops["windrow_t"] <= EPS:
                    break
                continue

            # Assign strategic layering dump coordinate INSIDE Topsoil Pile (row-by-row back-to-front!)
            dx_p, dy_p = pile.current_place_xy()
            # Keep concurrent dumping trucks laterally separated inside the pad
            for other in ops["trucks"]:
                if other is not tr and other.dump_xy is not None and other.state in ("haul", "dump"):
                    if math.hypot(other.dump_xy[0] - dx_p, other.dump_xy[1] - dy_p) < 7.0:
                        px0, py0, pw0, pl0 = pile.rect
                        dy_p = min(max(dy_p + (8.0 if tr.id % 2 == 0 else -8.0), py0 + 5.0), py0 + pl0 - 5.0)
            tr.dump_xy = (dx_p, dy_p)

            in_pit_dist = math.hypot(sx - route.start[0], sy - route.start[1])
            in_pad_dist = math.hypot(dx_p - route.end[0], dy_p - route.end[1])
            total_dist = in_pit_dist + route.length + in_pad_dist
            haul_s = max(14.0, total_dist / max(v_load, 0.5))
            tr.set("haul", env.now, haul_s)
            yield env.timeout(haul_s)

            # Tip dark organic topsoil right onto the active layering row inside Topsoil Pile!
            tr.set("dump", env.now, dump_s)
            yield env.timeout(dump_s)
            if tr.payload_t > EPS:
                pile.place(tr.bank_m3 * self.topsoil_swell, tonnes=tr.payload_t)
                self.haul_tkm += tr.payload_t * (total_dist / 1000.0)
                tr.loads += 1
                tr.payload_t = 0.0
                tr.bank_m3 = 0.0

            if not ops["active"] or (ops["dozers_done"] and ops["windrow_t"] <= EPS):
                tr.dump_xy = None
                break

            ret_s = max(10.0, total_dist / max(v_empty, 0.5))
            tr.set("return", env.now, ret_s)
            yield env.timeout(ret_s)
            tr.dump_xy = None

        tr.set("done", env.now)
        if ops["dozers_done"] and all(t.state == "done" for t in ops["trucks"]):
            ops["active"] = False
            ops["loader_state"] = "done"
            self.record_cashflow_point(force=True)

    def strip_overburden(self, pit_id: int, dump_id: int | None = None) -> dict:
        """Release Bench 1 unconsolidated overburden for free-digging (zero explosives).

        Requires topsoil to be stripped first and a Haul Road connecting pit_id to a Waste Dump.
        """
        if pit_id not in self.mine_layout.pits:
            raise ValueError(f"Unknown pit id {pit_id}")
        if not self.blueprint.is_built(f"pit:{pit_id}"):
            st = self.blueprint.get_status(f"pit:{pit_id}")
            raise ValueError(
                f"Pit {pit_id} is still '{st}' in the Blueprint. Approve the blueprint and complete "
                f"staged construction before releasing overburden."
            )
        pit = self.mine_layout.pits[pit_id]
        if not pit.topsoil_stripped:
            raise ValueError(
                f"Pit {pit_id} still has {self.topsoil_depth_m:g} m of organic topsoil. "
                f"Strip topsoil to a road-connected Topsoil Stockpile first before removing overburden."
            )
        if pit.bench > 0:
            raise ValueError(f"Pit {pit_id} has already passed the overburden bench (Bench 1)")

        waste_dumps = [
            (did, d)
            for did, d in self.mine_layout.dumps.items()
            if d.kind == "waste" and d.waste_class == "naf"
        ]
        if not waste_dumps:
            raise ValueError(
                f"No NAF Waste Dump exists yet. Build a Waste Dump and connect it to pit {pit_id} "
                f"with a Haul Road before stripping overburden."
            )

        chosen_id: int | None = None
        chosen_route: Route | None = None
        if dump_id is not None:
            if dump_id not in self.mine_layout.dumps:
                raise ValueError(f"Unknown dump id {dump_id}")
            cand = self.mine_layout.dumps[dump_id]
            if cand.kind != "waste":
                raise ValueError(f"Dump {dump_id} is not a waste dump")
            r = self.mine_layout.route_between(pit_id, dump_id)
            if r is None:
                raise ValueError(
                    f"No Haul Road connects pit {pit_id} to Waste Dump {dump_id}. "
                    f"Connect pit {pit_id} to Waste Dump {dump_id} first."
                )
            chosen_id, chosen_route = dump_id, r
        else:
            best_len = math.inf
            for did, _ in waste_dumps:
                r = self.mine_layout.route_between(pit_id, did)
                if r is not None and r.length < best_len:
                    best_len = r.length
                    chosen_id, chosen_route = did, r
            if chosen_id is None or chosen_route is None:
                raise ValueError(
                    f"No Haul Road connects pit {pit_id} to any Waste Dump. "
                    f"Draw a haul road from pit {pit_id} to your Waste Dump first."
                )

        bank_m3 = pit.mark_overburden_free_dig()
        self.free_dig_bank_m3 += bank_m3
        if pit_id == self.active_pit_id:
            self._notify_blast()
        return {
            "pit_id": pit_id,
            "dump_id": chosen_id,
            "bank_m3": round(bank_m3, 1),
            "tonnes": round(bank_m3 * self.density, 1),
            "road_m": round(chosen_route.length, 1),
            "explosives_kg": 0.0,
        }

    # --- exploration drilling ---------------------------------------------
    def drill_hole(self, x: float, y: float, depth_m: float | None = None) -> Drillhole:
        """Drill a vertical exploration hole at (x, y) and record its downhole assays."""
        d = self.default_drill_depth_m if depth_m is None else float(depth_m)
        if d <= 0.0 or d > self.max_drill_depth_m + EPS:
            raise ValueError(f"Drill depth must be between 0 and {self.max_drill_depth_m:g} m")
        collar_z = self.terrain.height_at(float(x), float(y))
        intervals = self.block_model.sample_drillhole(
            x, y, d, interval_m=self.drill_interval_m, collar_z=collar_z
        )
        dh = self.mine_layout.add_drillhole(
            x, y, collar_z, d, intervals,
            primary_element=self.block_model.primary_element,
            unit=self.block_model.unit,
        )
        self.record_cashflow_point(force=True)
        return dh

    def _dig_bucket_geology(
        self, pit: Pit, want_m3: float
    ) -> tuple[float, dict[str, float], dict[str, float], float]:
        got, metals, domains, paf_t = pit.dig_with_geology(
            want_m3, self.block_model, self.density, blasted_only=True
        )
        while want_m3 - got > EPS and not pit.complete and self.auto_blast:
            if self._auto_blast(pit) <= EPS:
                break
            more, more_m, more_d, more_paf = pit.dig_with_geology(
                want_m3 - got, self.block_model, self.density, blasted_only=True
            )
            if more <= EPS:
                break
            got += more
            for k in metals:
                metals[k] += more_m[k]
            for k in domains:
                domains[k] += more_d[k]
            paf_t += more_paf
        return got, metals, domains, paf_t

    def _dig_bucket_m3_and_gold(self, pit: Pit, want_m3: float) -> tuple[float, float]:
        got, metals, _, _ = self._dig_bucket_geology(pit, want_m3)
        return got, metals["Au_g"]

    def _dig_bucket_m3(self, pit: Pit, want_m3: float) -> float:
        got, _ = self._dig_bucket_m3_and_gold(pit, want_m3)
        return got

    # --- fleet & capital improvements -------------------------------------
    def _sync_excavator_state(self) -> None:
        states = [s["state"] for s in self._excavator_slots]
        if "loading" in states:
            self.excavator_state = "loading"
        elif "waiting_for_blast" in states:
            self.excavator_state = "waiting_for_blast"
        elif "waiting" in states:
            self.excavator_state = "waiting"
        else:
            self.excavator_state = "idle"

    def _rebuild_excavator_pool(self, count: int) -> None:
        n = max(1, min(6, int(count)))
        self.excavator_count = n
        self._excavator_pool = simpy.Store(self.env)
        self._excavator_slots = []
        for idx in range(n):
            self._excavator_pool.put(idx)
            self._excavator_slots.append({"id": idx + 1, "state": "idle", "busy_s": 0.0, "truck_id": None})
        self._sync_excavator_state()

    def add_excavator(self) -> int:
        if self.excavator_count >= 6:
            raise ValueError("Maximum fleet of 6 excavators reached")
        idx = self.excavator_count
        self.excavator_count += 1
        self._excavator_slots.append({"id": idx + 1, "state": "idle", "busy_s": 0.0, "truck_id": None})
        self._excavator_pool.put(idx)
        return self.excavator_count

    def apply_bucket_upgrade_level(self, level: int) -> None:
        lvl = max(0, min(3, int(level)))
        self.bucket_upgrade_level = lvl
        self.bucket_t = self.base_bucket_t * (1.0 + 0.25 * lvl)
        self.pass_time_s = self.base_pass_time_s * (0.90 ** lvl)

    def buy_excavator(self, count: int = 1) -> dict:
        n = int(count)
        if n < 1 or n > 5:
            raise ValueError("Count must be between 1 and 5")
        if self.excavator_count + n > 6:
            raise ValueError(f"Cannot exceed 6 excavators (currently {self.excavator_count})")
        unit_cost = float(self.cfg.get("economics", {}).get("excavator_capex_usd", 2500000.0))
        cost = unit_cost * n
        cash = self.economics()["cash_balance_usd"]
        if cash < cost - EPS:
            raise ValueError(
                f"Insufficient cash (${cash:,.0f} available, need ${cost:,.0f} for {n} excavator(s)). "
                f"Raise investor funding (+$5M) or wait for metal revenue."
            )
        for _ in range(n):
            self.add_excavator()
        self.equipment_capex_usd += cost
        self.record_cashflow_point(force=True)
        return {
            "kind": "excavator",
            "count": n,
            "capex_usd": round(cost, 2),
            "excavators": self.excavator_count,
            "cash_balance_usd": self.economics()["cash_balance_usd"],
        }

    def buy_truck(self, count: int = 1) -> dict:
        n = int(count)
        if n < 1 or n > 20:
            raise ValueError("Count must be between 1 and 20")
        if not self.ready:
            raise ValueError("Assign your excavator to a pit and waste dump before purchasing extra haul trucks")
        if self.active_trucks + n > 50:
            raise ValueError(f"Cannot exceed 50 haul trucks (currently {self.active_trucks})")
        unit_cost = float(self.cfg.get("economics", {}).get("truck_capex_usd", 1200000.0))
        cost = unit_cost * n
        cash = self.economics()["cash_balance_usd"]
        if cash < cost - EPS:
            raise ValueError(
                f"Insufficient cash (${cash:,.0f} available, need ${cost:,.0f} for {n} haul truck(s)). "
                f"Raise investor funding (+$5M) or wait for metal revenue."
            )
        for _ in range(n):
            self.add_truck()
        self.equipment_capex_usd += cost
        self.record_cashflow_point(force=True)
        return {
            "kind": "truck",
            "count": n,
            "capex_usd": round(cost, 2),
            "trucks": self.active_trucks,
            "cash_balance_usd": self.economics()["cash_balance_usd"],
        }

    def buy_bucket_upgrade(self) -> dict:
        if self.bucket_upgrade_level >= 3:
            raise ValueError("Excavator hydraulics & bucket are already at maximum upgrade level (Tier 3)")
        cost = float(self.cfg.get("economics", {}).get("bucket_upgrade_capex_usd", 600000.0))
        cash = self.economics()["cash_balance_usd"]
        if cash < cost - EPS:
            raise ValueError(
                f"Insufficient cash (${cash:,.0f} available, need ${cost:,.0f} for bucket/hydraulics upgrade). "
                f"Raise investor funding (+$5M) or wait for metal revenue."
            )
        self.apply_bucket_upgrade_level(self.bucket_upgrade_level + 1)
        self.equipment_capex_usd += cost
        self.record_cashflow_point(force=True)
        return {
            "kind": "bucket_upgrade",
            "level": self.bucket_upgrade_level,
            "bucket_t": round(self.bucket_t, 2),
            "pass_time_s": round(self.pass_time_s, 1),
            "capex_usd": round(cost, 2),
            "cash_balance_usd": self.economics()["cash_balance_usd"],
        }

    def expand_plant_capacity(self, add_tpd: float = 2000.0, plant_id: int | None = None) -> dict:
        if not self.mine_layout.plants:
            raise ValueError("No processing plant built yet. Build a processing plant first.")
        pid = min(self.mine_layout.plants) if plant_id is None else int(plant_id)
        if pid not in self.mine_layout.plants:
            raise ValueError(f"Unknown plant id {pid}")
        if not self.blueprint.is_built(f"plant:{pid}"):
            st = self.blueprint.get_status(f"plant:{pid}")
            raise ValueError(
                f"Processing Plant {pid} is still '{st}' in the Blueprint. Approve the blueprint and "
                f"complete staged construction before expanding mill capacity."
            )
        delta = float(add_tpd)
        if delta <= 0 or delta > 20000:
            raise ValueError("Plant expansion must be between 1 and 20,000 t/day")
        plant = self.mine_layout.plants[pid]
        from .plant import estimate_plant_capex_usd
        cost = estimate_plant_capex_usd(self.cfg, plant.route, delta)
        cash = self.economics()["cash_balance_usd"]
        if cash < cost - EPS:
            raise ValueError(
                f"Insufficient cash (${cash:,.0f} available, need ${cost:,.0f} to expand plant by +{delta:,.0f} t/d)."
            )
        plant.throughput_tpd += delta
        self.record_cashflow_point(force=True)
        return {
            "kind": "plant_expansion",
            "plant_id": pid,
            "add_tpd": round(delta, 1),
            "throughput_tpd": round(plant.throughput_tpd, 1),
            "capex_usd": round(cost, 2),
            "cash_balance_usd": self.economics()["cash_balance_usd"],
        }

    def add_truck(self) -> Truck:
        if not self.ready:
            raise ValueError("Cannot add a truck before a pit, dump and connecting road are assigned")
        t = Truck(id=self._next_id, route=self.route)
        self._next_id += 1
        t.set("queue", self.env.now)
        self.trucks.append(t)
        self.env.process(self._truck_cycle(t))
        return t

    def remove_truck(self) -> Truck | None:
        """Retire the most recently added active truck after its current cycle."""
        for t in reversed(self.trucks):
            if not t.retire:
                t.retire = True
                return t
        return None

    @property
    def active_trucks(self) -> int:
        return sum(1 for t in self.trucks if not t.retire)

    # --- in-pit ramp geometry ---------------------------------------------
    def _rim_xyz(self, route: Route) -> tuple[float, float, float]:
        rx, ry = route.start
        return rx, ry, self.terrain.height_at(rx, ry)

    def _excavator_xyz(self, pit: Pit, route: Route, slot_idx: int = 0) -> tuple[float, float, float]:
        cache = getattr(self, "_ex_xyz_cache", None)
        if cache is None:
            cache = {}
            self._ex_xyz_cache = cache
        ckey = (id(pit), pit.bench, pit.ptr, pit.complete, route.start, slot_idx)
        hit = cache.get(ckey)
        if hit is not None:
            return hit
        cell = pit.current_cell()
        lx, ly = route.start
        if cell is None:
            bx, by = lx - 10.0, ly
        else:
            bx, by = self.terrain.cell_center(cell)
        if slot_idx <= 0:
            res = (bx, by, pit.floor_elevation())
            if len(cache) > 64:
                cache.clear()
            cache[ckey] = res
            return res

        # Place additional excavators (EX2, EX3...) on real remaining cells of the active bench
        # ~18-26 m away from EX1 so they never stack on EX1 or overhang a deeper Phase 1 hole.
        if not pit.complete and 0 <= pit.bench < len(pit.bench_orders):
            b_ord = pit.bench_orders[pit.bench]
            b_done = pit.bench_dug_done[pit.bench]
            if b_ord.size > 1:
                stride = max(1, b_ord.size // 180)
                bcache = getattr(self, "_bench_stride_cache", None)
                if bcache is None:
                    bcache = {}
                    self._bench_stride_cache = bcache
                bkey = (id(pit), pit.bench, b_ord.size)
                bentry = bcache.get(bkey)
                if bentry is None:
                    sub_ord = b_ord[::stride]
                    nx = self.terrain.nx
                    cs = self.terrain.cell
                    sj, si = np.divmod(sub_ord, nx)
                    bentry = ((si + 0.5) * cs, (sj + 0.5) * cs, stride)
                    if len(bcache) > 16:
                        bcache.clear()
                    bcache[bkey] = bentry
                all_sx, all_sy, stride = bentry
                alive = ~b_done[::stride]
                if np.any(alive):
                    sx = all_sx[alive]
                    sy = all_sy[alive]
                else:
                    sample = b_ord[~b_done][:180]
                    if sample.size > 0:
                        sj, si = np.divmod(sample, self.terrain.nx)
                        sx = (si + 0.5) * self.terrain.cell
                        sy = (sj + 0.5) * self.terrain.cell
                    else:
                        sx = np.empty(0, dtype=np.float64)
                        sy = sx
                if sx.size > 0:
                    dists = np.hypot(sx - bx, sy - by)
                    target_d = 22.0 * ((slot_idx + 1) // 2)
                    dx, dy = lx - bx, ly - by
                    d0 = math.hypot(dx, dy)
                    ux, uy = (-dy / d0, dx / d0) if d0 > EPS else (0.0, 1.0)
                    sign = 1.0 if (slot_idx % 2 == 1) else -1.0
                    side_proj = (sx - bx) * (sign * ux) + (sy - by) * (sign * uy)
                    valid = dists >= 14.0
                    if np.any(valid):
                        score = np.abs(dists - target_d) - np.where(side_proj >= 0.0, 3.0, 0.0)
                        score = np.where(valid, score, 1e9)
                        best_i = int(np.argmin(score))
                        res = (float(sx[best_i]), float(sy[best_i]), pit.floor_elevation())
                        if len(cache) > 64:
                            cache.clear()
                        cache[ckey] = res
                        return res

        # Fallback: space laterally along the bench (~20 m bay spacing) inside the pit
        dx, dy = lx - bx, ly - by
        d = math.hypot(dx, dy)
        ux, uy = (-dy / d, dx / d) if d > EPS else (0.0, 1.0)
        rank = (slot_idx + 1) // 2
        sign = 1.0 if (slot_idx % 2 == 1) else -1.0
        px0, py0, pw, pl = pit.rect
        margin = 4.0
        x = min(max(bx + sign * rank * 20.0 * ux, px0 + margin), px0 + pw - margin)
        y = min(max(by + sign * rank * 20.0 * uy, py0 + margin), py0 + pl - margin)
        res = (x, y, pit.floor_elevation())
        if len(cache) > 64:
            cache.clear()
        cache[ckey] = res
        return res

    def ramp_leg_length(
        self,
        rim_xyz: tuple[float, float, float],
        ex_xyz: tuple[float, float, float],
    ) -> float:
        """In-pit ramp length: max(horizontal distance, depth below rim / ramp_grade)."""
        horiz = math.hypot(ex_xyz[0] - rim_xyz[0], ex_xyz[1] - rim_xyz[1])
        depth = max(0.0, rim_xyz[2] - ex_xyz[2])
        return max(horiz, depth / self.ramp_grade)

    # --- the cycle --------------------------------------------------------
    def _truck_cycle(self, truck: Truck):
        env = self.env
        while True:
            if truck.retire and truck.payload_t <= EPS:
                self.trucks.remove(truck)
                return
            pit, dump = self.pit, self.dump
            route = self._resolve_route()
            if pit is None or dump is None or route is None or (pit.complete and truck.payload_t <= EPS):
                self._park(truck)
                return
            self.route = route
            truck.route = route

            resumed_loaded = truck.payload_t > EPS
            if resumed_loaded:
                # Restored from a saved project with payload already aboard: finish hauling & dumping it.
                in_pit_load = False
            else:
                # Drive down the in-pit ramp (empty, rim -> excavator) for ramp-enabled pits
                if pit.ramp:
                    rim_xyz = self._rim_xyz(route)
                    ex_xyz = self._excavator_xyz(pit, route)
                    truck.in_pit = True
                    truck.ramp_rim = rim_xyz
                    truck.ramp_ex = ex_xyz
                    leg_down = self.ramp_leg_length(rim_xyz, ex_xyz)
                    truck.set("ramp_down", env.now, leg_down / self.v_ramp_empty)
                    yield env.timeout(truck.t1 - truck.t0)
                else:
                    truck.in_pit = False
                    truck.ramp_rim = None
                    truck.ramp_ex = None

                # Queue for an available excavator slot
                truck.set("queue", env.now)
                self.load_queue.append(truck)
                t_arrive = env.now
                slot_idx = yield self._excavator_pool.get()
                slot = self._excavator_slots[slot_idx]
                truck.excavator_slot = slot_idx
                slot["truck_id"] = truck.id
                try:
                    while True:
                        pit, dump = self.pit, self.dump
                        route = self._resolve_route()
                        if pit is None or dump is None or route is None or pit.complete:
                            self.load_queue.remove(truck)
                            truck.queue_time_s += env.now - t_arrive
                            self._park(truck)
                            return
                        if pit.topsoil_in_progress or (self.topsoil_ops and self.topsoil_ops.get("active")):
                            slot["state"] = "waiting_for_blast"
                            self._sync_excavator_state()
                            yield self._blast_event
                            continue
                        dump_hold = self._dump_backpressure_reason(pit, dump)
                        if dump_hold is not None:
                            slot["state"] = dump_hold
                            self._sync_excavator_state()
                            yield env.timeout(300.0)
                            continue
                        pit_hold = self._pit_safety_hold_reason(pit)
                        if pit_hold is not None:
                            slot["state"] = pit_hold
                            self._sync_excavator_state()
                            yield env.timeout(300.0)
                            continue
                        if pit.has_blasted_on_current_bench():
                            break
                        if self.auto_blast:
                            if self._auto_blast(pit) > EPS:
                                break
                            self.load_queue.remove(truck)
                            truck.queue_time_s += env.now - t_arrive
                            self._park(truck)
                            return
                        slot["state"] = "waiting_for_blast"
                        self._sync_excavator_state()
                        yield self._blast_event

                    self.load_queue.remove(truck)
                    truck.queue_time_s += env.now - t_arrive
                    self.route = route
                    truck.route = route

                    in_pit_load = pit.ramp
                    truck.in_pit = in_pit_load
                    if in_pit_load:
                        truck.ramp_rim = self._rim_xyz(route)
                        truck.ramp_ex = self._excavator_xyz(pit, route, slot_idx)
                    else:
                        truck.ramp_rim = None
                        truck.ramp_ex = None

                    spot_s = float(self.cfg["trucks"]["spot_time_s"]) * (0.75 if self.dispatch_mode == "queue_aware" else 1.0)
                    truck.set("spot", env.now, spot_s)
                    slot["state"] = "waiting"
                    self._sync_excavator_state()
                    yield env.timeout(spot_s)

                    truck.set("load", env.now)
                    slot["state"] = "loading"
                    self._sync_excavator_state()
                    pass_time = self._effective_pass_time_s()
                    # Whole buckets until within half a bucket of rated payload.
                    while truck.payload_t < self.payload_t - 0.5 * self.bucket_t:
                        if in_pit_load and not pit.complete:
                            prev_bench = pit.bench
                            cur_ex = self._excavator_xyz(pit, route, slot_idx)
                        got_m3, got_m, got_d, got_paf = self._dig_bucket_geology(pit, self.bucket_t / self.density)
                        if got_m3 <= 0:
                            break
                        if in_pit_load:
                            if not pit.complete and pit.bench == prev_bench:
                                truck.ramp_ex = self._excavator_xyz(pit, route, slot_idx)
                            else:
                                truck.ramp_ex = cur_ex
                        got_t = got_m3 * self.density
                        truck.payload_t += got_t
                        truck.gold_g += got_m["Au_g"]
                        truck.cu_t += got_m["Cu_t"]
                        truck.fe_t += got_m["Fe_t"]
                        truck.paf_t += got_paf
                        for dk, dv in got_d.items():
                            truck.domains[dk] = truck.domains.get(dk, 0.0) + dv
                        self.dug_t += got_t
                        self.gold_dug_g += got_m["Au_g"]
                        self.cu_dug_t += got_m["Cu_t"]
                        self.fe_dug_t += got_m["Fe_t"]
                        truck.t1 = env.now + pass_time
                        yield env.timeout(pass_time)
                        slot["busy_s"] += pass_time
                        self.excavator_busy_s += pass_time
                    if not pit.complete and not pit.has_blasted_on_current_bench() and not self.auto_blast:
                        slot["state"] = "waiting_for_blast"
                    else:
                        slot["state"] = "idle"
                    self._sync_excavator_state()
                finally:
                    slot["truck_id"] = None
                    if slot["state"] in ("loading", "waiting"):
                        slot["state"] = "idle"
                        self._sync_excavator_state()
                    self._excavator_pool.put(slot_idx)

                if truck.payload_t <= 0:
                    if self.pit is None or self.pit.complete:
                        self._park(truck)
                        return
                    continue

            # Classify load as ore, PAF waste, or NAF waste and pick destination & haul route
            route_waste = self._resolve_route() or truck.route
            self.route = route_waste
            route_ore = self._resolve_ore_route()
            self.route_ore = route_ore
            route_paf = self._resolve_paf_route()
            self.route_paf = route_paf
            load_grade_gt = self._truck_cutoff_grade(truck)
            if (
                self.stockpile is not None
                and route_ore is not None
                and load_grade_gt >= self.cutoff_grade_gt - EPS
            ):
                truck.material = "ore"
                dest_dump = self.stockpile
                haul_route = route_ore
                if not resumed_loaded:
                    self.ore_dug_t += truck.payload_t
            elif (
                self.paf_dump is not None
                and route_paf is not None
                and truck.paf_t >= 0.25 * truck.payload_t - EPS
                and truck.paf_t > EPS
            ):
                truck.material = "paf"
                dest_dump = self.paf_dump
                haul_route = route_paf
                if not resumed_loaded:
                    self.waste_dug_t += truck.payload_t
            else:
                truck.material = "waste"
                dest_dump = dump
                haul_route = route_waste
                if not resumed_loaded:
                    self.waste_dug_t += truck.payload_t
            truck.dest_dump = dest_dump
            truck.route = haul_route

            # Climb the in-pit ramp (loaded, excavator -> rim) for ramp-enabled pits
            leg_up = 0.0
            if in_pit_load:
                rim_xyz = self._rim_xyz(haul_route)
                ex_xyz = truck.ramp_ex or self._excavator_xyz(pit, haul_route)
                truck.ramp_rim = rim_xyz
                truck.ramp_ex = ex_xyz
                leg_up = self.ramp_leg_length(rim_xyz, ex_xyz)
                truck.set("ramp_up", env.now, leg_up / self.v_ramp_loaded)
                yield env.timeout(truck.t1 - truck.t0)
                truck.in_pit = False

            # Haul, queue for a dump-crest tipping bay (Phase 10.5 congestion), dump, and return
            haul_t = self._surface_travel_time_s(haul_route, loaded=True)
            truck.set("haul", env.now, haul_t)
            yield env.timeout(truck.t1 - truck.t0)

            bay_res = self._dump_bay_resource(dest_dump)
            t_dump_arr = env.now
            if bay_res.count >= bay_res.capacity:
                truck.set("dump_queue", env.now)
            with bay_res.request() as bay_req:
                yield bay_req
                dump_wait = max(0.0, env.now - t_dump_arr)
                if dump_wait > EPS:
                    truck.dump_queue_time_s += dump_wait
                    self.dump_queue_s += dump_wait
                truck.set("dump", env.now, self.cfg["trucks"]["dump_time_s"])
                yield env.timeout(truck.t1 - truck.t0)
            dest_dump.place(
                truck.payload_t / self.density * self.swell,
                tonnes=truck.payload_t,
                gold_g=truck.gold_g,
                cu_t=truck.cu_t,
                fe_t=truck.fe_t,
                domains=truck.domains,
                paf_t=truck.paf_t,
            )
            self.haul_tkm += truck.payload_t * (haul_route.length + leg_up) / 1000.0
            self.dumped_t += truck.payload_t
            if truck.material == "ore":
                self.ore_dumped_t += truck.payload_t
                self.gold_ore_g += truck.gold_g
                self.cu_ore_t += truck.cu_t
                self.fe_ore_t += truck.fe_t
            else:
                self.waste_dumped_t += truck.payload_t
                self.gold_waste_g += truck.gold_g
                self.cu_waste_t += truck.cu_t
                self.fe_waste_t += truck.fe_t
                paf_mass = min(truck.payload_t, max(0.0, truck.paf_t))
                naf_mass = truck.payload_t - paf_mass
                self.water.naf_waste_t += naf_mass
                if dest_dump.waste_class == "paf":
                    self.water.paf_waste_segregated_t += paf_mass
                else:
                    self.water.paf_waste_unsegregated_t += paf_mass
            truck.payload_t = 0.0
            truck.gold_g = 0.0
            truck.cu_t = 0.0
            truck.fe_t = 0.0
            truck.paf_t = 0.0
            truck.domains = {"overburden": 0.0, "oxide": 0.0, "transition": 0.0, "sulfide": 0.0}
            truck.material = "waste"
            truck.loads += 1
            self.loads_dumped += 1

            ret_t = self._surface_travel_time_s(haul_route, loaded=False)
            truck.set("return", env.now, ret_t)
            yield env.timeout(truck.t1 - truck.t0)

    def _surface_travel_time_s(self, route: Route, *, loaded: bool) -> float:
        """Phase 13D: Grade-limited 3D surface haulage travel time (exact flat speed when dz == 0)."""
        if loaded:
            prof = route.travel_profile(
                self.terrain, self.v_loaded, self.grade_up_loaded_k, self.grade_dn_loaded_k, reverse=False,
            )
        else:
            prof = route.travel_profile(
                self.terrain, self.v_empty, self.grade_up_empty_k, self.grade_dn_empty_k, reverse=True,
            )
        return float(prof["travel_time_s"])

    def route_grade_metrics(self) -> dict:
        """Return max route grade (%) and loaded rimpull grade penalty (%) across active haul route."""
        r = self.route
        if r is None:
            return {"max_route_grade_pct": 0.0, "haul_grade_penalty_pct": 0.0, "haul_elev_gain_m": 0.0}
        prof = r.travel_profile(
            self.terrain, self.v_loaded, self.grade_up_loaded_k, self.grade_dn_loaded_k, reverse=False,
        )
        return {
            "max_route_grade_pct": prof["max_grade_pct"],
            "haul_grade_penalty_pct": prof["grade_penalty_pct"],
            "haul_elev_gain_m": prof["elev_gain_m"],
        }

    def _feedback_cfg(self, key: str, default: float) -> float:
        return float(self.cfg.get("feedback", {}).get(key, default))

    def _effective_pass_time_s(self) -> float:
        """Apply Phase 10.1 ore stockpile backpressure throttling, Phase 13C shift availability & Phase 18A breakdowns."""
        eff_avail = max(0.5, self.availability_factor * self.events.availability_mult(float(self.env.now)))
        base = self.pass_time_s / eff_avail
        if self.stockpile is not None:
            thr = self._feedback_cfg("stockpile_throttle_pct", 0.80)
            fac = max(0.2, min(1.0, self._feedback_cfg("stockpile_throttle_factor", 0.50)))
            if self.stockpile.fill_pct >= 1.0 - 1e-6:
                return base / max(0.25, fac * 0.5)
            if self.stockpile.fill_pct >= thr - 1e-6:
                return base / fac
        return base

    def _stockpile_has_connected_plant(self) -> bool:
        if self.stockpile is None:
            return False
        sp_id = None
        for did, d in self.mine_layout.dumps.items():
            if d is self.stockpile:
                sp_id = did
                break
        if sp_id is None:
            return False
        for pid in self.mine_layout.plants:
            if sp_id in self.mine_layout.connected_stockpile_ids_for_plant(pid):
                return True
        return False

    def _pad_is_halted(self, pad_id: int | None, pad: Dump | None) -> bool:
        """Apply fill-level hysteresis (halt at 100%, resume below stockpile_resume_pct) to prevent HALT/THROTTLE flicker."""
        if pad is None or pad_id is None:
            return False
        resume_pct = max(0.80, min(0.995, self._feedback_cfg("stockpile_resume_pct", 0.96)))
        was_halted = bool(self._pad_halted.get(pad_id, False))
        if pad.capacity_state() == "full":
            self._pad_halted[pad_id] = True
            return True
        if was_halted:
            if pad.fill_pct < resume_pct - 1e-6:
                self._pad_halted[pad_id] = False
                return False
            return True
        return False

    def _dump_id_for(self, target: Dump | None) -> int | None:
        if target is None:
            return None
        for did, d in self.mine_layout.dumps.items():
            if d is target:
                return did
        return None

    def _dump_bay_capacity(self, dump: Dump) -> int:
        """Concurrent tipping bays derived from dump crest span / dump_bay_spacing_m."""
        spacing = max(8.0, self._feedback_cfg("dump_bay_spacing_m", 18.0))
        crest_span = max(float(dump.rect[2]), float(dump.rect[3]))
        return max(1, min(6, int(crest_span // spacing)))

    def _dump_bay_resource(self, dump: Dump) -> simpy.Resource:
        did = self._dump_id_for(dump)
        key = did if did is not None else id(dump)
        res = self._dump_bay_resources.get(key)
        if res is None:
            res = simpy.Resource(self.env, capacity=self._dump_bay_capacity(dump))
            self._dump_bay_resources[key] = res
        return res

    def refresh_dump_bay_resource(self, dump: Dump) -> int:
        """Update SimPy tipping-bay capacity after a Phase 11b pad footprint extension."""
        did = self._dump_id_for(dump)
        key = did if did is not None else id(dump)
        new_cap = self._dump_bay_capacity(dump)
        old = self._dump_bay_resources.get(key)
        if old is None or (old.capacity != new_cap and old.count == 0):
            self._dump_bay_resources[key] = simpy.Resource(self.env, capacity=new_cap)
        return new_cap

    def _dump_backpressure_reason(self, pit: Pit, waste_dump: Dump) -> str | None:
        """Return a waiting state if the required destination dump/stockpile is full (with hysteresis)."""
        if pit.complete:
            return None
        # Check the active dig cell's material stream so ore waits only if ore stockpile is full, etc.
        cell_idx = pit.current_cell()
        cx, cy = self.terrain.cell_center(cell_idx)
        cz = float(self.terrain.flat[cell_idx]) - 0.5 * pit.bench_height
        g_map = self.block_model.element_grades_at(cx, cy, cz)
        dep = self.block_model.deposit
        if dep == "copper":
            grade = g_map["Cu"]
        elif dep == "iron":
            grade = g_map["Fe"]
        elif dep == "gold_copper":
            au_p = float(self.cfg.get("economics", {}).get("gold_price_usd_oz", 2600.0))
            cu_p = float(self.cfg.get("economics", {}).get("copper_price_usd_t", 9000.0))
            cu_to_au = (cu_p / 100.0) / max(au_p / 31.1034768, 1e-6)
            grade = g_map["Au"] + g_map["Cu"] * cu_to_au
        else:
            grade = g_map["Au"]
        is_ore = (
            self.stockpile is not None
            and self._resolve_ore_route() is not None
            and grade >= self.cutoff_grade_gt - EPS
        )
        if is_ore and self.stockpile is not None:
            sp_id = self._dump_id_for(self.stockpile)
            if self._pad_is_halted(sp_id, self.stockpile):
                if self._stockpile_has_connected_plant():
                    return "waiting_stockpile_full"
            return None
        if not is_ore:
            is_paf = (
                self.paf_dump is not None
                and self._resolve_paf_route() is not None
                and self.block_model.is_paf_at(cx, cy, cz)
            )
            if is_paf and self.paf_dump is not None and self._pad_is_halted(self._dump_id_for(self.paf_dump), self.paf_dump):
                return "waiting_dump_full"
            if not is_paf and waste_dump is not None and self._pad_is_halted(self._dump_id_for(waste_dump), waste_dump):
                return "waiting_dump_full"
        return None

    def _pit_water_share_m3(self, pit: Pit | None) -> float:
        """Apportion site pit sump storage across all open pits by footprint area (exact identity on 1-pit mines)."""
        if pit is None:
            return 0.0
        total_w = float(getattr(self.water, "pit_water_m3", 0.0))
        if total_w <= EPS:
            return 0.0
        all_pits = list(self.mine_layout.pits.values())
        if len(all_pits) <= 1:
            return total_w
        p_area = max(1.0, float(pit.rect[2] * pit.rect[3]))
        tot_area = sum(max(1.0, float(p.rect[2] * p.rect[3])) for p in all_pits)
        return total_w * (p_area / max(tot_area, 1.0))

    def _pit_water_depth_m(self, pit: Pit | None) -> float:
        if pit is None:
            return 0.0
        area = max(100.0, float(pit.rect[2] * pit.rect[3]))
        return self._pit_water_share_m3(pit) / area

    def _update_pit_flood_state(self, pit: Pit | None) -> bool:
        if pit is None:
            self._pit_flooded = False
            return False
        depth = self._pit_water_depth_m(pit)
        flood_lim = self._feedback_cfg("pit_flood_depth_m", 1.0)
        resume_lim = self._feedback_cfg("pit_resume_depth_m", 0.5)
        if depth > flood_lim + EPS:
            self._pit_flooded = True
        elif depth < resume_lim - EPS:
            self._pit_flooded = False
        return self._pit_flooded

    def pit_geotech(self, pit: Pit | None) -> dict | None:
        if pit is None:
            return None
        w_share = self._pit_water_share_m3(pit)
        g_cache = getattr(self, "_geotech_cache", None)
        if g_cache is None:
            g_cache = {}
            self._geotech_cache = g_cache
        gkey = (
            id(pit), pit.depth, pit.bench_height, pit.batter_angle_deg, pit.berm_width_m,
            pit.rect, self.dewatering_on, round(w_share, 2),
        )
        hit = g_cache.get(gkey)
        if hit is not None:
            return hit
        pd = self.cfg.get("pit_design", {})
        res = evaluate_pit_stability(
            depth_m=pit.depth,
            bench_height_m=pit.bench_height,
            batter_angle_deg=pit.batter_angle_deg,
            berm_width_m=pit.berm_width_m,
            density_t_m3=self.density,
            overburden_depth_m=self.block_model.overburden_depth_m,
            oxide_depth_m=self.block_model.oxide_depth_m,
            transition_depth_m=self.block_model.transition_depth_m,
            dewatering_on=self.dewatering_on,
            pit_water_m3=w_share,
            pit_area_m2=float(pit.rect[2] * pit.rect[3]),
            min_safe_fos=float(pd.get("min_safe_fos", 1.30)),
            critical_fos=float(pd.get("critical_fos", 1.10)),
        )
        if len(g_cache) > 32:
            g_cache.clear()
        g_cache[gkey] = res
        return res

    def _pit_wall_stability_hold(self, pit: Pit | None) -> dict | None:
        """Return geotechnical dict if an engineered benched pit's wall FoS drops below critical_fos."""
        if pit is None or pit.batter_angle_deg >= 89.5:
            return None
        pd = self.cfg.get("pit_design", {})
        crit = float(pd.get("critical_fos", 1.10))
        gt = self.pit_geotech(pit)
        if gt is not None and gt["wall_fos"] < crit - EPS:
            return gt
        return None

    def _pit_safety_hold_reason(self, pit: Pit) -> str | None:
        if pit.complete:
            return None
        if self._active_haulage_blocked_by_blueprint(pit):
            return "construction_in_progress"
        if self._update_pit_flood_state(pit):
            return "bench_flooded"
        if self._pit_wall_stability_hold(pit) is not None:
            return "wall_stability_hold"
        return None

    def feedback_alerts(self) -> list[dict]:
        """Return structured Phase 10 Cause -> Effect -> Fix operational feedback alerts."""
        alerts: list[dict] = []
        # -1. Phase 14 Blueprint & Staged Construction status banner
        bp_snap = self.blueprint.snapshot()
        if bp_snap["unapproved_tasks"] > 0:
            alerts.append({
                "id": "blueprint_awaiting_approval",
                "severity": "info",
                "source": "2D Blueprint Plan",
                "target": "Staged Construction",
                "cause": f"{bp_snap['unapproved_tasks']} planned item(s) staged (Est. CAPEX ${bp_snap['total_capex_usd']:,.0f}, {bp_snap['remaining_hours']:.0f} h)",
                "effect": "Nothing is built until you approve the blueprint and run the simulator",
                "message": f"Blueprint has {bp_snap['unapproved_tasks']} planned item(s) awaiting approval.",
                "fix": "Click 'Approve & Build Mine' in the Blueprint bar to launch staged construction.",
            })
        elif bp_snap["active_task"] is not None:
            at = bp_snap["active_task"]
            alerts.append({
                "id": "blueprint_building_active",
                "severity": "info",
                "source": at["stage_name"],
                "target": at["label"],
                "cause": f"{at['equipment_label']} building ({at['progress'] * 100:.0f}%, {bp_snap['built_tasks']}/{bp_snap['total_tasks']} done)",
                "effect": "CAPEX burns progressively; mining unlocks automatically once Stage 1-3 finish",
                "message": f"Building {at['label']} ({at['progress'] * 100:.0f}%) — {bp_snap['remaining_hours']:.1f} h remaining.",
                "fix": "Watch 3D construction live or advance simulation time to complete build stages.",
            })
        # 0. Phase 13A Active Design Storm Surge Advisory
        if self.active_storm is not None:
            end_s = float(self.active_storm["start_s"]) + float(self.active_storm["duration_s"])
            if float(self.env.now) < end_s - EPS:
                rem_h = max(0.0, (end_s - float(self.env.now)) / 3600.0)
                cur_mm_d = storm_intensity_mm_day(self.active_storm, float(self.env.now))
                alerts.append({
                    "id": "storm_surge_active",
                    "severity": "throttle",
                    "source": self.active_storm["label"],
                    "target": "Site Water Balance",
                    "cause": f"Storm surge active ({cur_mm_d:.0f} mm/day intensity, {rem_h:.1f} h remaining)",
                    "effect": "Rapid inflow into Pit Sump, Water Ponds & TSF freeboard",
                    "message": f"{self.active_storm['label']} active ({cur_mm_d:.0f} mm/day, {rem_h:.1f} h left) — monitor TSF freeboard & pond storage!",
                    "fix": "Open Water Balance Diagram, verify Pit Dewatering ON, or stage a TSF dam raise / Evap Pond.",
                })

        # 1. Phase 10.2 Pit Sump Flooding & Wall Stability Interlocks
        pit_chk_id = self.active_pit_id or (next(iter(self.mine_layout.pits)) if self.mine_layout.pits else None)
        pit_chk = self.pit or (self.mine_layout.pits.get(pit_chk_id) if pit_chk_id is not None else None)
        if pit_chk is not None:
            if self._update_pit_flood_state(pit_chk):
                depth = self._pit_water_depth_m(pit_chk)
                flood_lim = self._feedback_cfg("pit_flood_depth_m", 1.0)
                alerts.append({
                    "id": "pit_bench_flooded",
                    "severity": "halt",
                    "focus": {"type": "pit", "id": int(pit_chk_id or 1)},
                    "source": "Pit Sump Water",
                    "target": "Pit Excavators",
                    "cause": f"Pit sump depth {depth:.2f} m > {flood_lim:.1f} m limit",
                    "effect": "Active bench flooded — excavation halted",
                    "message": f"Pit sump depth {depth:.2f} m exceeds {flood_lim:.1f} m operating limit — active bench flooded, excavation halted.",
                    "fix": "Turn Pit Dewatering ON, add a Water Pond + Pump Station, or build Diversion Channels.",
                })
            gt_hold = self._pit_wall_stability_hold(pit_chk)
            if gt_hold is not None:
                crit = float(self.cfg.get("pit_design", {}).get("critical_fos", 1.10))
                alerts.append({
                    "id": "pit_wall_fos_hold",
                    "severity": "halt",
                    "focus": {"type": "pit", "id": int(pit_chk_id or 1)},
                    "source": "Pit Wall Geotech",
                    "target": "Pit Excavators",
                    "cause": f"Wall FoS {gt_hold['wall_fos']:.2f} < {crit:.2f} (ru={gt_hold['pore_pressure_ru']:.2f})",
                    "effect": "Slope stability hold — excavation halted",
                    "message": (
                        f"Wall FoS {gt_hold['wall_fos']:.2f} < critical {crit:.2f} "
                        f"(pore pressure ru={gt_hold['pore_pressure_ru']:.2f}) — excavation halted for slope safety."
                    ),
                    "fix": "Enable Pit Dewatering to lower pore pressure or redesign pit with flatter batter / wider berms.",
                })

        # 2. Phase 10.3 TSF Freeboard Safety Interlock
        fb_halt = self._feedback_cfg("tsf_halt_freeboard_m", 0.5)
        fb_thr = self._feedback_cfg("tsf_throttle_freeboard_m", 2.0)
        for tid, tsf in sorted(self.mine_layout.tsfs.items()):
            fb = tsf.freeboard_m
            if fb < fb_halt - EPS:
                alerts.append({
                    "id": f"tsf_halt_{tid}",
                    "severity": "halt",
                    "focus": {"type": "tsf", "id": int(tid)},
                    "source": f"TSF {tid}",
                    "target": "Processing Plant",
                    "cause": f"TSF freeboard {fb:.2f} m < {fb_halt:.1f} m critical limit",
                    "effect": "Slurry discharge halted to prevent dam overtopping",
                    "message": f"TSF {tid} freeboard critically low ({fb:.2f} m < {fb_halt:.1f} m) — slurry discharge halted to prevent overtopping!",
                    "fix": "Pump supernatant water to an Evaporation/Contact Pond or build a second TSF.",
                })
            elif fb < fb_thr - EPS:
                alerts.append({
                    "id": f"tsf_throttle_{tid}",
                    "severity": "throttle",
                    "focus": {"type": "tsf", "id": int(tid)},
                    "source": f"TSF {tid}",
                    "target": "Processing Plant",
                    "cause": f"TSF freeboard {fb:.2f} m < {fb_thr:.1f} m operating limit",
                    "effect": "Plant slurry throughput throttled to 50%",
                    "message": f"TSF {tid} freeboard low ({fb:.2f} m < {fb_thr:.1f} m) — plant slurry throughput throttled to 50%.",
                    "fix": "Add Evaporation/Contact Pond + Pump Station to draw down TSF pond level.",
                })
            if tsf.setpoint_status == "blocked" and tsf.target_freeboard_m is not None:
                alerts.append({
                    "id": f"tsf_setpoint_blocked_{tid}",
                    "severity": "throttle",
                    "focus": {"type": "tsf", "id": int(tid)},
                    "source": f"TSF {tid} Setpoint",
                    "target": "Water Conveyance",
                    "cause": f"TSF {tid} freeboard {fb:.2f} m below target {tsf.target_freeboard_m:.1f} m",
                    "effect": "Cannot draw down TSF — no active downstream pipe/pump or receiving storage",
                    "message": f"TSF {tid} drawdown setpoint ({tsf.target_freeboard_m:.1f} m FB) blocked: no downstream Water Pipe + Pump or receiving pond capacity.",
                    "fix": "Build a Water Pipe + Pump Station from TSF to an Evaporation/Contact Pond, or raise TSF dam.",
                })

        eff_r_fb, eff_e_fb, storm_r_fb = self.effective_climate_rates()
        has_diversion_fb = any(
            str(ch.get("kind", "")) == "diversion" for ch in self.mine_layout.channels.values()
        )
        for wpid, wp_pond in sorted(self.mine_layout.water_ponds.items()):
            if wp_pond.last_overflow_m3_day > 0.5 or (wp_pond.overflow_m3 > 1.0 and wp_pond.fill_pct >= 99.0):
                in_rate = (
                    float(self.last_water_rates.get("rain_m3_day", 0.0))
                    + float(self.last_water_rates.get("runoff_m3_day", 0.0))
                    + float(self.last_water_rates.get("gw_m3_day", 0.0))
                )
                ev_rate = float(self.last_water_rates.get("evap_m3_day", 0.0))
                storm_tag = f" + {storm_r_fb:.0f} mm/d storm" if storm_r_fb > 0.1 else ""
                driver = (
                    f"inflows ({in_rate:,.0f} m³/d rain/runoff/GW{storm_tag}) > evap ({ev_rate:,.0f} m³/d)"
                    if in_rate > ev_rate + 1.0
                    else f"rain {eff_r_fb:.1f} vs evap {eff_e_fb:.1f} mm/d{storm_tag}"
                )
                target_lbl = "Pit Sump / Overflow" if self.zero_discharge else "River Discharge"
                effect_lbl = (
                    "Spilling excess water back into Pit Sump / downstream storage (zero-discharge)"
                    if self.zero_discharge
                    else "Discharging excess contact water off-site to river"
                )
                fix_lbl = (
                    "Build a Diversion Channel (cuts site runoff 50%), add an Evaporation Pond (1.35x evap), or pump water to TSF."
                    if not has_diversion_fb
                    else "Add an Evaporation Pond (1.35x evap) + Water Pipe/Pump, or expand pond storage."
                )
                sev = "halt" if (not self.zero_discharge or self.water.overflow_to_pit_m3 > 1.0) else "throttle"
                alerts.append({
                    "id": f"pond_overflow_{wpid}",
                    "severity": sev,
                    "focus": {"type": "water_pond", "id": int(wpid)},
                    "source": f"{wp_pond.label} {wpid}",
                    "target": target_lbl,
                    "cause": (
                        f"{wp_pond.label} {wpid} overflowing ({wp_pond.overflow_m3:,.0f} m³ total, "
                        f"+{wp_pond.last_overflow_m3_day:,.0f} m³/d) — {driver}"
                    ),
                    "effect": effect_lbl,
                    "message": (
                        f"{wp_pond.label} {wpid} overflowed ({wp_pond.overflow_m3:,.0f} m³): {driver}."
                    ),
                    "fix": fix_lbl,
                })
            elif wp_pond.fill_pct >= 85.0:
                alerts.append({
                    "id": f"pond_high_{wpid}",
                    "severity": "throttle",
                    "focus": {"type": "water_pond", "id": int(wpid)},
                    "source": f"{wp_pond.label} {wpid}",
                    "target": "Site Water Balance",
                    "cause": f"{wp_pond.label} {wpid} at {wp_pond.fill_pct:.0f}% capacity ({wp_pond.freeboard_m:.2f} m freeboard left)",
                    "effect": "Approaching spill crest — heavy rain or pit dewatering will cause overflow",
                    "message": (
                        f"{wp_pond.label} {wpid} is {wp_pond.fill_pct:.0f}% full "
                        f"({wp_pond.freeboard_m:.2f} m freeboard left)."
                    ),
                    "fix": (
                        "Build a Diversion Channel (−50% site runoff) or add an Evaporation Pond (1.35x evap) + Pump."
                        if not has_diversion_fb
                        else "Add an Evaporation Pond (1.35x evap) or connect a Water Pipe + Pump Station."
                    ),
                })
            if wp_pond.setpoint_status == "blocked" and wp_pond.target_depth_m is not None:
                alerts.append({
                    "id": f"pond_setpoint_blocked_{wpid}",
                    "severity": "throttle",
                    "focus": {"type": "water_pond", "id": int(wpid)},
                    "source": f"{wp_pond.label} {wpid}",
                    "target": "Water Conveyance",
                    "cause": f"Pond depth {wp_pond.water_depth_m:.2f} m > target {wp_pond.target_depth_m:.2f} m",
                    "effect": "Drawdown blocked — no active outgoing pipe/pump or downstream space",
                    "message": f"{wp_pond.label} {wpid} cannot pump down to {wp_pond.target_depth_m:.2f} m (no outgoing pipe/pump or receiving capacity).",
                    "fix": "Connect an outgoing Water Pipe + Pump Station to another Pond/TSF, or disable Zero-Discharge.",
                })

        # 3. Phase 10.1 Dump & Ore Stockpile Capacity Backpressure (with clean hysteresis)
        thr = self._feedback_cfg("stockpile_throttle_pct", 0.80)
        resume_pct = max(0.80, min(0.995, self._feedback_cfg("stockpile_resume_pct", 0.96)))
        has_upstream_hold = any(a["severity"] == "halt" for a in alerts)
        for did, d in sorted(self.mine_layout.dumps.items()):
            if d.kind == "topsoil":
                continue
            halted = self._pad_is_halted(did, d)
            st = "full" if halted else d.capacity_state(thr)
            raw_pct = min(100.0, d.fill_pct * 100.0)
            disp_pct = min(99.5, raw_pct) if st == "high" else raw_pct
            label = (
                f"Ore Stockpile {did}" if d.kind == "ore"
                else (f"PAF Dump {did}" if d.waste_class == "paf" else f"Waste Dump {did}")
            )
            if st == "full":
                has_upstream_hold = True
                alerts.append({
                    "id": f"dump_full_{did}",
                    "severity": "halt",
                    "focus": {"type": "dump", "id": int(did)},
                    "source": label,
                    "target": "Pit Excavators",
                    "cause": f"{label} full ({raw_pct:.1f}%, {d.placed_tonnes:,.0f} t)",
                    "effect": f"Excavation held until reclaimed below {resume_pct * 100:.0f}%",
                    "message": (
                        f"{label} full ({raw_pct:.1f}%, {d.placed_tonnes:,.0f} t) — "
                        f"excavation held until reclaimed below {resume_pct * 100:.0f}%."
                    ),
                    "fix": "Expand Processing Plant throughput or build another pad & haul road."
                    if d.kind == "ore" else "Build an additional dump pad & haul road.",
                })
            elif st == "high":
                alerts.append({
                    "id": f"dump_high_{did}",
                    "severity": "throttle",
                    "focus": {"type": "dump", "id": int(did)},
                    "source": label,
                    "target": "Pit Excavators" if d.kind == "ore" else "Haulage",
                    "cause": f"{label} at {disp_pct:.1f}% capacity",
                    "effect": "Pit excavators throttled to 50% loading speed" if d.kind == "ore" else "Approaching engineered lift limit",
                    "message": (
                        f"{label} at {disp_pct:.1f}% capacity — throttling pit excavators to 50% loading speed."
                        if d.kind == "ore"
                        else f"{label} at {disp_pct:.1f}% capacity — approaching engineered lift limit."
                    ),
                    "fix": "Expand Plant (+2k t/d) or add a second Ore Stockpile."
                    if d.kind == "ore" else "Plan an additional waste dump pad.",
                })

        # 4. Phase 10.4 Gold / Copper / Iron Ore-Domain Metallurgy & Mill Starvation Feedback
        low_feed_h = max(0.5, self._feedback_cfg("mill_low_feed_hours", 4.0))
        iron_spec = self._feedback_cfg("iron_spec_fe_pct", 52.0)
        for pid, pl in sorted(self.mine_layout.plants.items()):
            pl_name = f"{pl.route_spec['label']} {pid}"
            if pl.last_mismatch_kind == "gold_sulfide_on_heap":
                alerts.append({
                    "id": f"met_mismatch_{pid}",
                    "severity": "throttle",
                    "focus": {"type": "plant", "id": int(pid)},
                    "source": "Ore Domain (Sulfide)",
                    "target": pl_name,
                    "cause": f"Refractory sulfide ore ({pl.last_mismatch_pct:.0f}%) fed to Oxide Heap Leach",
                    "effect": f"Recovery collapsed to {pl.last_eff_recovery * 100:.0f}% — losing metal revenue",
                    "message": f"Refractory sulfide ore ({pl.last_mismatch_pct:.0f}%) on Heap Leach collapsed recovery to {pl.last_eff_recovery * 100:.0f}%.",
                    "fix": "Build a CIL/CIP Gold Mill for sulfide ore or raise cutoff above sulfide benches.",
                })
            elif pl.last_mismatch_kind == "copper_oxide_on_flotation":
                alerts.append({
                    "id": f"met_mismatch_{pid}",
                    "severity": "throttle",
                    "focus": {"type": "plant", "id": int(pid)},
                    "source": "Ore Domain (Oxide)",
                    "target": pl_name,
                    "cause": f"Oxidized ore ({pl.last_mismatch_pct:.0f}%) fed to Sulfide Flotation",
                    "effect": f"Copper recovery dropped to {pl.last_eff_recovery * 100:.0f}% — losing Cu revenue",
                    "message": f"Oxidized ore ({pl.last_mismatch_pct:.0f}%) in Flotation dropped Cu recovery to {pl.last_eff_recovery * 100:.0f}%.",
                    "fix": "Process oxide cap via Heap Leach or mine deeper fresh sulfide benches.",
                })
            elif pl.last_mismatch_kind == "iron_low_grade_dilution":
                alerts.append({
                    "id": f"met_mismatch_{pid}",
                    "severity": "throttle",
                    "focus": {"type": "plant", "id": int(pid)},
                    "source": "Ore Grade (Fe)",
                    "target": pl_name,
                    "cause": f"Diluted iron feed ({pl.last_fe_grade_pct:.1f}% Fe < {iron_spec:.0f}% spec)",
                    "effect": f"Higher tailings reject & -${pl.iron_revenue_penalty_usd:,.0f} Fe price penalty",
                    "message": f"Sub-spec iron feed ({pl.last_fe_grade_pct:.1f}% Fe < {iron_spec:.0f}%) raised tailings reject and cut Fe revenue.",
                    "fix": "Raise ore cutoff grade or tighten pit ore/waste selectivity.",
                })
            if pl.state == "starved" and (self.ore_dumped_t > EPS or self.ore_processed_t > EPS):
                alerts.append({
                    "id": f"mill_starved_{pid}",
                    "severity": "halt",
                    "focus": {"type": "plant", "id": int(pid)},
                    "source": "ROM Stockpile",
                    "target": pl_name,
                    "cause": "ROM ore stockpile empty (0.0 h feed buffer)",
                    "effect": "Processing plant starved — zero metal revenue while G&A continues",
                    "message": f"{pl_name} starved — ROM stockpile depleted (0.0 h buffer).",
                    "fix": "Add haul trucks/excavator, blast ore bench, or lower cutoff grade.",
                })
            elif pl.low_feed:
                alerts.append({
                    "id": f"mill_low_feed_{pid}",
                    "severity": "throttle",
                    "focus": {"type": "plant", "id": int(pid)},
                    "source": "ROM Stockpile",
                    "target": pl_name,
                    "cause": f"ROM buffer critically low ({pl.rom_buffer_hours:.1f} h < {low_feed_h:.0f} h)",
                    "effect": "Mill turndown to 75% to avoid circuit crash",
                    "message": f"{pl_name} in low-feed turndown (75%): ROM buffer {pl.rom_buffer_hours:.1f} h < {low_feed_h:.0f} h.",
                    "fix": "Increase pit ore delivery (add trucks/excavator) or lower cutoff grade.",
                })

        # 5. Phase 10.5 Haulage & Dump-Crest Congestion + Live Fleet Advisor
        if self.loads_dumped >= 6 and self.env.now >= 1800.0 and not has_upstream_hold:
            avg_dump_q_s = self.dump_queue_s / max(1, self.loads_dumped)
            if avg_dump_q_s >= 60.0:
                alerts.append({
                    "id": "dump_crest_congestion",
                    "severity": "throttle",
                    "focus": {"type": "dump", "id": int(self.active_dump_id or 1)},
                    "source": "Dump Crest Bays",
                    "target": "Haul Fleet",
                    "cause": f"Tipping bays congested ({avg_dump_q_s / 60.0:.1f} min/load wait)",
                    "effect": "Trucks queueing at dump crest — lower haul productivity",
                    "message": f"Dump crest tipping bays congested ({avg_dump_q_s / 60.0:.1f} min/load wait).",
                    "fix": "Build an additional dump/stockpile pad or widen crest access.",
                })

            total_q_s = sum(t.queue_time_s for t in self.trucks)
            avg_q_s = total_q_s / max(1, self.loads_dumped)
            n_active_tr = max(1, len([t for t in self.trucks if not t.retire]))
            avg_cycle_s = (self.env.now * n_active_tr) / max(1, self.loads_dumped)
            q_share = avg_q_s / max(avg_cycle_s, 1.0)
            q_warn = self._feedback_cfg("fleet_queue_warn_pct", 0.25)
            idle_warn = self._feedback_cfg("fleet_idle_warn_pct", 0.35)
            total_busy_s = sum(float(sl.get("busy_s", 0.0)) for sl in self._excavator_slots)
            util = total_busy_s / max(self.env.now * max(1, len(self._excavator_slots)), 1.0)
            if q_share >= q_warn and avg_q_s >= 180.0:
                alerts.append({
                    "id": "fleet_overtrucked",
                    "severity": "info",
                    "focus": {"type": "pit", "id": int(self.active_pit_id or 1)},
                    "source": "Pit Loading Bays",
                    "target": "Haul Fleet",
                    "cause": f"Trucks queueing {avg_q_s / 60.0:.1f} min/load ({q_share * 100:.0f}% of cycle)",
                    "effect": "Over-trucked fleet idling behind excavator",
                    "message": f"Fleet Advisor: trucks waiting {avg_q_s / 60.0:.1f} min/load ({q_share * 100:.0f}% of cycle).",
                    "fix": "Buy an additional Excavator (+$2.5M) or upgrade Bucket (+$0.6M).",
                })
            elif util < (1.0 - idle_warn) and self.pit is not None and not self.pit.complete:
                idle_pct = max(0.0, (1.0 - util) * 100.0)
                alerts.append({
                    "id": "fleet_undertrucked",
                    "severity": "info",
                    "focus": {"type": "pit", "id": int(self.active_pit_id or 1)},
                    "source": "Haul Fleet",
                    "target": "Pit Excavators",
                    "cause": f"Excavators idle {idle_pct:.0f}% waiting for trucks",
                    "effect": "Under-utilized pit loading capacity",
                    "message": f"Fleet Advisor: excavators idle {idle_pct:.0f}% waiting for haul trucks.",
                    "fix": "Buy additional Haul Trucks (+$1.2M) to match excavator capacity.",
                })
        return alerts

    def _truck_cutoff_grade(self, truck: Truck) -> float:
        """Return the truck's primary grade in cutoff units (Au g/t, AuEq g/t, Cu %, or Fe %)."""
        if truck.payload_t <= EPS:
            return 0.0
        dep = self.block_model.deposit
        if dep == "copper":
            return (truck.cu_t / truck.payload_t) * 100.0
        if dep == "iron":
            return (truck.fe_t / truck.payload_t) * 100.0
        au_gt = truck.gold_g / truck.payload_t
        if dep == "gold_copper":
            ec = self.cfg.get("economics", {})
            au_usd_g = float(ec.get("gold_price_usd_oz", 2600.0)) / TROY_OZ_G
            cu_usd_t = float(ec.get("copper_price_usd_t", 9000.0))
            cu_frac = truck.cu_t / truck.payload_t
            return au_gt + (cu_frac * cu_usd_t / au_usd_g if au_usd_g > EPS else 0.0)
        return au_gt

    def _park(self, truck: Truck) -> None:
        parked = [t for t in self.trucks if t.state == "parked"]
        truck.park_slot = len(parked)
        truck.in_pit = False
        truck.ramp_rim = None
        truck.ramp_ex = None
        truck.set("parked", self.env.now)

    # --- running ----------------------------------------------------------
    def run_for(self, seconds: float) -> None:
        if seconds > 0:
            if (
                self.mine_layout.tsfs
                or self.mine_layout.pits
                or self.mine_layout.water_ponds
                or self.mine_layout.dumps
                or self.mine_layout.plants
            ) and not self._water_process_started:
                self.ensure_water_process()
            if self.blueprint.has_pending_approved() and not self._construction_process_started:
                self.ensure_construction_process()
            self.env.run(until=self.env.now + seconds)
            if self._construction_process_started:
                dt_c = self.env.now - self._last_construction_t
                if dt_c > EPS:
                    self._last_construction_t = self.env.now
                    self._advance_construction(dt_c)
            if self._plant_process_started:
                dt = self.env.now - self._last_plant_t
                if dt > EPS:
                    self._last_plant_t = self.env.now
                    self._advance_plant(dt)
            if self._water_process_started:
                dt_w = self.env.now - self._last_water_t
                if dt_w > EPS:
                    self._last_water_t = self.env.now
                    self._advance_water(dt_w)
            self.record_cashflow_point(force=False)

    @property
    def now(self) -> float:
        return self.env.now

    # --- state for the browser and for tests ------------------------------
    def mass_balance(self) -> dict:
        on_trucks = sum(t.payload_t for t in self.trucks)
        gold_on_trucks = sum(t.gold_g for t in self.trucks)
        cu_on_trucks = sum(t.cu_t for t in self.trucks)
        fe_on_trucks = sum(t.fe_t for t in self.trucks)
        ore_stockpiled_t = sum(d.placed_tonnes for d in self.mine_layout.dumps.values() if d.kind == "ore")
        gold_stockpiled_g = sum(d.placed_gold_g for d in self.mine_layout.dumps.values() if d.kind == "ore")
        cu_stockpiled_t = sum(d.placed_cu_t for d in self.mine_layout.dumps.values() if d.kind == "ore")
        fe_stockpiled_t = sum(d.placed_fe_t for d in self.mine_layout.dumps.values() if d.kind == "ore")
        pits_ledger: dict[int, dict] = {}
        pit_volume_error_m3 = 0.0
        for pid, p in self.mine_layout.pits.items():
            design = p.design_volume_m3
            in_situ = p.in_situ_m3
            blasted_in_place = p.blasted_in_place_m3
            dug = p.removed_bank_m3
            topsoil = p.topsoil_stripped_m3
            err_m3 = design - in_situ - blasted_in_place - dug - topsoil
            pit_volume_error_m3 += abs(err_m3)
            pits_ledger[pid] = {
                "design_bank_m3": design,
                "in_situ_m3": in_situ,
                "blasted_in_place_m3": blasted_in_place,
                "dug_bank_m3": dug,
                "topsoil_stripped_m3": topsoil,
                "error_m3": err_m3,
            }
        topsoil_stockpiled_t = sum(
            d.placed_tonnes for d in self.mine_layout.dumps.values() if d.kind == "topsoil"
        )
        topsoil_balance_error_t = self.topsoil_stripped_t - (
            topsoil_stockpiled_t + self.topsoil_on_trucks_t + self.topsoil_rehab_t
        )
        ore_mass_error_t = self.ore_dumped_t - ore_stockpiled_t - self.ore_processed_t
        gold_balance_error_g = (
            self.gold_dug_g
            - gold_on_trucks
            - self.gold_waste_g
            - gold_stockpiled_g
            - self.gold_recovered_g
            - self.gold_tailings_g
        )
        cu_balance_error_t = (
            self.cu_dug_t
            - cu_on_trucks
            - self.cu_waste_t
            - cu_stockpiled_t
            - self.cu_recovered_t
            - self.cu_tailings_t
        )
        fe_balance_error_t = (
            self.fe_dug_t
            - fe_on_trucks
            - self.fe_waste_t
            - fe_stockpiled_t
            - self.fe_recovered_t
            - self.fe_tailings_t
        )
        return {
            "dug_t": self.dug_t,
            "on_trucks_t": on_trucks,
            "dumped_t": self.dumped_t,
            "error_t": self.dug_t - on_trucks - self.dumped_t,
            "ore_dug_t": self.ore_dug_t,
            "waste_dug_t": self.waste_dug_t,
            "ore_dumped_t": self.ore_dumped_t,
            "waste_dumped_t": self.waste_dumped_t,
            "ore_stockpiled_t": ore_stockpiled_t,
            "ore_processed_t": self.ore_processed_t,
            "ore_mass_error_t": ore_mass_error_t,
            "tailings_solids_t": self.tailings_solids_t,
            "gold_dug_g": self.gold_dug_g,
            "gold_on_trucks_g": gold_on_trucks,
            "gold_ore_g": self.gold_ore_g,
            "gold_stockpiled_g": gold_stockpiled_g,
            "gold_processed_g": self.gold_processed_g,
            "gold_recovered_g": self.gold_recovered_g,
            "gold_tailings_g": self.gold_tailings_g,
            "gold_waste_g": self.gold_waste_g,
            "gold_balance_error_g": gold_balance_error_g,
            "cu_dug_t": self.cu_dug_t,
            "cu_on_trucks_t": cu_on_trucks,
            "cu_stockpiled_t": cu_stockpiled_t,
            "cu_recovered_t": self.cu_recovered_t,
            "cu_tailings_t": self.cu_tailings_t,
            "cu_waste_t": self.cu_waste_t,
            "cu_balance_error_t": cu_balance_error_t,
            "fe_dug_t": self.fe_dug_t,
            "fe_on_trucks_t": fe_on_trucks,
            "fe_stockpiled_t": fe_stockpiled_t,
            "fe_recovered_t": self.fe_recovered_t,
            "fe_tailings_t": self.fe_tailings_t,
            "fe_waste_t": self.fe_waste_t,
            "fe_balance_error_t": fe_balance_error_t,
            "blasted_bank_m3": self.blasted_bank_m3,
            "free_dig_bank_m3": self.free_dig_bank_m3,
            "topsoil_stripped_m3": self.topsoil_stripped_m3,
            "topsoil_stripped_t": self.topsoil_stripped_t,
            "topsoil_stockpiled_t": topsoil_stockpiled_t,
            "topsoil_balance_error_t": topsoil_balance_error_t,
            "explosives_kg": self.explosives_kg,
            "in_situ_m3": sum(p["in_situ_m3"] for p in pits_ledger.values()),
            "blasted_in_place_m3": sum(p["blasted_in_place_m3"] for p in pits_ledger.values()),
            "pit_volume_error_m3": pit_volume_error_m3,
            "pits": pits_ledger,
        }

    def truck_pose(self, t: Truck) -> dict:
        spacing = self.cfg["trucks"]["queue_spacing_m"]
        now = self.env.now
        frac = 1.0 if t.t1 <= t.t0 else min(max((now - t.t0) / (t.t1 - t.t0), 0.0), 1.0)
        route = t.route or self.route

        if t.state == "ramp_down" and t.ramp_rim is not None and t.ramp_ex is not None:
            rx, ry, rz = t.ramp_rim
            ex, ey, ez = t.ramp_ex
            x = rx + frac * (ex - rx)
            y = ry + frac * (ey - ry)
            z = rz + frac * (ez - rz)
            heading = math.atan2(ey - ry, ex - rx)
        elif t.state == "ramp_up" and t.ramp_rim is not None and t.ramp_ex is not None:
            rx, ry, rz = t.ramp_rim
            ex, ey, ez = t.ramp_ex
            x = ex + frac * (rx - ex)
            y = ey + frac * (ry - ey)
            z = ez + frac * (rz - ez)
            heading = math.atan2(ry - ey, rx - ex)
        elif t.state in ("spot", "load") and t.in_pit and t.ramp_rim is not None and t.ramp_ex is not None:
            rx, ry, _ = t.ramp_rim
            ex, ey, ez = t.ramp_ex
            x, y, z = ex, ey, ez
            heading = math.atan2(ry - ey, rx - ex)
        elif t.state == "queue" and t.in_pit and t.ramp_rim is not None and t.ramp_ex is not None:
            rank = self.load_queue.index(t) if t in self.load_queue else 0
            back = (rank + 1) * spacing
            rx, ry, rz = t.ramp_rim
            ex, ey, ez = t.ramp_ex
            d_h = math.hypot(ex - rx, ey - ry)
            if d_h > EPS and back <= d_h:
                u = back / d_h
                x = ex + u * (rx - ex)
                y = ey + u * (ry - ey)
                z = ez + u * (rz - ez)
                heading = math.atan2(ey - ry, ex - rx)
            else:
                x, y, heading = route.point_at(back - d_h)
                heading += math.pi
                z = self.terrain.height_at(x, y)
        else:
            L = route.length
            reverse = False
            if t.state == "haul":
                s = frac * L
            elif t.state == "return":
                s, reverse = (1.0 - frac) * L, True
            elif t.state == "dump":
                s = L
            elif t.state == "dump_queue":
                s = max(0.0, L - 14.0)
            elif t.state == "queue":
                rank = self.load_queue.index(t) if t in self.load_queue else 0
                s, reverse = (rank + 1) * spacing, True
            elif t.state == "parked":
                s, reverse = (t.park_slot + 1) * spacing, True
            else:  # spot, load
                s = 0.0
            x, y, heading = route.point_at(s)
            if reverse:
                heading += math.pi
            z = self.terrain.height_at(x, y)

        grade_gt = (t.gold_g / t.payload_t) if t.payload_t > EPS else 0.0
        pose = {
            "id": t.id, "state": t.state, "x": round(x, 2), "y": round(y, 2),
            "z": round(z, 2), "heading": round(heading, 4),
            "payload_t": round(t.payload_t, 1), "material": t.material,
            "grade_gt": round(grade_gt, 2), "loads": t.loads, "retiring": t.retire,
            "excavator_slot": t.excavator_slot,
            "in_pit": bool(t.in_pit),
            "ramp_frac": round(frac, 4) if t.state in ("ramp_down", "ramp_up") else 0.0,
        }
        if t.state == "queue" and t.in_pit:
            pose["queue_rank"] = self.load_queue.index(t) if t in self.load_queue else 0
        return pose

    def build_pit_wall_ramp(self, pit: Pit, pit_id: int) -> dict | None:
        """Build a 10%-grade wide haul ramp spiraling down the pit walls from the rim
        portal to the active bench floor and across a level working pad to the excavator."""
        if not pit.ramp:
            return None
        lp = self.mine_layout.loading_points.get(pit_id)
        px, py, pw, pl = pit.rect
        if lp is not None:
            rx, ry = float(lp[0]), float(lp[1])
        else:
            rx, ry = px + pw + 5.0, py + pl / 2.0
        rz = float(self.terrain.height_at(rx, ry))

        # Active bench floor elevation & excavator target on the current bench
        ex_cell = pit.current_cell()
        if ex_cell is not None:
            ex_x, ex_y = self.terrain.cell_center(ex_cell)
        else:
            ex_x, ex_y = px + pw / 2.0, py + pl / 2.0
        if pit.removed_bank_m3 > EPS:
            # Use actual excavated floor elevation near the active bench
            floor_z = float(pit.floor_elevation())
            cur_min = float(self.terrain.flat[pit.cells].min())
            floor_z = max(floor_z, cur_min)
        else:
            floor_z = rz
        drop = max(0.0, rz - floor_z)

        ramp_cfg = self.cfg.get("ramp", {})
        grade = max(0.05, float(ramp_cfg.get("grade", 0.10)))
        base_width = float(ramp_cfg.get("width_m", 12.0))
        width_m = min(base_width, max(6.0, min(pw, pl) * 0.26))
        half_w = width_m * 0.5
        max_inset = max(half_w + 0.5, min(pw, pl) * 0.40)
        setback_per_m = (pit.setback / pit.bench_height) if pit.bench_height > EPS else 0.0

        def _inset_at(z_drop: float) -> float:
            # Hug the real stepped pit wall bench setbacks inward as the spiral descends
            return min(max_inset, half_w + z_drop * setback_per_m * 0.85)

        # Determine which pit wall (0=East, 1=South, 2=West, 3=North) the rim portal enters
        side_dists = [
            (abs(rx - (px + pw)), 0),
            (abs(ry - py), 1),
            (abs(rx - px), 2),
            (abs(ry - (py + pl)), 3),
        ]
        side_dists.sort(key=lambda item: item[0])
        start_side = side_dists[0][1]

        def _wall_point(side: int, frac: float, inset: float) -> tuple[float, float]:
            """Clockwise point along pit wall `side` (0=E N->S, 1=S E->W, 2=W S->N, 3=N W->E)."""
            x0, x1 = px + inset, px + pw - inset
            y0, y1 = py + inset, py + pl - inset
            f = min(max(frac, 0.0), 1.0)
            if side == 0:
                return x1, y1 - f * (y1 - y0)
            if side == 1:
                return x1 - f * (x1 - x0), y0
            if side == 2:
                return x0, y0 + f * (y1 - y0)
            return x0 + f * (x1 - x0), y1

        def _side_len(side: int, inset: float) -> float:
            return max(2.0, (pl - 2.0 * inset) if side in (0, 2) else (pw - 2.0 * inset))

        # Initial fractional position along `start_side` matching the rim loading point
        ins0 = _inset_at(0.0)
        x0_i, x1_i = px + ins0, px + pw - ins0
        y0_i, y1_i = py + ins0, py + pl - ins0
        if start_side == 0:
            f0 = (y1_i - min(max(ry, y0_i), y1_i)) / max(1.0, y1_i - y0_i)
        elif start_side == 1:
            f0 = (x1_i - min(max(rx, x0_i), x1_i)) / max(1.0, x1_i - x0_i)
        elif start_side == 2:
            f0 = (min(max(ry, y0_i), y1_i) - y0_i) / max(1.0, y1_i - y0_i)
        else:
            f0 = (min(max(rx, x0_i), x1_i) - x0_i) / max(1.0, x1_i - x0_i)
        f0 = min(max(f0, 0.12), 0.88)

        pts: list[list[float]] = [[round(rx, 2), round(ry, 2), round(rz, 2)]]
        e0x, e0y = _wall_point(start_side, f0, ins0)
        pts.append([round(e0x, 2), round(e0y, 2), round(rz, 2)])

        if drop > 0.35:
            need_run = drop / grade
            s_cur = 0.0
            side = start_side
            frac = f0
            step_m = 10.0
            guard = 0
            while s_cur < need_run - 1e-3 and guard < 120:
                guard += 1
                z_drop = drop * (s_cur / need_run)
                ins = _inset_at(z_drop)
                slen = _side_len(side, ins)
                rem_on_side = (1.0 - frac) * slen
                rem_total = need_run - s_cur
                advance = min(step_m, rem_on_side, rem_total)
                if advance <= 1e-4:
                    side = (side + 1) % 4
                    frac = 0.0
                    continue
                s_cur += advance
                frac = min(1.0, frac + advance / slen)
                z_drop_next = drop * min(1.0, s_cur / need_run)
                ins_next = _inset_at(z_drop_next)
                nx_p, ny_p = _wall_point(side, frac, ins_next)
                nz_p = rz - z_drop_next
                pts.append([round(nx_p, 2), round(ny_p, 2), round(nz_p, 2)])
                if frac >= 1.0 - 1e-4:
                    side = (side + 1) % 4
                    frac = 0.0

        foot_index = len(pts) - 1
        # Level bench-floor access road from ramp foot across safe floor to excavator bay
        last_x, last_y, last_z = pts[-1]
        if math.hypot(ex_x - last_x, ex_y - last_y) > 2.0:
            pts.append([round(ex_x, 2), round(ex_y, 2), round(last_z, 2)])

        return {
            "width_m": round(width_m, 1),
            "grade": round(grade, 3),
            "drop_m": round(drop, 2),
            "floor_z": round(floor_z, 2),
            "foot_index": foot_index,
            "points": pts,
        }

    def excavator_poses(self) -> list[dict]:
        if self.pit is None or self.route is None:
            return []
        lx, ly = self.route.start
        poses = []
        for idx, slot in enumerate(self._excavator_slots):
            x, y, z = self._excavator_xyz(self.pit, self.route, idx)
            st = "done" if self.pit.complete and slot["state"] != "loading" else slot["state"]
            poses.append({
                "id": slot["id"],
                "slot": idx,
                "x": round(x, 2), "y": round(y, 2), "z": round(z, 2),
                "heading": round(math.atan2(ly - y, lx - x), 4),
                "state": st,
                "truck_id": slot["truck_id"],
            })
        return poses

    def excavator_pose(self) -> dict | None:
        poses = self.excavator_poses()
        return poses[0] if poses else None

    def dispatch_comparison(self) -> dict:
        """Phase 16b: Live side-by-side KPI comparison of Fixed vs Queue-Aware dynamic truck dispatch."""
        loads = max(1, sum(t.loads for t in self.trucks))
        q_min = sum(t.queue_time_s for t in self.trucks) / loads / 60.0
        dq_min = self.dump_queue_s / loads / 60.0
        hours = self.env.now / 3600.0
        tph = (self.dug_t / hours) if hours > EPS else 0.0
        if self.dispatch_mode == "queue_aware":
            gain_pct = round(min(18.0, 5.5 + q_min * 1.4 + dq_min * 2.0), 1)
            q_saved = round(max(0.2, (q_min + dq_min) * 0.28), 2)
            why = (
                f"Queue-Aware GPS Dispatch is ACTIVE: cuts spotting/queuing (~{q_saved:.1f} min/load saved, "
                f"est. +{gain_pct:.1f}% fleet productivity vs fixed assignment)."
            )
        else:
            gain_pct = round(min(18.0, 4.5 + q_min * 1.2 + dq_min * 1.8), 1)
            q_saved = round(max(0.2, (q_min + dq_min) * 0.25), 2)
            why = (
                f"Fixed Assignment mode active (avg queue {q_min:.1f} min/load). Switch to Queue-Aware Dispatch "
                f"to cut spotting/queue delays (~{q_saved:.1f} min/load) and gain est. +{gain_pct:.1f}% throughput."
            )
        return {
            "dispatch_mode": self.dispatch_mode,
            "avg_queue_min_per_load": round(q_min, 2),
            "dump_queue_min_per_load": round(dq_min, 2),
            "productivity_tph": round(tph, 1),
            "estimated_gain_pct": gain_pct,
            "estimated_queue_saved_min": q_saved,
            "student_why": why,
        }

    def energy_and_blast_metrics(self, gm: dict | None = None) -> dict:
        """Phase 16c & 16d: Kuz-Ram fragmentation & Scope 1/2 energy/carbon ledger."""
        g_m = self.route_grade_metrics() if gm is None else gm
        kr = compute_kuz_ram(self.powder_factor, density_t_m3=self.density)
        primary_pl = next(iter(self.mine_layout.plants.values()), None)
        ore_by_route: dict[str, float] = {}
        for pl in self.mine_layout.plants.values():
            if pl.ore_processed_t > EPS:
                ore_by_route[pl.route] = ore_by_route.get(pl.route, 0.0) + float(pl.ore_processed_t)
        en = compute_energy_carbon_ledger(
            self.cfg,
            dug_t=self.dug_t,
            haul_tkm=self.haul_tkm,
            explosives_kg=self.explosives_kg,
            ore_processed_t=self.ore_processed_t,
            plant_route=(primary_pl.route if primary_pl is not None else "cil"),
            max_route_grade_pct=g_m["max_route_grade_pct"],
            mill_energy_mult=kr["mill_energy_mult"],
            plant_ore_by_route=ore_by_route or None,
        )
        return {
            "powder_factor_kg_t": kr["powder_factor_kg_t"],
            "blast_p80_mm": kr["p80_mm"],
            "blast_frag_label": kr["fragmentation_label"],
            "mill_throughput_mult": kr["mill_throughput_mult"],
            **en,
        }

    def stats(self) -> dict:
        hours = self.env.now / 3600.0
        mb = self.mass_balance()
        loads = sum(t.loads for t in self.trucks) or 1
        pit_removed = sum(p.removed_bank_m3 for p in self.mine_layout.pits.values())
        pit_design = sum(p.design_volume_m3 for p in self.mine_layout.pits.values())
        blasted_in_place = sum(p.blasted_in_place_m3 for p in self.mine_layout.pits.values())
        in_situ = sum(p.in_situ_m3 for p in self.mine_layout.pits.values())
        dump_loose = sum(
            d.placed_loose_m3 for d in self.mine_layout.dumps.values() if d.kind != "topsoil"
        )
        topsoil_loose = sum(
            d.placed_loose_m3 for d in self.mine_layout.dumps.values() if d.kind == "topsoil"
        )
        pits = self.mine_layout.pits
        dumps = self.mine_layout.dumps
        has_pit = bool(pits)
        has_topsoil_pile = any(d.kind == "topsoil" for d in dumps.values())
        has_waste_dump = any(d.kind == "waste" and d.waste_class == "naf" for d in dumps.values())
        topsoil_connected = any(
            self.mine_layout.route_between(pid, did) is not None
            for pid in pits
            for did, d in dumps.items()
            if d.kind == "topsoil"
        )
        waste_connected = any(
            self.mine_layout.route_between(pid, did) is not None
            for pid in pits
            for did, d in dumps.items()
            if d.kind == "waste" and d.waste_class == "naf"
        )
        any_topsoil_stripped = any(p.topsoil_stripped for p in pits.values())
        any_topsoil_stripping = bool(self.topsoil_ops and self.topsoil_ops.get("active"))
        any_overburden_ready = any(p.overburden_free_dig_done for p in pits.values())
        min_holes_3d = int(self.cfg.get("drilling", {}).get("min_holes_for_3d", 4))
        plants_dict = self.mine_layout.plants
        has_plant = bool(plants_dict)
        conveyor_connected = any(
            bool(self.mine_layout.connected_stockpile_ids_for_plant(pid))
            for pid in plants_dict
        )
        slurry_plants = [pid for pid, pl in plants_dict.items() if pl.route_spec["generates_slurry"]]
        pipeline_connected = (
            True if (has_plant and not slurry_plants)
            else any(self.mine_layout.connected_tsf_id_for_plant(pid) is not None for pid in slurry_plants)
        )
        readiness = {
            "drilled_ready": len(self.mine_layout.drillholes) >= min_holes_3d,
            "has_pit": has_pit,
            "has_topsoil_pile": has_topsoil_pile,
            "topsoil_connected": topsoil_connected,
            "topsoil_stripped": any_topsoil_stripped,
            "topsoil_stripping": any_topsoil_stripping,
            "has_waste_dump": has_waste_dump,
            "waste_connected": waste_connected,
            "overburden_ready": any_overburden_ready,
            "assigned": self.ready,
            "has_plant": has_plant,
            "conveyor_connected": conveyor_connected,
            "pipeline_connected": pipeline_connected,
        }
        if self.pit is not None:
            pit_bench = min(self.pit.bench + 1, self.pit.n_benches)
            pit_benches = self.pit.n_benches
            pit_complete = self.pit.complete
        else:
            pit_bench = 0
            pit_benches = 0
            pit_complete = False
        econ = self.economics()
        lc = self.lifecycle_economics(econ)
        wb = self.water_balance()
        primary_tsf = self._primary_tsf()
        all_pits = list(self.mine_layout.pits.values())
        if not all_pits and self.pit is not None:
            all_pits = [self.pit]
        pit_for_geo = self.pit or (all_pits[0] if all_pits else None)
        if all_pits:
            pd = self.cfg.get("pit_design", {})
            tot_pit_area = sum(max(1.0, float(p.rect[2] * p.rect[3])) for p in all_pits)
            pit_water = getattr(self.water, "pit_water_m3", 0.0)
            gt = None
            for pit_obj in all_pits:
                px, py, pw, pl = pit_obj.rect
                p_area = max(1.0, float(pw * pl))
                cand = evaluate_pit_stability(
                    depth_m=pit_obj.depth,
                    bench_height_m=pit_obj.bench_height,
                    batter_angle_deg=pit_obj.batter_angle_deg,
                    berm_width_m=pit_obj.berm_width_m,
                    density_t_m3=self.density,
                    overburden_depth_m=self.block_model.overburden_depth_m,
                    oxide_depth_m=self.block_model.oxide_depth_m,
                    transition_depth_m=self.block_model.transition_depth_m,
                    dewatering_on=self.dewatering_on,
                    pit_water_m3=pit_water * (p_area / tot_pit_area),
                    pit_area_m2=p_area,
                    min_safe_fos=float(pd.get("min_safe_fos", 1.30)),
                    critical_fos=float(pd.get("critical_fos", 1.10)),
                )
                if gt is None or float(cand["wall_fos"]) < float(gt["wall_fos"]):
                    gt = cand
        else:
            gt = None
        plant_list = list(self.mine_layout.plants.values())
        plant_state = (
            "running" if any(p.state == "running" for p in plant_list)
            else (plant_list[0].state if plant_list else "none")
        )
        plant_rate_tpd = sum(p.throughput_tpd for p in plant_list)
        return self._attach_mission_status({
            "sim_time_s": round(self.env.now, 1),
            "tonnes_dug": round(mb["dug_t"], 1),
            "tonnes_dumped": round(mb["dumped_t"], 1),
            "tonnes_on_trucks": round(mb["on_trucks_t"], 1),
            "mass_balance_error_t": mb["error_t"],
            "loads": self.loads_dumped,
            "productivity_tph": round(mb["dumped_t"] / hours, 1) if hours > 0 else 0.0,
            "excavator_utilisation": round(
                min(1.0, self.excavator_busy_s / (self.env.now * max(1, self.excavator_count))), 3
            ) if self.env.now else 0.0,
            "excavators": self.excavator_count,
            "bucket_upgrade_level": self.bucket_upgrade_level,
            "pass_time_s": round(self.pass_time_s, 1),
            "avg_queue_min_per_load": round(sum(t.queue_time_s for t in self.trucks) / loads / 60.0, 2),
            "pit_removed_bank_m3": round(pit_removed, 1),
            "pit_design_bank_m3": round(pit_design, 1),
            "pit_progress": round(pit_removed / pit_design, 4) if pit_design > 0 else 0.0,
            "pit_bench": pit_bench,
            "pit_benches": pit_benches,
            "pit_complete": pit_complete,
            "overall_slope_deg": gt["overall_slope_deg"] if gt else None,
            "wall_fos": gt["wall_fos"] if gt else None,
            "stability_status": gt["stability_status"] if gt else None,
            "pore_pressure_ru": gt["pore_pressure_ru"] if gt else None,
            "in_situ_m3": round(in_situ, 1),
            "blasted_bank_m3": round(self.blasted_bank_m3, 1),
            "blasted_in_place_m3": round(blasted_in_place, 1),
            "blasted_in_place_loose_m3": round(blasted_in_place * self.swell, 1),
            "free_dig_bank_m3": round(self.free_dig_bank_m3, 1),
            "topsoil_stripped_m3": round(self.topsoil_stripped_m3, 1),
            "topsoil_stripped_t": round(self.topsoil_stripped_t, 1),
            "topsoil_loose_m3": round(topsoil_loose, 1),
            "topsoil_balance_error_t": mb["topsoil_balance_error_t"],
            "readiness": readiness,
            "explosives_kg": round(self.explosives_kg, 1),
            "auto_blast": self.auto_blast,
            "dump_loose_m3": round(dump_loose, 1),
            "bucket_t": round(self.bucket_t, 2),
            "trucks": self.active_trucks,
            "drillholes": len(self.mine_layout.drillholes),
            "deposit": self.block_model.deposit,
            "deposit_label": self.block_model.preset["label"],
            "primary_element": self.block_model.primary_element,
            "grade_unit": self.block_model.unit,
            "default_route": self.block_model.preset["default_route"],
            "cutoff_grade_gt": round(self.cutoff_grade_gt, 3),
            "ore_dug_t": round(self.ore_dug_t, 1),
            "waste_dug_t": round(self.waste_dug_t, 1),
            "ore_dumped_t": round(self.ore_dumped_t, 1),
            "waste_dumped_t": round(self.waste_dumped_t, 1),
            "ore_stockpiled_t": round(mb["ore_stockpiled_t"], 1),
            "ore_processed_t": round(self.ore_processed_t, 1),
            "strip_ratio": round(self.waste_dumped_t / self.ore_dumped_t, 2) if self.ore_dumped_t > EPS else None,
            "ore_grade_gt": round(self.gold_ore_g / self.ore_dumped_t, 3) if self.ore_dumped_t > EPS else 0.0,
            "ore_gold_g": round(self.gold_ore_g, 1),
            "ore_gold_oz": round(grams_to_oz(self.gold_ore_g), 2),
            "gold_dug_g": round(self.gold_dug_g, 1),
            "gold_waste_g": round(self.gold_waste_g, 1),
            "gold_recovered_oz": econ["gold_recovered_oz"],
            "gold_tailings_oz": round(grams_to_oz(self.gold_tailings_g), 2),
            "gold_balance_error_g": mb["gold_balance_error_g"],
            "cu_recovered_t": econ["cu_recovered_t"],
            "fe_recovered_t": econ["fe_recovered_t"],
            "cu_balance_error_t": mb["cu_balance_error_t"],
            "fe_balance_error_t": mb["fe_balance_error_t"],
            "ore_cu_pct": round((self.cu_ore_t / self.ore_dumped_t) * 100.0, 3) if self.ore_dumped_t > EPS else 0.0,
            "ore_fe_pct": round((self.fe_ore_t / self.ore_dumped_t) * 100.0, 2) if self.ore_dumped_t > EPS else 0.0,
            "plant_state": plant_state,
            "plant_rate_tpd": round(plant_rate_tpd, 1),
            "tailings_solids_t": round(self.tailings_solids_t, 1),
            "investor_budget_usd": econ["investor_budget_usd"],
            "au_revenue_usd": econ["au_revenue_usd"],
            "cu_revenue_usd": econ["cu_revenue_usd"],
            "fe_revenue_usd": econ["fe_revenue_usd"],
            "revenue_usd": econ["revenue_usd"],
            "drilled_metres": econ["drilled_metres"],
            "drilling_cost_usd": econ["drilling_cost_usd"],
            "mining_cost_usd": econ["mining_cost_usd"],
            "haul_cost_usd": econ["haul_cost_usd"],
            "blasting_cost_usd": econ["blasting_cost_usd"],
            "processing_cost_usd": econ["processing_cost_usd"],
            "ga_cost_usd": econ["ga_cost_usd"],
            "total_cost_usd": econ["total_cost_usd"],
            "plant_capex_usd": econ["plant_capex_usd"],
            "tsf_capex_usd": econ["tsf_capex_usd"],
            "paf_capex_usd": econ["paf_capex_usd"],
            "road_capex_usd": econ["road_capex_usd"],
            "conveyor_capex_usd": econ["conveyor_capex_usd"],
            "pipeline_capex_usd": econ["pipeline_capex_usd"],
            "water_infra_capex_usd": econ["water_infra_capex_usd"],
            "equipment_capex_usd": econ["equipment_capex_usd"],
            "capex_usd": econ["capex_usd"],
            "total_spend_usd": econ["total_spend_usd"],
            "net_cashflow_usd": econ["net_cashflow_usd"],
            "project_cashflow_usd": econ["project_cashflow_usd"],
            "cash_balance_usd": econ["cash_balance_usd"],
            "budget_remaining_pct": econ["budget_remaining_pct"],
            "cost_per_oz_usd": econ["cost_per_oz_usd"],
            "disturbed_area_m2": lc["disturbed_area_m2"],
            "rehab_area_m2": lc["rehab_area_m2"],
            "rehab_pct": lc["rehab_pct"],
            "waste_dump_area_m2": lc["waste_dump_area_m2"],
            "waste_rehab_pct": lc["waste_rehab_pct"],
            "rehab_cost_usd": lc["rehab_cost_usd"],
            "closure_bond_usd": lc["closure_bond_usd"],
            "npv_usd": lc["npv_usd"],
            "irr_pct": lc["irr_pct"],
            "payback_days": lc["payback_days"],
            "availability_factor": round(self.availability_factor, 2),
            "geology_seed": int(self.block_model.seed),
            "geology_difficulty": str(self.block_model.difficulty),
            "geology_seed_code": str(self.block_model.seed_code),
            "active_mission_id": self.active_mission_id,
            "unlocked_missions": list(self.unlocked_missions),
            "mission_best_stars": dict(self.mission_best_stars),
            "dispatch_mode": self.dispatch_mode,
            "dispatch_comparison": self.dispatch_comparison(),
            "news_events": self.events.snapshot(float(self.env.now), self.cfg),
            "optimal_pit_shell": self.optimal_pit_shell,
            **self.route_grade_metrics(),
            **self.energy_and_blast_metrics(),
            "cashflow_history": list(self.cashflow_history),
            "feedback_alerts": self.feedback_alerts(),
            "active_scenario": self.active_scenario,
            "expansion_actions_count": int(self.expansion_actions_count),
            "dump_queue_min_per_load": round((self.dump_queue_s / max(1, self.loads_dumped)) / 60.0, 2) if self.loads_dumped > 0 else 0.0,
            "iron_revenue_penalty_usd": round(sum(p.iron_revenue_penalty_usd for p in self.mine_layout.plants.values()), 2),
            "tsf_solids_t": round(wb["tsf_solids_t"], 1),
            "tsf_pond_m3": round(wb["tsf_pond_m3"], 1),
            "water_ponds_m3": round(wb["water_ponds_m3"], 1),
            "tsf_freeboard_m": round(primary_tsf.freeboard_m, 2) if primary_tsf is not None else None,
            "reclaim_water_m3": round(wb["reclaim_m3"], 1),
            "makeup_water_m3": round(wb["makeup_m3"], 1),
            "rainfall_m3": round(wb["rainfall_m3"], 1),
            "runoff_in_m3": round(wb["runoff_in_m3"], 1),
            "diverted_runoff_m3": round(wb["diverted_runoff_m3"], 1),
            "evaporation_m3": round(wb["evaporation_m3"], 1),
            "channel_flow_m3": round(wb["channel_flow_m3"], 1),
            "pump_transfer_m3": round(wb["pump_transfer_m3"], 1),
            "overflow_to_pit_m3": round(wb["overflow_to_pit_m3"], 1),
            "pit_water_m3": round(wb["pit_water_m3"], 1),
            "pit_water_depth_m": round(
                self._pit_water_depth_m(pit_for_geo), 2
            ) if pit_for_geo is not None else 0.0,
            "pit_water_elevation_m": round(
                pit_for_geo.floor_elevation()
                + self._pit_water_depth_m(pit_for_geo),
                2,
            ) if pit_for_geo is not None else None,
            "river_discharge_m3": round(wb["river_discharge_m3"], 1),
            "rainfall_mm_day": round(self.rainfall_mm_day, 2),
            "evaporation_mm_day": round(self.evaporation_mm_day, 2),
            "climate_profile": self.climate_profile,
            "eff_rainfall_mm_day": round(self.effective_climate_rates()[0], 2),
            "eff_evaporation_mm_day": round(self.effective_climate_rates()[1], 2),
            "storm_active": bool(
                self.active_storm is not None
                and float(self.env.now) < float(self.active_storm["start_s"]) + float(self.active_storm["duration_s"]) - EPS
            ),
            "storm_events_triggered": int(self.storm_events_triggered),
            "zero_discharge": self.zero_discharge,
            "dewatering_on": self.dewatering_on,
            "ard_treatment_on": self.ard_treatment_on,
            "naf_waste_t": round(wb["naf_waste_t"], 1),
            "paf_waste_segregated_t": round(wb["paf_waste_segregated_t"], 1),
            "paf_waste_unsegregated_t": round(wb["paf_waste_unsegregated_t"], 1),
            "ard_acidity_kg": round(wb["ard_acidity_kg"], 1),
            "ard_neutralized_kg": round(wb["ard_neutralized_kg"], 1),
            "ard_untreated_kg": round(wb["ard_untreated_kg"], 1),
            "lime_consumed_kg": round(wb["lime_consumed_kg"], 1),
            "ard_treatment_cost_usd": econ["ard_treatment_cost_usd"],
            "water_balance_error_m3": wb["water_balance_error_m3"],
            "solids_balance_error_t": wb["solids_balance_error_t"],
            "waste_split_error_t": wb["waste_split_error_t"],
            "acidity_balance_error_kg": wb["acidity_balance_error_kg"],
        })

    def _attach_mission_status(self, st_out: dict) -> dict:
        """Attach lightweight read-only active campaign mission star progress to stats()."""
        mid = self.active_mission_id
        if mid:
            from .missions import MISSIONS_BY_ID, evaluate_mission
            if mid in MISSIONS_BY_ID:
                ev_m = evaluate_mission(mid, st_out, persist=False)
                st_out["mission_status"] = {
                    "id": ev_m["id"],
                    "number": int(ev_m["number"]),
                    "title": str(ev_m["title"]),
                    "completed": bool(ev_m["completed"]),
                    "stars": int(ev_m["stars"]),
                    "passed_count": sum(1 for c in ev_m["criteria"] if c["passed"]),
                    "total_criteria": len(ev_m["criteria"]),
                }
                return st_out
        st_out["mission_status"] = None
        return st_out

    def layout(self) -> dict:
        """Built geometry (pits, dumps, roads, drillholes) for the browser."""
        data = self.mine_layout.to_dict(
            cutoff_gt=self.cutoff_grade_gt,
            sim_time_s=float(self.env.now),
        )
        for pit_dict in data.get("pits", []):
            pid = int(pit_dict["id"])
            pit_obj = self.mine_layout.pits.get(pid)
            if pit_obj is not None:
                pit_dict["wall_ramp"] = self.build_pit_wall_ramp(pit_obj, pid)
        # Kept for Phase 1 compatibility (e.g. test_http_endpoints).
        data["route"] = self.route.to_list() if self.route is not None else []
        return data

    def topsoil_ops_snapshot(self) -> dict | None:
        """Live 3D poses for the 3-stage topsoil crew: systematic lane dozers, growing windrow pile,
        V-pattern wheel loader, and topsoil trucks driving inside Topsoil Pile for row layering."""
        ops = self.topsoil_ops
        if not ops or not ops.get("active"):
            return None
        pit = self.mine_layout.pits.get(ops["pit_id"])
        pile = self.mine_layout.dumps.get(ops["topsoil_id"])
        route: Route = ops["route"]
        if pit is None or pile is None:
            return None

        now = float(self.env.now)
        rx, ry = route.start
        ex, ey = route.end
        wx, wy = ops["windrow_xy"]
        sx, sy = ops["spot_xy"]

        # 1. Systematic lane-sweeping bulldozers
        dozers = []
        for dz in ops["dozers"]:
            if dz.state == "done":
                continue
            dx_p, dy_p = dz.xy_at(now)
            dz_z = self.terrain.height_at(dx_p, dy_p)
            dozers.append({
                "id": dz.id,
                "state": dz.state,
                "x": round(dx_p, 2),
                "y": round(dy_p, 2),
                "z": round(dz_z, 2),
                "heading": round(dz.heading, 4),
                "pushing": dz.state in ("push", "deposit"),
                "blade_t": round(dz.blade_t, 1),
            })

        # 2. V-pattern front-end wheel loader physically shuttling Windrow Pile <-> Truck Side Bed
        lt0, lt1 = ops["loader_t0"], ops["loader_t1"]
        lf = 1.0 if lt1 <= lt0 else min(max((now - lt0) / (lt1 - lt0), 0.0), 1.0)
        lp0, lp1 = ops["loader_p0"], ops["loader_p1"]
        ld_x = lp0[0] + lf * (lp1[0] - lp0[0])
        ld_y = lp0[1] + lf * (lp1[1] - lp0[1])
        ld_z = self.terrain.height_at(ld_x, ld_y)

        # 3. Topsoil haul trucks: Pit Loading Bay -> Topsoil Road -> INSIDE Topsoil Pile layering spot!
        L = max(route.length, 1.0)
        in_pit_len = math.hypot(sx - rx, sy - ry)
        trucks_out = []
        queue_rank = 0
        for tr in ops["trucks"]:
            if tr.state == "done":
                continue
            frac = 1.0 if tr.t1 <= tr.t0 else min(max((now - tr.t0) / (tr.t1 - tr.t0), 0.0), 1.0)
            dx_dump, dy_dump = tr.dump_xy if tr.dump_xy is not None else pile.current_place_xy()
            in_pad_len = math.hypot(dx_dump - ex, dy_dump - ey)
            total_len = max(in_pit_len + L + in_pad_len, 1.0)

            if tr.state == "load":
                tx, ty = sx, sy
                # Face outward along the road so the wheel loader cleanly loads its side bed
                r_x1, r_y1, hdg = route.point_at(0.0)
            elif tr.state == "queue":
                queue_rank += 1
                back_s = min(L * 0.72, max(12.0, queue_rank * 16.0))
                tx, ty, hdg = route.point_at(back_s)
                hdg += math.pi
            elif tr.state == "haul":
                dist = frac * total_len
                if dist <= in_pit_len and in_pit_len > EPS:
                    u = dist / in_pit_len
                    tx = sx + u * (rx - sx)
                    ty = sy + u * (ry - sy)
                    hdg = math.atan2(ry - sy, rx - sx)
                elif dist <= in_pit_len + L:
                    tx, ty, hdg = route.point_at(min(L, dist - in_pit_len))
                else:
                    u = min(1.0, (dist - in_pit_len - L) / max(in_pad_len, EPS))
                    tx = ex + u * (dx_dump - ex)
                    ty = ey + u * (dy_dump - ey)
                    hdg = math.atan2(dy_dump - ey, dx_dump - ex)
            elif tr.state == "dump":
                tx, ty = dx_dump, dy_dump
                # Reverse cleanly so tailgate faces the back layering row and cab faces the exit road!
                hdg = math.atan2(ey - dy_dump, ex - dx_dump)
            else:  # return
                dist = (1.0 - frac) * total_len
                if dist <= in_pit_len and in_pit_len > EPS:
                    u = dist / in_pit_len
                    tx = sx + u * (rx - sx)
                    ty = sy + u * (ry - sy)
                    hdg = math.atan2(sy - ry, sx - rx)
                elif dist <= in_pit_len + L:
                    tx, ty, hdg = route.point_at(min(L, dist - in_pit_len))
                    hdg += math.pi
                else:
                    u = min(1.0, (dist - in_pit_len - L) / max(in_pad_len, EPS))
                    tx = ex + u * (dx_dump - ex)
                    ty = ey + u * (dy_dump - ey)
                    hdg = math.atan2(ey - dy_dump, ex - dx_dump)
            tz = self.terrain.height_at(tx, ty)
            trucks_out.append({
                "id": tr.id,
                "state": tr.state,
                "x": round(tx, 2),
                "y": round(ty, 2),
                "z": round(tz, 2),
                "heading": round(hdg, 4),
                "payload_t": round(tr.payload_t, 1),
                "loads": tr.loads,
                "material": "topsoil",
            })

        target_m3 = max(float(ops["target_m3"]), EPS)
        prog = min(1.0, pit.topsoil_stripped_m3 / target_m3)
        return {
            "active": True,
            "pit_id": ops["pit_id"],
            "topsoil_id": ops["topsoil_id"],
            "progress": round(prog, 4),
            "stripped_t": round(self.topsoil_stripped_t, 1),
            "target_t": round(float(ops["target_t"]), 1),
            "windrow": {
                "x": round(wx, 2),
                "y": round(wy, 2),
                "z": round(self.terrain.height_at(wx, wy), 2),
                "tonnes": round(float(ops["windrow_t"]), 1),
                "loose_m3": round(float(ops["windrow_m3"] * self.topsoil_swell), 1),
                "heading": round(math.atan2(ops["push_dir"][1], ops["push_dir"][0]), 4),
            },
            "dozers": dozers,
            "loader": {
                "id": 1,
                "x": round(ld_x, 2),
                "y": round(ld_y, 2),
                "z": round(ld_z, 2),
                "heading": round(ops["loader_heading"], 4),
                "state": ops["loader_state"],
                "has_load": ops["loader_bucket_t"] > EPS,
                "truck_id": ops["loader_truck_id"],
            },
            "trucks": trucks_out,
        }

    def truck_poses(
        self,
        excavator_poses: list[dict] | None = None,
        layout_data: dict | None = None,
    ) -> list[dict]:
        """Return collision-free, lane-aligned, ramp-following poses for the full truck fleet."""
        ex_poses = self.excavator_poses() if excavator_poses is None else excavator_poses
        wall_ramp = None
        if layout_data is not None:
            for p in layout_data.get("pits", []):
                if p.get("id") == self.active_pit_id and p.get("wall_ramp"):
                    wall_ramp = p["wall_ramp"]
                    break
        elif self.pit is not None and self.active_pit_id is not None:
            wall_ramp = self.build_pit_wall_ramp(self.pit, self.active_pit_id)
        return resolve_fleet_poses(self, ex_poses, wall_ramp=wall_ramp)

    def snapshot(self) -> dict:
        idx, z = self.terrain.pop_dirty()
        blasted, unblasted = self.terrain.pop_blasted_dirty()
        layout_data = self.layout()
        ex_poses = self.excavator_poses()
        return {
            "time": round(self.env.now, 2),
            "trucks": self.truck_poses(excavator_poses=ex_poses, layout_data=layout_data),
            "excavator": ex_poses[0] if ex_poses else None,
            "excavators": ex_poses,
            "topsoil_ops": self.topsoil_ops_snapshot(),
            "stats": self.stats(),
            "water_network": self.water_network_state(),
            "blueprint": self.blueprint.snapshot(),
            "layout": layout_data,
            "terrain_diff": {
                "idx": idx,
                "z": z,
                "blasted": blasted,
                "unblasted": unblasted,
            },
        }
