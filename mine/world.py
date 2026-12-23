"""The running world: one MineSim plus play/pause and speed, behind a lock.

The browser polls /api/tick with the real seconds elapsed; the world advances
the simulation by real_dt * speed when running. Commands (typed now, agent
tool calls in Phase 2) go through mine.commands, which calls the methods here.
"""
from __future__ import annotations

import base64
import math
import threading


from .config import load_config, merged
from .construction import BlueprintPlan, STAGE_EARLY_WORKS
from .haulage import MineSim
from .layout import MineLayout
from .plant import ProcessingPlant
from .roads import RoadNetwork
from .subsurface import build_orebody_payload
from .terrain import Dump, Pit, Terrain
from .water import TailingsFacility, WaterPond

MAX_CLICKS = 10


class World:
    def __init__(self, cfg: dict | None = None):
        self.base_cfg = cfg or load_config()
        self.lock = threading.RLock()
        self.overrides: dict = {}
        self.scenario = 0
        self.display: dict = {
            "show_drillholes": True,
            "show_drillhole_labels": False,
            "show_labels": False,
            "subsurface_open": False,
            "corelog_open": False,
            "ground_opacity": 0.30,
            "wireframe": False,
            "collapse_dashboard": False,
            "collapse_toolbar": False,
            "collapse_console": False,
        }
        self._ui_actions: list[dict] = []
        self.reset()

    @property
    def layout(self) -> MineLayout:
        return self.sim.mine_layout

    def reset(self, overrides: dict | None = None) -> None:
        with self.lock:
            if overrides is not None:
                for section, values in overrides.items():
                    self.overrides.setdefault(section, {}).update(values)
            self.cfg = merged(self.base_cfg, self.overrides)
            start_mode = self.cfg.get("scenario", {}).get("start", "bare")
            if start_mode == "demo":
                self.sim = MineSim(self.cfg)
            elif start_mode == "bare":
                terrain = Terrain.from_config(self.cfg)
                layout = MineLayout.from_config(self.cfg)
                self.sim = MineSim.from_layout(self.cfg, terrain, layout)
            else:
                raise ValueError(f"Unknown scenario.start mode: {start_mode!r}")
            self.running = False
            self.speed = float(self.cfg["simulation"]["default_speed"])
            self.pending: dict | None = None
            self.clicks: list[list[float]] = []
            self.agent_history: list[dict] = []
            self.scenario += 1

    def restart_simulation(self) -> dict:
        """Rewind simulation to Day 1 (t = 0.0 s, paused) while keeping all built mine components,
        roads, conveyances, water facilities, drillholes, fleet upgrades, and CAPEX intact.

        Terrain returns to untouched pre-mining elevation, pits return to unexcavated (with topsoil
        intact), dumps/stockpiles/TSFs/ponds start empty, and all operating ledgers reset cleanly.
        """
        with self.lock:
            old_sim = self.sim
            old_t = old_sim.terrain
            old_layout = old_sim.mine_layout

            # 1. Restore pristine pre-mining terrain surface
            terrain = Terrain(
                old_t.nx * old_t.cell,
                old_t.ny * old_t.cell,
                old_t.cell,
                float(self.cfg["terrain"]["ground_elevation_m"]),
            )
            terrain.original = old_t.original.copy()
            terrain.heights = old_t.original.copy()
            terrain.blasted[:] = False

            # 2. Rebuild MineLayout with identical infrastructure footprints at t = 0
            old_rn = old_layout.roads
            rn = RoadNetwork(snap_m=old_rn.snap_m)
            rn.nodes = {nid: (float(pt[0]), float(pt[1])) for nid, pt in old_rn.nodes.items()}
            rn.adj = {nid: {o: float(w) for o, w in nbrs.items()} for nid, nbrs in old_rn.adj.items()}
            rn.roads = {rid: list(nids) for rid, nids in old_rn.roads.items()}
            rn._next_node_id = old_rn._next_node_id
            rn._next_road_id = old_rn._next_road_id

            layout = MineLayout(
                roads=rn,
                access_m=old_layout.access_m,
            )

            for pid, p in sorted(old_layout.pits.items()):
                lp = old_layout.loading_points.get(pid)
                x, y, w, l = p.rect
                start_xy = lp if lp is not None else (x + w, y + l / 2.0)
                pit = Pit(
                    terrain, x, y, w, l,
                    depth=p.depth,
                    bench_height=p.bench_height,
                    start_xy=start_xy,
                    batter_angle_deg=p.batter_angle_deg,
                    berm_width_m=p.berm_width_m,
                    ramp=p.ramp,
                )
                layout.add_pit(pit, loading_point=lp, pit_id=pid)

            for did, d in sorted(old_layout.dumps.items()):
                tp = old_layout.tip_points.get(did)
                x, y, w, l = d.rect
                tip_xy = tp if tp is not None else (x, y + l / 2.0)
                dump = Dump(
                    terrain, x, y, w, l,
                    lift_height=d.lift_height,
                    tip_xy=tip_xy,
                    kind=d.kind,
                    waste_class=d.waste_class,
                    repose_deg=d.repose_deg,
                    max_lifts=int(d.max_lifts),
                )
                layout.add_dump(dump, tip_point=tp, dump_id=did)

            for plid, pl in sorted(old_layout.plants.items()):
                plant = ProcessingPlant(
                    rect=pl.rect,
                    throughput_tpd=pl.throughput_tpd,
                    recovery=pl.recovery,
                    route=pl.route,
                    unit_cost_usd_t=pl.unit_cost_usd_t,
                )
                layout.add_plant(plant, plant_id=plid)

            for tid, tsf in sorted(old_layout.tsfs.items()):
                x, y, w, l = tsf.rect
                new_tsf = TailingsFacility(
                    terrain, x, y, w, l,
                    dam_height_m=tsf.dam_height_m,
                    min_freeboard_m=tsf.min_freeboard_m,
                )
                new_tsf.target_freeboard_m = tsf.target_freeboard_m
                layout.add_tsf(new_tsf, tsf_id=tid)

            for wpid, wp in sorted(old_layout.water_ponds.items()):
                x, y, w, l = wp.rect
                new_wp = WaterPond(
                    terrain, x, y, w, l,
                    kind=wp.kind,
                    depth_m=wp.depth_m,
                    min_freeboard_m=wp.min_freeboard_m,
                )
                new_wp.target_depth_m = wp.target_depth_m
                layout.add_water_pond(new_wp, pond_id=wpid)

            for cvid, cv in sorted(old_layout.conveyors.items()):
                layout.add_conveyor(
                    int(cv["stockpile_id"]), int(cv["plant_id"]), cv["points"],
                    conveyor_id=cvid,
                )
            for ppid, pp in sorted(old_layout.pipelines.items()):
                layout.add_pipeline(
                    int(pp["plant_id"]), int(pp["tsf_id"]), pp["points"],
                    pipeline_id=ppid,
                )
            for chid, ch in sorted(old_layout.channels.items()):
                layout.add_channel(
                    ch["kind"], ch["points"],
                    source=ch.get("source"), dest=ch.get("dest"),
                    capacity_m3_day=ch.get("capacity_m3_day", 15000.0),
                    channel_id=chid,
                )
            for wppid, wpp in sorted(old_layout.water_pipes.items()):
                layout.add_water_pipe(
                    wpp["points"],
                    source=wpp.get("source"), dest=wpp.get("dest"),
                    capacity_m3_day=wpp.get("capacity_m3_day", 3000.0),
                    pipe_id=wppid,
                )
            for pmid, pm in sorted(old_layout.pumps.items()):
                layout.add_pump(
                    pm["x"], pm["y"], pm["z"],
                    node=pm.get("node"), pipe_id=pm.get("pipe_id"),
                    capacity_m3_day=pm.get("capacity_m3_day", 3000.0),
                    pump_id=pmid,
                )
            for dhid, dh in sorted(old_layout.drillholes.items()):
                layout.add_drillhole(
                    dh.x, dh.y, dh.collar_z, dh.depth_m,
                    dh.intervals, hole_id=dhid,
                    primary_element=dh.primary_element,
                    unit=dh.unit,
                )

            layout._next_pit_id = old_layout._next_pit_id
            layout._next_dump_id = old_layout._next_dump_id
            layout._next_plant_id = old_layout._next_plant_id
            layout._next_tsf_id = old_layout._next_tsf_id
            layout._next_water_pond_id = old_layout._next_water_pond_id
            layout._next_conveyor_id = old_layout._next_conveyor_id
            layout._next_pipeline_id = old_layout._next_pipeline_id
            layout._next_channel_id = old_layout._next_channel_id
            layout._next_water_pipe_id = old_layout._next_water_pipe_id
            layout._next_pump_id = old_layout._next_pump_id
            layout._next_drillhole_id = old_layout._next_drillhole_id

            # 3. Fresh MineSim at t = 0.0 s preserving settings, budget, fleet size & upgrades
            sim = MineSim.from_layout(self.cfg, terrain, layout)
            # Preserve Blueprint plan state so unapproved planned facilities never silently become
            # 'built' on Restart Sim, while rewinding any mid-construction ('building') tasks cleanly
            # back to 0% (keeping approved=True so Play/Advance replays them cleanly from t = 0).
            sim.blueprint = BlueprintPlan.from_save_dict(
                old_sim.blueprint.to_save_dict(), cfg=self.cfg
            )
            for t in sim.blueprint.tasks:
                if t.status == "building":
                    t.status = "planned"
                    t.elapsed_s = 0.0
                    t.capex_spent_usd = 0.0
                    if t.facility_ref:
                        sim.blueprint.facility_status[t.facility_ref] = "planned"
            if sim.blueprint.early_works is not None:
                ew = [t for t in sim.blueprint.tasks if t.stage == STAGE_EARLY_WORKS]
                if ew and all(t.status == "built" for t in ew):
                    sim.blueprint.early_works["status"] = "built"
                elif any(t.status in ("building", "built") for t in ew):
                    sim.blueprint.early_works["status"] = "building"
                else:
                    sim.blueprint.early_works["status"] = "planned"
            for plid, pl in layout.plants.items():
                if sim.blueprint.get_status(f"plant:{plid}") != "built":
                    pl.state = "planned"

            sim.cutoff_grade_gt = float(old_sim.cutoff_grade_gt)
            sim.powder_factor = float(old_sim.powder_factor)
            sim.dispatch_mode = str(old_sim.dispatch_mode)
            sim.availability_factor = float(old_sim.availability_factor)
            sim.auto_blast = bool(old_sim.auto_blast)
            sim.dewatering_on = bool(old_sim.dewatering_on)
            sim.zero_discharge = bool(old_sim.zero_discharge)
            sim.ard_treatment_on = bool(old_sim.ard_treatment_on)
            sim.rainfall_mm_day = float(old_sim.rainfall_mm_day)
            sim.evaporation_mm_day = float(old_sim.evaporation_mm_day)
            sim.climate_profile = str(old_sim.climate_profile)
            sim.custom_monthly_rain = list(old_sim.custom_monthly_rain) if old_sim.custom_monthly_rain else None
            sim.custom_monthly_evap = list(old_sim.custom_monthly_evap) if old_sim.custom_monthly_evap else None
            sim.investor_budget_usd = float(old_sim.investor_budget_usd)
            sim.active_scenario = str(old_sim.active_scenario)
            sim.active_mission_id = old_sim.active_mission_id
            sim.unlocked_missions = list(old_sim.unlocked_missions)
            sim.mission_best_stars = dict(old_sim.mission_best_stars)
            sim.events.enabled = bool(old_sim.events.enabled)

            sim._rebuild_excavator_pool(int(old_sim.excavator_count))
            sim.apply_bucket_upgrade_level(int(old_sim.bucket_upgrade_level))
            sim.equipment_capex_usd = float(old_sim.equipment_capex_usd)
            sim.earthworks_cut_m3 = float(old_sim.earthworks_cut_m3)
            sim.earthworks_fill_m3 = float(old_sim.earthworks_fill_m3)
            sim.earthworks_capex_usd = float(old_sim.earthworks_capex_usd)

            n_trucks = sum(1 for tr in old_sim.trucks if not tr.retire)
            if n_trucks == 0 and old_sim.trucks:
                n_trucks = len(old_sim.trucks)

            if old_sim.active_pit_id is not None and old_sim.active_dump_id is not None:
                sim.assign_excavator(
                    old_sim.active_pit_id,
                    old_sim.active_dump_id,
                    stockpile_id=old_sim.active_stockpile_id,
                    paf_dump_id=old_sim.active_paf_dump_id,
                    spawn_trucks=False,
                )
                for _ in range(n_trucks):
                    sim.add_truck()

            if layout.plants:
                sim.ensure_plant_process()
            if layout.tsfs or layout.pits or layout.water_ponds or layout.dumps:
                sim.ensure_water_process()
            if sim.blueprint.has_pending_approved():
                sim.ensure_construction_process()

            sim.cashflow_history = []
            sim.record_cashflow_point(force=True)
            terrain.pop_dirty()
            terrain.pop_blasted_dirty()

            self.sim = sim
            self.running = False
            self.pending = None
            self.scenario += 1
            return {
                "pits": len(layout.pits),
                "dumps": len(layout.dumps),
                "plants": len(layout.plants),
                "tsfs": len(layout.tsfs),
                "water_ponds": len(layout.water_ponds),
                "excavators": int(sim.excavator_count),
                "trucks": sim.active_trucks,
            }

    def set_speed(self, speed: float) -> float:
        with self.lock:
            hi = float(self.cfg["simulation"]["max_speed"])
            self.speed = min(max(float(speed), 0.1), hi)
            return self.speed

    def add_click(self, x: float, y: float) -> list[list[float]]:
        """Append a clicked [x, y] map coordinate, keeping only the last MAX_CLICKS."""
        px, py = float(x), float(y)
        if not (math.isfinite(px) and math.isfinite(py)):
            raise ValueError("x and y must be finite numbers")
        with self.lock:
            self.clicks.append([px, py])
            if len(self.clicks) > MAX_CLICKS:
                self.clicks = self.clicks[-MAX_CLICKS:]
            return [list(p) for p in self.clicks]

    def clear_clicks(self) -> list[list[float]]:
        """Clear all stored clicked map points."""
        with self.lock:
            self.clicks.clear()
            return []

    def tick(self, real_dt: float) -> dict:
        with self.lock:
            if self.running:
                dt = min(max(real_dt, 0.0), 1.0) * self.speed
                self.sim.run_for(min(dt, self.cfg["simulation"]["max_step_s"]))
            return self.state()

    def advance(self, sim_seconds: float) -> None:
        """Jump ahead by sim time regardless of play/pause (the 'advance' command)."""
        with self.lock:
            step = self.cfg["simulation"]["max_step_s"]
            left = sim_seconds
            while left > 0:
                self.sim.run_for(min(step, left))
                left -= step

    def queue_ui_action(self, action: dict) -> None:
        """Queue a one-shot UI/camera command for the browser to consume on next tick."""
        with self.lock:
            self._ui_actions.append(dict(action))
            if len(self._ui_actions) > 10:
                self._ui_actions = self._ui_actions[-10:]

    def state(self) -> dict:
        snap = self.sim.snapshot()
        actions = list(self._ui_actions)
        self._ui_actions.clear()
        snap.update(
            running=self.running,
            speed=self.speed,
            scenario=self.scenario,
            pending=self.pending,
            clicks=[list(p) for p in self.clicks],
            display=dict(self.display),
            ui_actions=actions,
        )
        return snap

    def full_state(self) -> dict:
        """Everything the browser needs to (re)build the scene."""
        with self.lock:
            t = self.sim.terrain
            self.sim.terrain.pop_dirty()  # the whole grid is sent; drop pending diffs
            self.sim.terrain.pop_blasted_dirty()
            return {
                "scenario": self.scenario,
                "terrain": {
                    "nx": t.nx, "ny": t.ny, "cell": t.cell,
                    "z_ref": float(t.original.min()),
                    "dem_path": str(self.cfg["terrain"].get("dem_path", "") or ""),
                    # little-endian float32, row-major heights[j, i], base64 encoded
                    "heights_b64": base64.b64encode(t.flat.astype("<f4").tobytes()).decode("ascii"),
                    "original_b64": base64.b64encode(t.original.reshape(-1).astype("<f4").tobytes()).decode("ascii"),
                    "blasted": t.blasted_cells(),
                },
                "layout": self.sim.layout(),
                **self.state(),
            }

    def orebody(
        self,
        source: str = "drilled",
        cutoff: float | None = None,
        include_mined: bool = False,
    ) -> dict:
        """Return the 3D subsurface orebody payload (drillhole IDW by default, or true model)."""
        with self.lock:
            payload = build_orebody_payload(
                self.sim,
                source=source,
                cutoff=cutoff,
                include_mined=include_mined,
            )
            payload["scenario"] = self.scenario
            return payload


_world: World | None = None
_world_lock = threading.Lock()


def get_world() -> World:
    global _world
    with _world_lock:
        if _world is None:
            _world = World()
        return _world
