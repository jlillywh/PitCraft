"""Mine layout: built pits, dumps, road network and pit/dump access points."""
from __future__ import annotations

import math
from typing import Sequence

from .geology import Drillhole
from .plant import ProcessingPlant
from .roads import RoadNetwork
from .route import Route
from .terrain import Dump, Pit, Terrain
from .water import TailingsFacility, WaterPond


class MineLayout:
    """Holds everything built on the terrain: pits, dumps, plants, TSFs, roads, drillholes."""

    def __init__(self, roads: RoadNetwork | None = None, access_m: float = 20.0):
        self.pits: dict[int, Pit] = {}
        self.dumps: dict[int, Dump] = {}
        self.plants: dict[int, ProcessingPlant] = {}
        self.tsfs: dict[int, TailingsFacility] = {}
        self.water_ponds: dict[int, WaterPond] = {}
        self.conveyors: dict[int, dict] = {}
        self.pipelines: dict[int, dict] = {}
        self.channels: dict[int, dict] = {}
        self.water_pipes: dict[int, dict] = {}
        self.pumps: dict[int, dict] = {}
        self.roads: RoadNetwork = roads if roads is not None else RoadNetwork()
        self.access_m: float = float(access_m)
        self.loading_points: dict[int, tuple[float, float]] = {}
        self.tip_points: dict[int, tuple[float, float]] = {}
        self.drillholes: dict[int, Drillhole] = {}
        self._next_pit_id = 1
        self._next_dump_id = 1
        self._next_plant_id = 1
        self._next_tsf_id = 1
        self._next_water_pond_id = 1
        self._next_conveyor_id = 1
        self._next_pipeline_id = 1
        self._next_channel_id = 1
        self._next_water_pipe_id = 1
        self._next_pump_id = 1
        self._next_drillhole_id = 1

    @classmethod
    def from_config(cls, cfg: dict) -> "MineLayout":
        """Create an empty layout using road settings from cfg."""
        return cls(
            roads=RoadNetwork.from_config(cfg),
            access_m=float(cfg.get("roads", {}).get("access_m", 20.0)),
        )

    @classmethod
    def demo(cls, cfg: dict, terrain: Terrain) -> "MineLayout":
        """Build the Phase 1 demo layout (one pit, one dump, one haul road)."""
        layout = cls.from_config(cfg)
        route_pts = cfg["haul_route"]["points_m"]
        layout.add_road(route_pts)
        start_xy = (float(route_pts[0][0]), float(route_pts[0][1]))
        end_xy = (float(route_pts[-1][0]), float(route_pts[-1][1]))

        p = cfg["pit"]
        pit = Pit(
            terrain,
            p["x_m"], p["y_m"], p["width_m"], p["length_m"],
            p["depth_m"], p["bench_height_m"],
            start_xy=start_xy,
            batter_angle_deg=p.get("batter_angle_deg", 90.0),
            berm_width_m=p.get("berm_width_m", 0.0),
            ramp=p.get("ramp", False),
        )
        layout.add_pit(pit, loading_point=start_xy)

        d = cfg["dump"]
        dump = Dump(
            terrain,
            d["x_m"], d["y_m"], d["width_m"], d["length_m"],
            d["lift_height_m"],
            tip_xy=end_xy,
        )
        layout.add_dump(dump, tip_point=end_xy)
        return layout

    def add_pit(
        self,
        pit: Pit,
        loading_point: Sequence[float] | None = None,
        pit_id: int | None = None,
    ) -> int:
        if pit_id is None:
            pit_id = self._next_pit_id
        self._next_pit_id = max(self._next_pit_id, pit_id + 1)
        self.pits[pit_id] = pit
        if loading_point is not None:
            pt = (float(loading_point[0]), float(loading_point[1]))
            self.loading_points[pit_id] = pt
            pit.loading_point = pt
        return pit_id

    def add_dump(
        self,
        dump: Dump,
        tip_point: Sequence[float] | None = None,
        dump_id: int | None = None,
    ) -> int:
        if dump_id is None:
            dump_id = self._next_dump_id
        self._next_dump_id = max(self._next_dump_id, dump_id + 1)
        self.dumps[dump_id] = dump
        if tip_point is not None:
            pt = (float(tip_point[0]), float(tip_point[1]))
            self.tip_points[dump_id] = pt
            dump.tip_point = pt
        return dump_id

    def add_road(self, points: Sequence[Sequence[float]]) -> int:
        return self.roads.add_road(points)

    def add_plant(self, plant: ProcessingPlant, plant_id: int | None = None) -> int:
        if plant_id is None:
            plant_id = self._next_plant_id
        self._next_plant_id = max(self._next_plant_id, plant_id + 1)
        self.plants[plant_id] = plant
        return plant_id

    def add_tsf(self, tsf: TailingsFacility, tsf_id: int | None = None) -> int:
        if tsf_id is None:
            tsf_id = self._next_tsf_id
        self._next_tsf_id = max(self._next_tsf_id, tsf_id + 1)
        self.tsfs[tsf_id] = tsf
        return tsf_id

    def add_water_pond(self, pond: WaterPond, pond_id: int | None = None) -> int:
        if pond_id is None:
            pond_id = self._next_water_pond_id
        self._next_water_pond_id = max(self._next_water_pond_id, pond_id + 1)
        self.water_ponds[pond_id] = pond
        return pond_id

    def add_channel(
        self,
        kind: str,
        points: Sequence[Sequence[float]],
        *,
        source: str | None = None,
        dest: str | None = None,
        capacity_m3_day: float = 15000.0,
        channel_id: int | None = None,
    ) -> int:
        if channel_id is None:
            channel_id = self._next_channel_id
        self._next_channel_id = max(self._next_channel_id, channel_id + 1)
        pts = [[round(float(p[0]), 2), round(float(p[1]), 2)] for p in points]
        length_m = self._polyline_length(pts)
        self.channels[channel_id] = {
            "id": channel_id,
            "kind": str(kind),
            "source": source,
            "dest": dest,
            "points": pts,
            "length_m": round(length_m, 2),
            "capacity_m3_day": round(float(capacity_m3_day), 1),
            "last_flow_m3_day": 0.0,
        }
        return channel_id

    def add_water_pipe(
        self,
        points: Sequence[Sequence[float]],
        *,
        source: str | None = None,
        dest: str | None = None,
        capacity_m3_day: float = 3000.0,
        pipe_id: int | None = None,
    ) -> int:
        if pipe_id is None:
            pipe_id = self._next_water_pipe_id
        self._next_water_pipe_id = max(self._next_water_pipe_id, pipe_id + 1)
        pts = [[round(float(p[0]), 2), round(float(p[1]), 2)] for p in points]
        length_m = self._polyline_length(pts)
        self.water_pipes[pipe_id] = {
            "id": pipe_id,
            "source": source,
            "dest": dest,
            "points": pts,
            "length_m": round(length_m, 2),
            "capacity_m3_day": round(float(capacity_m3_day), 1),
            "last_flow_m3_day": 0.0,
        }
        return pipe_id

    def add_pump(
        self,
        x: float,
        y: float,
        z: float,
        *,
        node: str | None = None,
        pipe_id: int | None = None,
        capacity_m3_day: float = 3000.0,
        pump_id: int | None = None,
    ) -> int:
        if pump_id is None:
            pump_id = self._next_pump_id
        self._next_pump_id = max(self._next_pump_id, pump_id + 1)
        self.pumps[pump_id] = {
            "id": pump_id,
            "x": round(float(x), 2),
            "y": round(float(y), 2),
            "z": round(float(z), 2),
            "node": node,
            "pipe_id": pipe_id,
            "capacity_m3_day": round(float(capacity_m3_day), 1),
            "active": True,
            "last_flow_m3_day": 0.0,
        }
        return pump_id

    @staticmethod
    def _polyline_length(points: Sequence[Sequence[float]]) -> float:
        pts = [(float(p[0]), float(p[1])) for p in points]
        total = 0.0
        for a, b in zip(pts, pts[1:]):
            total += math.hypot(b[0] - a[0], b[1] - a[1])
        return total

    def add_conveyor(
        self,
        stockpile_id: int,
        plant_id: int,
        points: Sequence[Sequence[float]],
        conveyor_id: int | None = None,
    ) -> int:
        if conveyor_id is None:
            conveyor_id = self._next_conveyor_id
        self._next_conveyor_id = max(self._next_conveyor_id, conveyor_id + 1)
        pts = [[round(float(p[0]), 2), round(float(p[1]), 2)] for p in points]
        length_m = self._polyline_length(pts)
        self.conveyors[conveyor_id] = {
            "id": conveyor_id,
            "stockpile_id": int(stockpile_id),
            "plant_id": int(plant_id),
            "points": pts,
            "length_m": round(length_m, 2),
        }
        return conveyor_id

    def add_pipeline(
        self,
        plant_id: int,
        tsf_id: int,
        points: Sequence[Sequence[float]],
        pipeline_id: int | None = None,
    ) -> int:
        if pipeline_id is None:
            pipeline_id = self._next_pipeline_id
        self._next_pipeline_id = max(self._next_pipeline_id, pipeline_id + 1)
        pts = [[round(float(p[0]), 2), round(float(p[1]), 2)] for p in points]
        length_m = self._polyline_length(pts)
        self.pipelines[pipeline_id] = {
            "id": pipeline_id,
            "plant_id": int(plant_id),
            "tsf_id": int(tsf_id),
            "points": pts,
            "length_m": round(length_m, 2),
        }
        return pipeline_id

    def connected_stockpile_ids_for_plant(self, plant_id: int) -> list[int]:
        ids = {
            int(c["stockpile_id"])
            for c in self.conveyors.values()
            if int(c["plant_id"]) == int(plant_id)
            and int(c["stockpile_id"]) in self.dumps
            and self.dumps[int(c["stockpile_id"])].kind == "ore"
        }
        return sorted(ids)

    def connected_tsf_id_for_plant(self, plant_id: int) -> int | None:
        for _, p in sorted(self.pipelines.items()):
            if int(p["plant_id"]) == int(plant_id) and int(p["tsf_id"]) in self.tsfs:
                return int(p["tsf_id"])
        return None

    def add_drillhole(
        self,
        x: float,
        y: float,
        collar_z: float,
        depth_m: float,
        intervals: list[dict],
        hole_id: int | None = None,
        primary_element: str = "Au",
        unit: str = "g/t",
    ) -> Drillhole:
        if hole_id is None:
            hole_id = self._next_drillhole_id
        self._next_drillhole_id = max(self._next_drillhole_id, hole_id + 1)
        dh = Drillhole(
            id=hole_id,
            x=float(x),
            y=float(y),
            collar_z=float(collar_z),
            depth_m=float(depth_m),
            intervals=[dict(iv) for iv in intervals],
            primary_element=str(primary_element),
            unit=str(unit),
        )
        self.drillholes[hole_id] = dh
        return dh

    def set_loading_point(self, pit_id: int, point: Sequence[float]) -> None:
        if pit_id not in self.pits:
            raise KeyError(f"Unknown pit id {pit_id}")
        pt = (float(point[0]), float(point[1]))
        self.loading_points[pit_id] = pt
        self.pits[pit_id].loading_point = pt
        self.pits[pit_id].set_start(pt)

    def set_tip_point(self, dump_id: int, point: Sequence[float]) -> None:
        if dump_id not in self.dumps:
            raise KeyError(f"Unknown dump id {dump_id}")
        pt = (float(point[0]), float(point[1]))
        self.tip_points[dump_id] = pt
        self.dumps[dump_id].tip_point = pt
        self.dumps[dump_id].set_tip(pt)

    @staticmethod
    def _pt_to_rect_dist(px: float, py: float, rect: tuple[float, float, float, float]) -> float:
        x0, y0, w, l = rect
        dx = max(x0 - px, 0.0, px - (x0 + w))
        dy = max(y0 - py, 0.0, py - (y0 + l))
        return math.hypot(dx, dy)

    def _road_nodes_near_rect(
        self,
        rect: tuple[float, float, float, float],
        max_dist: float,
    ) -> list[int]:
        out = []
        for nid, (px, py) in self.roads.nodes.items():
            if self._pt_to_rect_dist(px, py, rect) <= max_dist + 1e-6:
                out.append(nid)
        return out

    def route_between(
        self,
        pit_id: int,
        dump_id: int,
        max_dist: float | None = None,
    ) -> Route | None:
        """Shortest road route from pit to dump (tries primary access points, then any rim-touching road)."""
        lp = self.loading_points.get(pit_id)
        tp = self.tip_points.get(dump_id)
        pit = self.pits.get(pit_id)
        dump = self.dumps.get(dump_id)
        rcache = getattr(self, "_route_between_cache", None)
        if rcache is None:
            rcache = {}
            self._route_between_cache = rcache
        rkey = (
            getattr(self.roads, "_version", 0),
            id(self.roads),
            pit_id,
            dump_id,
            max_dist,
            lp,
            tp,
            pit.rect if pit is not None else None,
            dump.rect if dump is not None else None,
        )
        if rkey in rcache:
            return rcache[rkey]
        if lp is not None and tp is not None:
            r = self.roads.shortest_path(lp, tp, max_dist=max_dist)
            if r is not None:
                if len(rcache) > 64:
                    rcache.clear()
                rcache[rkey] = r
                return r
        if pit is None or dump is None:
            return None
        limit = self.access_m if max_dist is None else float(max_dist)
        pit_nodes = self._road_nodes_near_rect(pit.rect, limit)
        dump_nodes = self._road_nodes_near_rect(dump.rect, limit)
        best: Route | None = None
        for pn in pit_nodes:
            for dn in dump_nodes:
                cand = self.roads.shortest_path(pn, dn)
                if cand is not None and (best is None or cand.length < best.length):
                    best = cand
        if len(rcache) > 64:
            rcache.clear()
        rcache[rkey] = best
        return best

    def conveyor_telemetry(self, cid: int, sim_time_s: float = 0.0) -> dict:
        """Compute live conveying telemetry for a conveyor linking an ore stockpile to a plant."""
        c = dict(self.conveyors[cid])
        pl = self.plants.get(int(c["plant_id"]))
        sp = self.dumps.get(int(c["stockpile_id"]))
        length_m = float(c.get("length_m", 0.0))
        cap_tpd = float(pl.throughput_tpd) if pl is not None else 0.0
        cap_tph = cap_tpd / 24.0
        state = str(pl.state) if pl is not None else "standby"
        throttled_tsf = state == "tsf_freeboard_throttle"
        running = (state in ("running", "tsf_freeboard_throttle")) and pl is not None
        low_feed_slurry = bool(
            pl is not None
            and getattr(pl, "low_feed", False)
            and pl.route_spec.get("generates_slurry", False)
        )
        eff_mult = (0.5 if throttled_tsf else 1.0) * (0.75 if low_feed_slurry else 1.0)
        rate_tpd = cap_tpd * eff_mult if running else 0.0
        rate_tph = rate_tpd / 24.0
        ore_conveyed_t = float(pl.ore_processed_t) if pl is not None else 0.0
        active_s = float(pl.active_time_s) if pl is not None else 0.0
        util_pct = min(100.0, (active_s / sim_time_s) * 100.0) if sim_time_s > 1e-6 else 0.0
        sp_t = float(sp.placed_tonnes) if sp is not None else 0.0
        feed_g = float(sp.avg_grade_gt) if sp is not None else 0.0
        buf_h = (sp_t / cap_tph) if cap_tph > 1e-6 else 0.0
        belt_speed = (2.2 * eff_mult) if running else 0.0
        power_kw = (rate_tph * length_m * 0.00045 + 15.0) if running else 0.0
        c.update(
            {
                "state": state,
                "rate_tph": round(rate_tph, 1),
                "rate_tpd": round(rate_tpd, 1),
                "capacity_tph": round(cap_tph, 1),
                "capacity_tpd": round(cap_tpd, 1),
                "ore_conveyed_t": round(ore_conveyed_t, 1),
                "utilization_pct": round(util_pct, 1),
                "stockpile_t": round(sp_t, 1),
                "feed_grade_gt": round(feed_g, 3),
                "buffer_hours": round(buf_h, 1),
                "belt_speed_m_s": round(belt_speed, 1),
                "power_kw": round(power_kw, 1),
            }
        )
        return c

    def to_dict(self, cutoff_gt: float = 0.8, sim_time_s: float = 0.0) -> dict:
        """Serializable layout lists for the browser."""
        return {
            "pits": [
                {
                    "id": pid,
                    "rect": list(pit.rect),
                    "depth": pit.depth,
                    "bench_height": pit.bench_height,
                    "batter_angle_deg": pit.batter_angle_deg,
                    "berm_width_m": pit.berm_width_m,
                    "setback_m": round(float(pit.setback), 2),
                    "n_benches": int(pit.n_benches),
                    "current_bench": int(min(pit.bench + 1, pit.n_benches)),
                    "benches_progress": pit.bench_progress(),
                    "removed_bank_m3": round(float(pit.removed_bank_m3), 1),
                    "design_bank_m3": round(float(pit.design_volume_m3), 1),
                    "blasted_in_place_m3": round(float(pit.blasted_in_place_m3), 1),
                    "progress": round(
                        float(pit.removed_bank_m3 / pit.design_volume_m3)
                        if pit.design_volume_m3 > 1e-9 else 0.0,
                        4,
                    ),
                    "ramp": pit.ramp,
                    "topsoil_stripped": bool(pit.topsoil_stripped),
                    "topsoil_stripped_m3": round(float(pit.topsoil_stripped_m3), 1),
                    "overburden_free_dig_done": bool(pit.overburden_free_dig_done),
                    "pushback_count": int(getattr(pit, "pushback_count", 0)),
                    "pushback_rects": list(getattr(pit, "pushback_rects", [])),
                    "loading_point": (
                        [round(self.loading_points[pid][0], 3), round(self.loading_points[pid][1], 3)]
                        if pid in self.loading_points else None
                    ),
                }
                for pid, pit in sorted(self.pits.items())
            ],
            "dumps": [
                {
                    "id": did,
                    "kind": dump.kind,
                    "waste_class": dump.waste_class,
                    "rect": list(dump.rect),
                    "lift_height": dump.lift_height,
                    "current_lift": int(dump.lift + 1),
                    "lift_berm_m": round(float(getattr(dump, "lift_berm_m", 0.0)), 2),
                    "repose_deg": round(float(getattr(dump, "repose_deg", 37.0)), 1),
                    "max_built_height_m": (
                        round(float((dump.terrain.flat[dump.order] - dump.base).max()), 2)
                        if dump.placed_loose_m3 > 1e-9 else 0.0
                    ),
                    "tonnes": round(dump.placed_tonnes, 1),
                    "loose_m3": round(dump.placed_loose_m3, 1),
                    "design_capacity_m3": round(dump.design_capacity_m3, 1),
                    "max_lifts": int(dump.max_lifts),
                    "fill_pct": round(min(1.0, dump.fill_pct) * 100.0, 1),
                    "ramp_geometry": dump.ramp_geometry(self.tip_points.get(did)),
                    "capacity_state": dump.capacity_state(),
                    "extension_count": int(getattr(dump, "extension_count", 0)),
                    "extension_rects": list(getattr(dump, "extension_rects", [])),
                    "rehab_frac": round(float(getattr(dump, "rehab_frac", 0.0)), 3),
                    "rehab_area_m2": round(float(getattr(dump, "rehab_area_m2", 0.0)), 1),
                    "rehab_topsoil_t": round(float(getattr(dump, "rehab_topsoil_t", 0.0)), 1),
                    "gold_g": round(dump.placed_gold_g, 2),
                    "grade_gt": round(dump.avg_grade_gt, 3),
                    "cu_pct": round(dump.avg_cu_pct, 3),
                    "fe_pct": round(dump.avg_fe_pct, 2),
                    "paf_t": round(dump.placed_paf_t, 1),
                    "tip_point": (
                        [round(self.tip_points[did][0], 3), round(self.tip_points[did][1], 3)]
                        if did in self.tip_points else None
                    ),
                }
                for did, dump in sorted(self.dumps.items())
            ],
            "plants": [
                plant.to_dict(pid) for pid, plant in sorted(self.plants.items())
            ],
            "tsfs": [
                tsf.to_dict(tid) for tid, tsf in sorted(self.tsfs.items())
            ],
            "water_ponds": [
                wp.to_dict(wpid) for wpid, wp in sorted(self.water_ponds.items())
            ],
            "conveyors": [
                self.conveyor_telemetry(cid, sim_time_s=sim_time_s)
                for cid in sorted(self.conveyors)
            ],
            "pipelines": [
                dict(p) for _, p in sorted(self.pipelines.items())
            ],
            "channels": [
                dict(ch) for _, ch in sorted(self.channels.items())
            ],
            "water_pipes": [
                dict(wp) for _, wp in sorted(self.water_pipes.items())
            ],
            "pumps": [
                dict(pm) for _, pm in sorted(self.pumps.items())
            ],
            "roads": self.roads.to_list(),
            "road_items": [
                {
                    "id": int(rid),
                    "points": [
                        [round(float(self.roads.nodes[nid][0]), 2), round(float(self.roads.nodes[nid][1]), 2)]
                        for nid in nids if nid in self.roads.nodes
                    ],
                    "length_m": round(
                        sum(
                            math.hypot(
                                self.roads.nodes[b][0] - self.roads.nodes[a][0],
                                self.roads.nodes[b][1] - self.roads.nodes[a][1],
                            )
                            for a, b in zip(nids, nids[1:])
                            if a in self.roads.nodes and b in self.roads.nodes
                        ),
                        1,
                    ),
                }
                for rid, nids in sorted(self.roads.roads.items())
            ],
            "drillholes": [
                dh.to_dict(cutoff_gt=cutoff_gt) for _, dh in sorted(self.drillholes.items())
            ],
        }
