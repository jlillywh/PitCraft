"""Save and load PitCraft mine projects as portable JSON files.

Projects are saved under ``saves/<name>.json`` (ignored by git). Terrain height
and original-surface grids are stored as zlib-compressed float64 base64 arrays
so restoration is fast, compact, and preserves exact mass, pit-volume, gold,
tailings-solids, and water balances.
"""
from __future__ import annotations

import base64
import json
import re
import zlib
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import simpy

from .config import merged
from .construction import BlueprintPlan
from .events import EventEngine
from .haulage import MineSim, Truck
from .layout import MineLayout
from .plant import ProcessingPlant
from .roads import RoadNetwork
from .terrain import EPS, Dump, Pit, Terrain
from .water import TailingsFacility, WaterBalance, WaterPond
from .world import World

ROOT = Path(__file__).resolve().parent.parent
SAVES_DIR = ROOT / "saves"
SAVE_VERSION = 1


def _pack_f64(arr: np.ndarray) -> str:
    raw = np.ascontiguousarray(arr, dtype="<f8").tobytes()
    return base64.b64encode(zlib.compress(raw, level=6)).decode("ascii")


def _unpack_f64(b64: str, shape: tuple[int, ...]) -> np.ndarray:
    raw = zlib.decompress(base64.b64decode(b64))
    return np.frombuffer(raw, dtype="<f8").reshape(shape).copy()


def _pack_bool(arr: np.ndarray) -> str:
    raw = np.packbits(arr.astype(np.uint8)).tobytes()
    return base64.b64encode(zlib.compress(raw, level=6)).decode("ascii")


def _unpack_bool(b64: str, length: int) -> np.ndarray:
    raw = zlib.decompress(base64.b64decode(b64))
    bits = np.unpackbits(np.frombuffer(raw, dtype=np.uint8))[:length]
    return bits.astype(bool)


def _pack_i32(arr: np.ndarray) -> str:
    raw = np.ascontiguousarray(arr, dtype="<i4").tobytes()
    return base64.b64encode(zlib.compress(raw, level=6)).decode("ascii")


def _unpack_i32(b64: str) -> np.ndarray:
    raw = zlib.decompress(base64.b64decode(b64))
    return np.frombuffer(raw, dtype="<i4").astype(np.int64, copy=True)


def sanitize_name(name: str) -> str:
    """Turn a user-provided project name into a safe filename stem."""
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", str(name or "").strip()).strip("_-")
    if not stem:
        raise ValueError("Project name must contain at least one letter or digit.")
    return stem[:64]


def _serialize_world(world: World, name: str) -> dict:
    with world.lock:
        sim = world.sim
        t = sim.terrain
        layout = sim.mine_layout
        rn = layout.roads

        pits_data = []
        for pid, pit in sorted(layout.pits.items()):
            b_blasted = []
            for arr in pit.bench_blasted:
                nz = np.flatnonzero(arr > EPS)
                b_blasted.append([[int(k), float(arr[k])] for k in nz])
            b_done = [_pack_bool(arr) for arr in pit.bench_dug_done]
            ts_done_set = getattr(pit, "topsoil_cell_done", None)
            ts_done_b64 = (
                _pack_bool(np.isin(pit.cells, np.fromiter(ts_done_set, dtype=np.int64)))
                if ts_done_set
                else None
            )
            pits_data.append(
                {
                    "id": pid,
                    "rect": list(pit.rect),
                    "depth": pit.depth,
                    "bench_height": pit.bench_height,
                    "batter_angle_deg": pit.batter_angle_deg,
                    "berm_width_m": pit.berm_width_m,
                    "ramp": pit.ramp,
                    "loading_point": list(layout.loading_points[pid]) if pid in layout.loading_points else None,
                    "bench": pit.bench,
                    "ptr": pit.ptr,
                    "removed_bank_m3": float(pit.removed_bank_m3),
                    "blasted_bank_m3": float(pit.blasted_bank_m3),
                    "topsoil_stripped": bool(pit.topsoil_stripped),
                    "topsoil_stripped_m3": float(pit.topsoil_stripped_m3),
                    "topsoil_in_progress": bool(getattr(pit, "topsoil_in_progress", False)),
                    "topsoil_thickness_m": float(getattr(pit, "topsoil_thickness_m", 0.0)),
                    "topsoil_cell_done_b64": ts_done_b64,
                    "free_dig_bank_m3": float(pit.free_dig_bank_m3),
                    "overburden_free_dig_done": bool(pit.overburden_free_dig_done),
                    "pushback_count": int(getattr(pit, "pushback_count", 0)),
                    "pushback_rects": list(getattr(pit, "pushback_rects", [])),
                    "bench_orders_b64": [_pack_i32(arr) for arr in pit.bench_orders],
                    "bench_blasted": b_blasted,
                    "bench_dug_done": b_done,
                    "bench_remaining_cells": [int(c) for c in pit.bench_remaining_cells],
                    "cell_blasted_count": [[int(k), int(v)] for k, v in pit._cell_blasted_count.items()],
                }
            )

        dumps_data = []
        for did, d in sorted(layout.dumps.items()):
            max_h_scale = 1.0
            if d.repose_deg < 89.5 and d._design_max_height.size > 0:
                base_peak = float(np.max(d._design_max_height))
                cur_peak = float(np.max(d.max_height))
                if base_peak > EPS and cur_peak > base_peak * (1.0 + 1e-6):
                    max_h_scale = cur_peak / base_peak
            dumps_data.append(
                {
                    "id": did,
                    "kind": d.kind,
                    "waste_class": d.waste_class,
                    "rect": list(d.rect),
                    "lift_height": d.lift_height,
                    "repose_deg": float(d.repose_deg),
                    "tip_point": list(layout.tip_points[did]) if did in layout.tip_points else None,
                    "lift": d.lift,
                    "ptr": d.ptr,
                    "placed_loose_m3": float(d.placed_loose_m3),
                    "placed_tonnes": float(d.placed_tonnes),
                    "placed_gold_g": float(d.placed_gold_g),
                    "placed_cu_t": float(d.placed_cu_t),
                    "placed_fe_t": float(d.placed_fe_t),
                    "placed_paf_t": float(d.placed_paf_t),
                    "max_lifts": int(d.max_lifts),
                    "extension_count": int(getattr(d, "extension_count", 0)),
                    "extension_rects": list(getattr(d, "extension_rects", [])),
                    "rehab_frac": float(getattr(d, "rehab_frac", 0.0)),
                    "rehab_area_m2": float(getattr(d, "rehab_area_m2", 0.0)),
                    "rehab_topsoil_t": float(getattr(d, "rehab_topsoil_t", 0.0)),
                    "order_b64": _pack_i32(d.order),
                    "max_height_scale": float(max_h_scale),
                    "placed_domains": {k: float(v) for k, v in d.placed_domains.items()},
                }
            )

        plants_data = [
            {
                "id": plid,
                "route": pl.route,
                "unit_cost_usd_t": float(pl.unit_cost_usd_t or 0.0),
                "rect": list(pl.rect),
                "throughput_tpd": pl.throughput_tpd,
                "recovery": pl.recovery,
                "state": pl.state,
                "ore_processed_t": float(pl.ore_processed_t),
                "gold_processed_g": float(pl.gold_processed_g),
                "gold_recovered_g": float(pl.gold_recovered_g),
                "gold_tailings_g": float(pl.gold_tailings_g),
                "cu_processed_t": float(pl.cu_processed_t),
                "cu_recovered_t": float(pl.cu_recovered_t),
                "cu_tailings_t": float(pl.cu_tailings_t),
                "fe_processed_t": float(pl.fe_processed_t),
                "fe_recovered_t": float(pl.fe_recovered_t),
                "fe_tailings_t": float(pl.fe_tailings_t),
                "tailings_solids_t": float(pl.tailings_solids_t),
                "processing_cost_usd": float(pl.processing_cost_usd),
                "active_time_s": float(pl.active_time_s),
                "iron_revenue_penalty_usd": float(pl.iron_revenue_penalty_usd),
            }
            for plid, pl in sorted(layout.plants.items())
        ]

        tsfs_data = [
            {
                "id": tid,
                "rect": list(tsf.rect),
                "dam_height_m": tsf.dam_height_m,
                "min_freeboard_m": tsf.min_freeboard_m,
                "base_elevation_m": float(tsf.base_elevation_m),
                "solids_t": float(tsf.solids_t),
                "beach_volume_m3": float(tsf.beach_volume_m3),
                "pond_volume_m3": float(tsf.pond_volume_m3),
                "target_freeboard_m": tsf.target_freeboard_m,
                "setpoint_status": str(getattr(tsf, "setpoint_status", "none")),
                "raises_count": int(tsf.raises_count),
                "base_dam_height_m": float(tsf.base_dam_height_m),
                "raise_target_height_m": tsf.raise_target_height_m,
                "flux": {k: float(v) for k, v in tsf.flux.items()},
            }
            for tid, tsf in sorted(layout.tsfs.items())
        ]

        drillholes_data = [
            {
                "id": dh.id,
                "x": dh.x,
                "y": dh.y,
                "collar_z": dh.collar_z,
                "depth_m": dh.depth_m,
                "primary_element": dh.primary_element,
                "unit": dh.unit,
                "intervals": [dict(iv) for iv in dh.intervals],
            }
            for _, dh in sorted(layout.drillholes.items())
        ]

        trucks_data = [
            {
                "id": tr.id,
                "payload_t": float(tr.payload_t),
                "gold_g": float(tr.gold_g),
                "cu_t": float(tr.cu_t),
                "fe_t": float(tr.fe_t),
                "paf_t": float(tr.paf_t),
                "domains": {k: float(v) for k, v in tr.domains.items()},
                "material": tr.material,
                "loads": tr.loads,
                "queue_time_s": float(tr.queue_time_s),
                "retire": tr.retire,
            }
            for tr in sim.trucks
        ]

        wb = sim.water
        topsoil_ops_data = None
        if sim.topsoil_ops and sim.topsoil_ops.get("active"):
            ops = sim.topsoil_ops
            in_transit_m3 = (
                float(ops.get("windrow_m3", 0.0))
                + float(ops.get("loader_bucket_m3", 0.0))
                + sum(float(d.blade_m3) for d in ops.get("dozers", []))
                + sum(float(tr.bank_m3) for tr in ops.get("trucks", []))
            )
            in_transit_t = (
                float(ops.get("windrow_t", 0.0))
                + float(ops.get("loader_bucket_t", 0.0))
                + sum(float(d.blade_t) for d in ops.get("dozers", []))
                + sum(float(tr.payload_t) for tr in ops.get("trucks", []))
            )
            topsoil_ops_data = {
                "pit_id": int(ops["pit_id"]),
                "topsoil_id": int(ops["topsoil_id"]),
                "windrow_m3": float(in_transit_m3),
                "windrow_t": float(in_transit_t),
                "lanes_cleared_to": [float(ln["cleared_to"]) for ln in ops.get("lanes", [])],
                "lanes_done": [bool(ln["done"]) for ln in ops.get("lanes", [])],
                "started_t": float(ops.get("started_t", sim.env.now)),
            }
        return {
            "version": SAVE_VERSION,
            "name": name,
            "saved_at": datetime.now(timezone.utc).isoformat(),
            "overrides": world.overrides,
            "speed": world.speed,
            "clicks": [list(p) for p in world.clicks],
            "terrain": {
                "nx": t.nx,
                "ny": t.ny,
                "cell": t.cell,
                "heights_z_b64": _pack_f64(t.heights),
                "original_z_b64": _pack_f64(t.original),
                "blasted": t.blasted_cells(),
            },
            "roads": {
                "snap_m": rn.snap_m,
                "nodes": {str(nid): [pt[0], pt[1]] for nid, pt in rn.nodes.items()},
                "adj": {
                    str(nid): {str(o): float(w) for o, w in nbrs.items()}
                    for nid, nbrs in rn.adj.items()
                },
                "roads": {str(rid): list(nids) for rid, nids in rn.roads.items()},
                "next_node_id": rn._next_node_id,
                "next_road_id": rn._next_road_id,
            },
            "layout": {
                "pits": pits_data,
                "dumps": dumps_data,
                "plants": plants_data,
                "tsfs": tsfs_data,
                "water_ponds": [
                    {
                        "id": wpid,
                        "kind": wp.kind,
                        "rect": list(wp.rect),
                        "depth_m": float(wp.depth_m),
                        "min_freeboard_m": float(wp.min_freeboard_m),
                        "base_elevation_m": float(wp.base_elevation_m),
                        "volume_m3": float(wp.volume_m3),
                        "overflow_m3": float(wp.overflow_m3),
                        "last_overflow_m3_day": float(wp.last_overflow_m3_day),
                        "target_depth_m": wp.target_depth_m,
                        "setpoint_status": str(getattr(wp, "setpoint_status", "none")),
                    }
                    for wpid, wp in sorted(layout.water_ponds.items())
                ],
                "conveyors": [dict(c) for _, c in sorted(layout.conveyors.items())],
                "pipelines": [dict(p) for _, p in sorted(layout.pipelines.items())],
                "channels": [dict(ch) for _, ch in sorted(layout.channels.items())],
                "water_pipes": [dict(wp) for _, wp in sorted(layout.water_pipes.items())],
                "pumps": [dict(pm) for _, pm in sorted(layout.pumps.items())],
                "drillholes": drillholes_data,
                "next_pit_id": layout._next_pit_id,
                "next_dump_id": layout._next_dump_id,
                "next_plant_id": layout._next_plant_id,
                "next_tsf_id": layout._next_tsf_id,
                "next_water_pond_id": layout._next_water_pond_id,
                "next_conveyor_id": layout._next_conveyor_id,
                "next_pipeline_id": layout._next_pipeline_id,
                "next_channel_id": layout._next_channel_id,
                "next_water_pipe_id": layout._next_water_pipe_id,
                "next_pump_id": layout._next_pump_id,
                "next_drillhole_id": layout._next_drillhole_id,
            },
            "sim": {
                "sim_time_s": float(sim.env.now),
                "active_pit_id": sim.active_pit_id,
                "active_dump_id": sim.active_dump_id,
                "active_stockpile_id": sim.active_stockpile_id,
                "active_paf_dump_id": sim.active_paf_dump_id,
                "excavator_count": int(sim.excavator_count),
                "excavator_assignments": [
                    {
                        "id": int(s["id"]),
                        "pit_id": s.get("pit_id"),
                        "dump_id": s.get("dump_id"),
                        "stockpile_id": s.get("stockpile_id"),
                        "paf_dump_id": s.get("paf_dump_id"),
                        "busy_s": float(s.get("busy_s", 0.0)),
                    }
                    for s in sim._excavator_slots
                ],
                "bucket_upgrade_level": int(sim.bucket_upgrade_level),
                "equipment_capex_usd": float(sim.equipment_capex_usd),
                "earthworks_cut_m3": float(sim.earthworks_cut_m3),
                "earthworks_fill_m3": float(sim.earthworks_fill_m3),
                "earthworks_capex_usd": float(sim.earthworks_capex_usd),
                "next_truck_id": sim._next_id,
                "trucks": trucks_data,
                "cutoff_grade_gt": float(sim.cutoff_grade_gt),
                "powder_factor": float(sim.powder_factor),
                "dispatch_mode": str(sim.dispatch_mode),
                "dump_queue_s": float(sim.dump_queue_s),
                "active_scenario": str(sim.active_scenario),
                "active_mission_id": sim.active_mission_id,
                "unlocked_missions": list(sim.unlocked_missions),
                "mission_best_stars": {str(k): int(v) for k, v in sim.mission_best_stars.items()},
                "expansion_actions_count": int(sim.expansion_actions_count),
                "auto_blast": bool(sim.auto_blast),
                "dewatering_on": bool(sim.dewatering_on),
                "zero_discharge": bool(sim.zero_discharge),
                "rainfall_mm_day": float(sim.rainfall_mm_day),
                "evaporation_mm_day": float(sim.evaporation_mm_day),
                "climate_profile": str(sim.climate_profile),
                "custom_monthly_rain": list(sim.custom_monthly_rain) if sim.custom_monthly_rain else None,
                "custom_monthly_evap": list(sim.custom_monthly_evap) if sim.custom_monthly_evap else None,
                "active_storm": dict(sim.active_storm) if sim.active_storm else None,
                "storm_events_triggered": int(sim.storm_events_triggered),
                "ard_treatment_on": bool(sim.ard_treatment_on),
                "excavator_busy_s": float(sim.excavator_busy_s),
                "dug_t": float(sim.dug_t),
                "dumped_t": float(sim.dumped_t),
                "ore_dug_t": float(sim.ore_dug_t),
                "waste_dug_t": float(sim.waste_dug_t),
                "ore_dumped_t": float(sim.ore_dumped_t),
                "waste_dumped_t": float(sim.waste_dumped_t),
                "gold_dug_g": float(sim.gold_dug_g),
                "gold_ore_g": float(sim.gold_ore_g),
                "gold_waste_g": float(sim.gold_waste_g),
                "cu_dug_t": float(sim.cu_dug_t),
                "cu_ore_t": float(sim.cu_ore_t),
                "cu_waste_t": float(sim.cu_waste_t),
                "cu_processed_t": float(sim.cu_processed_t),
                "cu_recovered_t": float(sim.cu_recovered_t),
                "cu_tailings_t": float(sim.cu_tailings_t),
                "fe_dug_t": float(sim.fe_dug_t),
                "fe_ore_t": float(sim.fe_ore_t),
                "fe_waste_t": float(sim.fe_waste_t),
                "fe_processed_t": float(sim.fe_processed_t),
                "fe_recovered_t": float(sim.fe_recovered_t),
                "fe_tailings_t": float(sim.fe_tailings_t),
                "ore_processed_t": float(sim.ore_processed_t),
                "gold_processed_g": float(sim.gold_processed_g),
                "gold_recovered_g": float(sim.gold_recovered_g),
                "gold_tailings_g": float(sim.gold_tailings_g),
                "tailings_solids_t": float(sim.tailings_solids_t),
                "haul_tkm": float(sim.haul_tkm),
                "loads_dumped": int(sim.loads_dumped),
                "blasted_bank_m3": float(sim.blasted_bank_m3),
                "free_dig_bank_m3": float(sim.free_dig_bank_m3),
                "topsoil_stripped_m3": float(sim.topsoil_stripped_m3),
                "topsoil_stripped_t": float(sim.topsoil_stripped_t),
                "topsoil_rehab_t": float(sim.topsoil_rehab_t),
                "rehab_cost_usd": float(sim.rehab_cost_usd),
                "availability_factor": float(sim.availability_factor),
                "pit_flooded": bool(getattr(sim, "_pit_flooded", False)),
                "pad_halted": {str(k): bool(v) for k, v in getattr(sim, "_pad_halted", {}).items()},
                "topsoil_ops": topsoil_ops_data,
                "blueprint": sim.blueprint.to_save_dict(),
                "events": sim.events.to_dict(),
                "event_revenue_delta_usd": float(sim.event_revenue_delta_usd),
                "event_opex_delta_usd": float(sim.event_opex_delta_usd),
                "explosives_kg": float(sim.explosives_kg),
                "investor_budget_usd": float(sim.investor_budget_usd),
                "cashflow_history": [dict(pt) for pt in sim.cashflow_history],
                "water": {
                    "makeup_m3": float(wb.makeup_m3),
                    "rainfall_m3": float(wb.rainfall_m3),
                    "groundwater_m3": float(wb.groundwater_m3),
                    "runoff_in_m3": float(wb.runoff_in_m3),
                    "diverted_runoff_m3": float(wb.diverted_runoff_m3),
                    "evaporation_m3": float(wb.evaporation_m3),
                    "seepage_m3": float(wb.seepage_m3),
                    "entrained_m3": float(wb.entrained_m3),
                    "river_discharge_m3": float(wb.river_discharge_m3),
                    "dust_suppression_m3": float(wb.dust_suppression_m3),
                    "reclaim_m3": float(wb.reclaim_m3),
                    "dewater_to_tsf_m3": float(wb.dewater_to_tsf_m3),
                    "channel_flow_m3": float(wb.channel_flow_m3),
                    "pump_transfer_m3": float(wb.pump_transfer_m3),
                    "overflow_to_pit_m3": float(wb.overflow_to_pit_m3),
                    "pit_water_m3": float(wb.pit_water_m3),
                    "uncontained_tailings_t": float(wb.uncontained_tailings_t),
                    "naf_waste_t": float(wb.naf_waste_t),
                    "paf_waste_segregated_t": float(wb.paf_waste_segregated_t),
                    "paf_waste_unsegregated_t": float(wb.paf_waste_unsegregated_t),
                    "ard_acidity_kg": float(wb.ard_acidity_kg),
                    "ard_neutralized_kg": float(wb.ard_neutralized_kg),
                    "ard_untreated_kg": float(wb.ard_untreated_kg),
                    "lime_consumed_kg": float(wb.lime_consumed_kg),
                },
            },
        }


def _restore_world(world: World, data: dict) -> None:
    if int(data.get("version", 0)) != SAVE_VERSION:
        raise ValueError(f"Unsupported save version: {data.get('version')!r}")

    with world.lock:
        world.overrides = {k: dict(v) for k, v in (data.get("overrides") or {}).items()}
        world.cfg = merged(world.base_cfg, world.overrides)

        # 1. Restore Terrain
        td = data["terrain"]
        nx, ny, cell = int(td["nx"]), int(td["ny"]), float(td["cell"])
        terrain = Terrain(nx * cell, ny * cell, cell, float(world.cfg["terrain"]["ground_elevation_m"]))
        terrain.heights = _unpack_f64(td["heights_z_b64"], (ny, nx))
        terrain.original = _unpack_f64(td["original_z_b64"], (ny, nx))
        terrain.blasted[:] = False
        blasted_cells = td.get("blasted", [])
        if blasted_cells:
            terrain.blasted[np.asarray(blasted_cells, dtype=np.int64)] = True
        terrain.pop_dirty()
        terrain.pop_blasted_dirty()

        # 2. Restore RoadNetwork
        rd = data["roads"]
        rn = RoadNetwork(snap_m=float(rd["snap_m"]))
        rn.nodes = {int(k): (float(v[0]), float(v[1])) for k, v in rd["nodes"].items()}
        rn.adj = {
            int(k): {int(o): float(w) for o, w in nbrs.items()}
            for k, nbrs in rd["adj"].items()
        }
        rn.roads = {int(k): [int(n) for n in nids] for k, nids in rd["roads"].items()}
        rn._next_node_id = int(rd["next_node_id"])
        rn._next_road_id = int(rd["next_road_id"])

        # 3. Restore MineLayout (pits, dumps, plants, tsfs, drillholes)
        layout = MineLayout(roads=rn)
        ld = data["layout"]
        orig_flat = terrain.original.reshape(-1)

        for pd in ld["pits"]:
            x, y, w, l = pd["rect"]
            lp = tuple(pd["loading_point"]) if pd.get("loading_point") else None
            start_xy = lp if lp is not None else (x + w / 2.0, y + l / 2.0)
            pit = Pit(
                terrain, x, y, w, l,
                pd["depth"], pd["bench_height"],
                start_xy=start_xy,
                batter_angle_deg=pd["batter_angle_deg"],
                berm_width_m=pd["berm_width_m"],
                ramp=pd["ramp"],
            )
            # Re-anchor pre-mining surface to terrain.original rather than already-dug heights
            pit.surface = orig_flat[pit.order].copy()
            pit.bench_surfaces = [orig_flat[b_order].copy() for b_order in pit.bench_orders]
            pit.bench = int(pd["bench"])
            pit.ptr = int(pd["ptr"])
            pit.removed_bank_m3 = float(pd["removed_bank_m3"])
            pit.blasted_bank_m3 = float(pd["blasted_bank_m3"])
            pit.topsoil_stripped = bool(pd.get("topsoil_stripped", False))
            pit.topsoil_stripped_m3 = float(pd.get("topsoil_stripped_m3", 0.0))
            pit.topsoil_in_progress = bool(pd.get("topsoil_in_progress", False))
            pit.topsoil_thickness_m = float(pd.get("topsoil_thickness_m", 0.0))
            if pd.get("topsoil_cell_done_b64"):
                ts_mask = _unpack_bool(pd["topsoil_cell_done_b64"], pit.cells.size)
                pit.topsoil_cell_done = {int(c) for c in pit.cells[ts_mask]}
            elif pit.topsoil_stripped:
                pit.topsoil_cell_done = {int(c) for c in pit.cells}
            pit.free_dig_bank_m3 = float(pd.get("free_dig_bank_m3", 0.0))
            pit.overburden_free_dig_done = bool(pd.get("overburden_free_dig_done", False))
            pit.pushback_count = int(pd.get("pushback_count", 0))
            pit.pushback_rects = [list(r) for r in pd.get("pushback_rects", [])]
            restored_orders = None
            if pd.get("bench_orders_b64"):
                restored_orders = [_unpack_i32(b64) for b64 in pd["bench_orders_b64"]]
            elif pd.get("bench_orders"):
                restored_orders = [np.array(arr, dtype=np.int64) for arr in pd["bench_orders"]]
            if restored_orders is not None:
                pit.bench_orders = restored_orders
                pit.bench_surfaces = [orig_flat[b_order].copy() for b_order in pit.bench_orders]
                pit.bench_blasted = [np.zeros(b_order.size, dtype=np.float64) for b_order in pit.bench_orders]
                pit.bench_dug_done = [np.zeros(b_order.size, dtype=bool) for b_order in pit.bench_orders]
                pit.n_benches = len(pit.bench_orders)
                if pit.bench_orders:
                    pit.order = pit.bench_orders[0].copy()
                    pit.surface = pit.bench_surfaces[0].copy()
            for k, sparse in enumerate(pd["bench_blasted"]):
                pit.bench_blasted[k][:] = 0.0
                for slot, vol in sparse:
                    pit.bench_blasted[k][int(slot)] = float(vol)
            for k, packed in enumerate(pd["bench_dug_done"]):
                pit.bench_dug_done[k] = _unpack_bool(packed, pit.bench_orders[k].size)
            pit.bench_remaining_cells = [int(c) for c in pd["bench_remaining_cells"]]
            pit._cell_blasted_count = {int(k): int(v) for k, v in pd["cell_blasted_count"]}
            layout.add_pit(pit, loading_point=lp, pit_id=int(pd["id"]))

        for dd in ld["dumps"]:
            x, y, w, l = dd["rect"]
            tp = tuple(dd["tip_point"]) if dd.get("tip_point") else None
            tip_xy = tp if tp is not None else (x + w / 2.0, y + l / 2.0)
            dump = Dump(
                terrain, x, y, w, l,
                dd["lift_height"],
                tip_xy=tip_xy,
                kind=dd.get("kind", "waste"),
                waste_class=dd.get("waste_class"),
                repose_deg=float(dd.get("repose_deg", 90.0)),
            )
            dump.base = orig_flat[dump.order].copy()
            dump.lift = int(dd["lift"])
            dump.ptr = int(dd["ptr"])
            dump.placed_loose_m3 = float(dd["placed_loose_m3"])
            dump.placed_tonnes = float(dd["placed_tonnes"])
            dump.placed_gold_g = float(dd["placed_gold_g"])
            dump.placed_cu_t = float(dd.get("placed_cu_t", 0.0))
            dump.placed_fe_t = float(dd.get("placed_fe_t", 0.0))
            dump.placed_paf_t = float(dd.get("placed_paf_t", 0.0))
            if "max_lifts" in dd:
                dump.max_lifts = int(dd["max_lifts"])
            dump.extension_count = int(dd.get("extension_count", 0))
            dump.extension_rects = [list(r) for r in dd.get("extension_rects", [])]
            dump.rehab_frac = float(dd.get("rehab_frac", 0.0))
            dump.rehab_area_m2 = float(dd.get("rehab_area_m2", 0.0))
            dump.rehab_topsoil_t = float(dd.get("rehab_topsoil_t", 0.0))
            if dd.get("order_b64"):
                dump.order = _unpack_i32(dd["order_b64"])
                dump.base = orig_flat[dump.order].copy()
                dump.max_height = dump._compute_max_heights(dump.order)
                dump._design_max_height = dump.max_height.copy()
            elif dd.get("order"):
                dump.order = np.array(dd["order"], dtype=np.int64)
                dump.base = orig_flat[dump.order].copy()
                dump.max_height = dump._compute_max_heights(dump.order)
                dump._design_max_height = dump.max_height.copy()
            max_h_scale = float(dd.get("max_height_scale", 1.0))
            if dump.repose_deg < 89.5 and max_h_scale > 1.0 + 1e-6:
                dump.max_height = dump.max_height * max_h_scale
            if "placed_domains" in dd:
                dump.placed_domains = {k: float(v) for k, v in dd["placed_domains"].items()}
            layout.add_dump(dump, tip_point=tp, dump_id=int(dd["id"]))

        for pld in ld.get("plants", []):
            plant = ProcessingPlant(
                rect=tuple(pld["rect"]),
                throughput_tpd=pld["throughput_tpd"],
                recovery=pld["recovery"],
                route=pld.get("route", "cil"),
                unit_cost_usd_t=pld.get("unit_cost_usd_t"),
                state=pld["state"],
                ore_processed_t=pld["ore_processed_t"],
                gold_processed_g=pld["gold_processed_g"],
                gold_recovered_g=pld["gold_recovered_g"],
                gold_tailings_g=pld["gold_tailings_g"],
                cu_processed_t=pld.get("cu_processed_t", 0.0),
                cu_recovered_t=pld.get("cu_recovered_t", 0.0),
                cu_tailings_t=pld.get("cu_tailings_t", 0.0),
                fe_processed_t=pld.get("fe_processed_t", 0.0),
                fe_recovered_t=pld.get("fe_recovered_t", 0.0),
                fe_tailings_t=pld.get("fe_tailings_t", 0.0),
                tailings_solids_t=pld["tailings_solids_t"],
                processing_cost_usd=pld.get("processing_cost_usd", 0.0),
                active_time_s=pld["active_time_s"],
                iron_revenue_penalty_usd=float(pld.get("iron_revenue_penalty_usd", 0.0)),
            )
            layout.add_plant(plant, plant_id=int(pld["id"]))

        for td_tsf in ld.get("tsfs", []):
            x, y, w, l = td_tsf["rect"]
            tsf = TailingsFacility(
                terrain, x, y, w, l,
                dam_height_m=td_tsf["dam_height_m"],
                min_freeboard_m=td_tsf["min_freeboard_m"],
            )
            tsf.base_elevation_m = float(td_tsf["base_elevation_m"])
            tsf.solids_t = float(td_tsf["solids_t"])
            tsf.beach_volume_m3 = float(td_tsf["beach_volume_m3"])
            tsf.pond_volume_m3 = float(td_tsf["pond_volume_m3"])
            tsf.target_freeboard_m = td_tsf.get("target_freeboard_m")
            tsf.setpoint_status = str(td_tsf.get("setpoint_status", "none"))
            tsf.raises_count = int(td_tsf.get("raises_count", 0))
            if "base_dam_height_m" in td_tsf:
                tsf.base_dam_height_m = float(td_tsf["base_dam_height_m"])
            tsf.raise_target_height_m = td_tsf.get("raise_target_height_m")
            if isinstance(td_tsf.get("flux"), dict):
                for fk, fv in td_tsf["flux"].items():
                    if fk in tsf.flux:
                        tsf.flux[fk] = float(fv)
            layout.add_tsf(tsf, tsf_id=int(td_tsf["id"]))

        for wpd in ld.get("water_ponds", []):
            x, y, w, l = wpd["rect"]
            wp = WaterPond(
                terrain, x, y, w, l,
                kind=wpd.get("kind", "contact_pond"),
                depth_m=wpd["depth_m"],
                min_freeboard_m=wpd["min_freeboard_m"],
            )
            wp.base_elevation_m = float(wpd["base_elevation_m"])
            wp.volume_m3 = float(wpd["volume_m3"])
            wp.overflow_m3 = float(wpd.get("overflow_m3", 0.0))
            wp.last_overflow_m3_day = float(wpd.get("last_overflow_m3_day", 0.0))
            wp.target_depth_m = wpd.get("target_depth_m")
            wp.setpoint_status = str(wpd.get("setpoint_status", "none"))
            layout.add_water_pond(wp, pond_id=int(wpd["id"]))
        for cvd in ld.get("conveyors", []):
            layout.add_conveyor(
                int(cvd["stockpile_id"]), int(cvd["plant_id"]), cvd["points"],
                conveyor_id=int(cvd["id"]),
            )
        for ppd in ld.get("pipelines", []):
            layout.add_pipeline(
                int(ppd["plant_id"]), int(ppd["tsf_id"]), ppd["points"],
                pipeline_id=int(ppd["id"]),
            )
        for chd in ld.get("channels", []):
            layout.add_channel(
                chd["kind"], chd["points"],
                source=chd.get("source"), dest=chd.get("dest"),
                capacity_m3_day=chd.get("capacity_m3_day", 15000.0),
                channel_id=int(chd["id"]),
            )
        for wpp in ld.get("water_pipes", []):
            layout.add_water_pipe(
                wpp["points"],
                source=wpp.get("source"), dest=wpp.get("dest"),
                capacity_m3_day=wpp.get("capacity_m3_day", 3000.0),
                pipe_id=int(wpp["id"]),
            )
        for pmd in ld.get("pumps", []):
            layout.add_pump(
                pmd["x"], pmd["y"], pmd["z"],
                node=pmd.get("node"), pipe_id=pmd.get("pipe_id"),
                capacity_m3_day=pmd.get("capacity_m3_day", 3000.0),
                pump_id=int(pmd["id"]),
            )

        for dhd in ld.get("drillholes", []):
            layout.add_drillhole(
                dhd["x"], dhd["y"], dhd["collar_z"], dhd["depth_m"],
                dhd["intervals"], hole_id=int(dhd["id"]),
                primary_element=dhd.get("primary_element", "Au"),
                unit=dhd.get("unit", "g/t"),
            )

        layout._next_pit_id = int(ld["next_pit_id"])
        layout._next_dump_id = int(ld["next_dump_id"])
        layout._next_plant_id = int(ld["next_plant_id"])
        layout._next_tsf_id = int(ld["next_tsf_id"])
        layout._next_water_pond_id = int(ld.get("next_water_pond_id", layout._next_water_pond_id))
        layout._next_conveyor_id = int(ld.get("next_conveyor_id", layout._next_conveyor_id))
        layout._next_pipeline_id = int(ld.get("next_pipeline_id", layout._next_pipeline_id))
        layout._next_channel_id = int(ld.get("next_channel_id", layout._next_channel_id))
        layout._next_water_pipe_id = int(ld.get("next_water_pipe_id", layout._next_water_pipe_id))
        layout._next_pump_id = int(ld.get("next_pump_id", layout._next_pump_id))
        layout._next_drillhole_id = int(ld["next_drillhole_id"])

        # 4. Restore MineSim at exact sim_time_s
        sd = data["sim"]
        sim = MineSim.from_layout(world.cfg, terrain, layout)
        t_now = float(sd["sim_time_s"])
        sim.env = simpy.Environment(initial_time=t_now)
        sim._rebuild_excavator_pool(int(sd.get("excavator_count", 1)))
        sim.apply_bucket_upgrade_level(int(sd.get("bucket_upgrade_level", 0)))
        sim.equipment_capex_usd = float(sd.get("equipment_capex_usd", 0.0))
        sim.earthworks_cut_m3 = float(sd.get("earthworks_cut_m3", 0.0))
        sim.earthworks_fill_m3 = float(sd.get("earthworks_fill_m3", 0.0))
        sim.earthworks_capex_usd = float(sd.get("earthworks_capex_usd", 0.0))
        sim._blast_event = sim.env.event()
        sim._plant_process_started = False
        sim._water_process_started = False
        sim._last_plant_t = t_now
        sim._last_water_t = t_now
        sim._last_construction_t = t_now

        sim.cutoff_grade_gt = float(sd["cutoff_grade_gt"])
        if "powder_factor" in sd:
            sim.powder_factor = float(sd["powder_factor"])
        if "dispatch_mode" in sd:
            sim.dispatch_mode = str(sd["dispatch_mode"])
        sim.dump_queue_s = float(sd.get("dump_queue_s", 0.0))
        sim.active_scenario = str(sd.get("active_scenario", ""))
        sim.active_mission_id = sd.get("active_mission_id")
        if isinstance(sd.get("unlocked_missions"), list) and sd["unlocked_missions"]:
            sim.unlocked_missions = [str(m) for m in sd["unlocked_missions"]]
        if isinstance(sd.get("mission_best_stars"), dict):
            sim.mission_best_stars = {str(k): int(v) for k, v in sd["mission_best_stars"].items()}
        sim.expansion_actions_count = int(sd.get("expansion_actions_count", 0))
        sim.auto_blast = bool(sd["auto_blast"])
        sim.dewatering_on = bool(sd["dewatering_on"])
        sim.zero_discharge = bool(sd.get("zero_discharge", True))
        if "rainfall_mm_day" in sd:
            sim.rainfall_mm_day = float(sd["rainfall_mm_day"])
        if "evaporation_mm_day" in sd:
            sim.evaporation_mm_day = float(sd["evaporation_mm_day"])
        if "climate_profile" in sd:
            sim.climate_profile = str(sd["climate_profile"])
        if isinstance(sd.get("custom_monthly_rain"), list) and len(sd["custom_monthly_rain"]) == 12:
            sim.custom_monthly_rain = [float(v) for v in sd["custom_monthly_rain"]]
        if isinstance(sd.get("custom_monthly_evap"), list) and len(sd["custom_monthly_evap"]) == 12:
            sim.custom_monthly_evap = [float(v) for v in sd["custom_monthly_evap"]]
        if isinstance(sd.get("active_storm"), dict):
            sim.active_storm = {
                "label": str(sd["active_storm"].get("label", "Design Storm")),
                "start_s": float(sd["active_storm"].get("start_s", 0.0)),
                "duration_s": float(sd["active_storm"].get("duration_s", 86400.0)),
                "depth_mm": float(sd["active_storm"].get("depth_mm", 120.0)),
            }
        sim.storm_events_triggered = int(sd.get("storm_events_triggered", 0))
        sim.ard_treatment_on = bool(sd.get("ard_treatment_on", True))
        sim.excavator_busy_s = float(sd["excavator_busy_s"])
        sim.dug_t = float(sd["dug_t"])
        sim.dumped_t = float(sd["dumped_t"])
        sim.ore_dug_t = float(sd["ore_dug_t"])
        sim.waste_dug_t = float(sd["waste_dug_t"])
        sim.ore_dumped_t = float(sd["ore_dumped_t"])
        sim.waste_dumped_t = float(sd["waste_dumped_t"])
        sim.gold_dug_g = float(sd["gold_dug_g"])
        sim.gold_ore_g = float(sd["gold_ore_g"])
        sim.gold_waste_g = float(sd["gold_waste_g"])
        sim.cu_dug_t = float(sd.get("cu_dug_t", 0.0))
        sim.cu_ore_t = float(sd.get("cu_ore_t", 0.0))
        sim.cu_waste_t = float(sd.get("cu_waste_t", 0.0))
        sim.cu_processed_t = float(sd.get("cu_processed_t", 0.0))
        sim.cu_recovered_t = float(sd.get("cu_recovered_t", 0.0))
        sim.cu_tailings_t = float(sd.get("cu_tailings_t", 0.0))
        sim.fe_dug_t = float(sd.get("fe_dug_t", 0.0))
        sim.fe_ore_t = float(sd.get("fe_ore_t", 0.0))
        sim.fe_waste_t = float(sd.get("fe_waste_t", 0.0))
        sim.fe_processed_t = float(sd.get("fe_processed_t", 0.0))
        sim.fe_recovered_t = float(sd.get("fe_recovered_t", 0.0))
        sim.fe_tailings_t = float(sd.get("fe_tailings_t", 0.0))
        sim.ore_processed_t = float(sd["ore_processed_t"])
        sim.gold_processed_g = float(sd["gold_processed_g"])
        sim.gold_recovered_g = float(sd["gold_recovered_g"])
        sim.gold_tailings_g = float(sd["gold_tailings_g"])
        sim.tailings_solids_t = float(sd["tailings_solids_t"])
        sim.haul_tkm = float(sd["haul_tkm"])
        sim.loads_dumped = int(sd["loads_dumped"])
        sim.blasted_bank_m3 = float(sd["blasted_bank_m3"])
        sim.free_dig_bank_m3 = float(sd.get("free_dig_bank_m3", 0.0))
        sim.topsoil_stripped_m3 = float(sd.get("topsoil_stripped_m3", 0.0))
        sim.topsoil_stripped_t = float(sd.get("topsoil_stripped_t", 0.0))
        sim.topsoil_rehab_t = float(sd.get("topsoil_rehab_t", 0.0))
        sim.rehab_cost_usd = float(sd.get("rehab_cost_usd", 0.0))
        sim.availability_factor = float(sd.get("availability_factor", 1.0))
        sim._pit_flooded = bool(sd.get("pit_flooded", False))
        if isinstance(sd.get("pad_halted"), dict):
            sim._pad_halted = {int(k): bool(v) for k, v in sd["pad_halted"].items()}
        sim.blueprint = BlueprintPlan.from_save_dict(sd.get("blueprint"), cfg=world.cfg)
        sim.events = EventEngine.from_dict(
            sd.get("events"),
            seed=int(sim.block_model.seed),
            deposit=str(sim.block_model.deposit),
        )
        sim.event_revenue_delta_usd = float(sd.get("event_revenue_delta_usd", 0.0))
        sim.event_opex_delta_usd = float(sd.get("event_opex_delta_usd", 0.0))
        sim._last_event_dug_t = float(sim.dug_t)
        if sim.blueprint.has_pending_approved():
            sim.ensure_construction_process()
        sim.explosives_kg = float(sd["explosives_kg"])
        if "investor_budget_usd" in sd:
            sim.investor_budget_usd = float(sd["investor_budget_usd"])
        if isinstance(sd.get("cashflow_history"), list) and sd["cashflow_history"]:
            sim.cashflow_history = [dict(pt) for pt in sd["cashflow_history"]]
        else:
            sim.cashflow_history = []
            sim.record_cashflow_point(force=True)
        sim.water = WaterBalance(**{k: float(v) for k, v in sd["water"].items()})

        if sd["active_pit_id"] is not None and sd["active_dump_id"] is not None:
            sim.assign_excavator(
                int(sd["active_pit_id"]),
                int(sd["active_dump_id"]),
                stockpile_id=int(sd["active_stockpile_id"]) if sd["active_stockpile_id"] is not None else None,
                paf_dump_id=int(sd["active_paf_dump_id"]) if sd.get("active_paf_dump_id") is not None else None,
                spawn_trucks=False,
            )

        for ea in sd.get("excavator_assignments") or []:
            ex_id = int(ea.get("id", 0))
            if 1 <= ex_id <= len(sim._excavator_slots):
                sim._excavator_slots[ex_id - 1]["busy_s"] = float(ea.get("busy_s", 0.0))
                if ea.get("pit_id") is not None and ea.get("dump_id") is not None:
                    sim.assign_excavator(
                        int(ea["pit_id"]),
                        int(ea["dump_id"]),
                        stockpile_id=int(ea["stockpile_id"]) if ea.get("stockpile_id") is not None else None,
                        paf_dump_id=int(ea["paf_dump_id"]) if ea.get("paf_dump_id") is not None else None,
                        spawn_trucks=False,
                        excavator_id=ex_id,
                    )

        sim._next_id = int(sd["next_truck_id"])
        for td_tr in sd["trucks"]:
            tr = Truck(
                id=int(td_tr["id"]),
                payload_t=float(td_tr["payload_t"]),
                gold_g=float(td_tr["gold_g"]),
                cu_t=float(td_tr.get("cu_t", 0.0)),
                fe_t=float(td_tr.get("fe_t", 0.0)),
                paf_t=float(td_tr.get("paf_t", 0.0)),
                domains={k: float(v) for k, v in td_tr.get("domains", {"overburden": 0.0, "oxide": 0.0, "transition": 0.0, "sulfide": 0.0}).items()},
                material=str(td_tr.get("material", "waste")),
                loads=int(td_tr["loads"]),
                queue_time_s=float(td_tr["queue_time_s"]),
                retire=bool(td_tr["retire"]),
                route=sim.route,
            )
            tr.set("queue", t_now)
            sim.trucks.append(tr)
            if sim.ready:
                sim.env.process(sim._truck_cycle(tr))

        if layout.plants:
            sim.ensure_plant_process()
        if layout.tsfs or layout.pits or layout.water_ponds or layout.dumps:
            sim.ensure_water_process()
        if isinstance(sd.get("topsoil_ops"), dict):
            topd = sd["topsoil_ops"]
            sim.resume_topsoil_stripping(
                int(topd["pit_id"]),
                int(topd["topsoil_id"]),
                windrow_m3=float(topd.get("windrow_m3", 0.0)),
                windrow_t=float(topd.get("windrow_t", 0.0)),
                lanes_cleared_to=topd.get("lanes_cleared_to"),
                lanes_done=topd.get("lanes_done"),
                started_t=topd.get("started_t"),
            )

        terrain.pop_dirty()
        terrain.pop_blasted_dirty()

        world.sim = sim
        world.running = False
        world.speed = float(data.get("speed", world.cfg["simulation"]["default_speed"]))
        world.pending = None
        world.clicks = [list(p) for p in data.get("clicks", [])]
        world.agent_history = []
        world.scenario += 1


def save_project(world: World, name: str, saves_dir: Path | None = None) -> dict:
    """Save the current world to ``saves_dir/<name>.json``."""
    base = SAVES_DIR if saves_dir is None else saves_dir
    safe = sanitize_name(name)
    base.mkdir(parents=True, exist_ok=True)
    payload = _serialize_world(world, safe)
    path = base / f"{safe}.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return {
        "name": safe,
        "path": str(path),
        "saved_at": payload["saved_at"],
        "size_bytes": path.stat().st_size,
    }


def load_project(world: World, name: str, saves_dir: Path | None = None) -> dict:
    """Load a saved project from ``saves_dir/<name>.json`` into ``world``."""
    base = SAVES_DIR if saves_dir is None else saves_dir
    safe = sanitize_name(name)
    path = base / f"{safe}.json"
    if not path.exists():
        raise FileNotFoundError(f"Saved project '{safe}' not found.")
    data = json.loads(path.read_text(encoding="utf-8"))
    _restore_world(world, data)
    return {
        "name": safe,
        "saved_at": data.get("saved_at", ""),
        "sim_time_s": float(data["sim"]["sim_time_s"]),
    }


def list_projects(saves_dir: Path | None = None) -> list[dict]:
    """List saved projects in ``saves_dir``, newest first."""
    base = SAVES_DIR if saves_dir is None else saves_dir
    if not base.exists():
        return []
    out: list[dict] = []
    for path in sorted(base.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            out.append(
                {
                    "name": path.stem,
                    "saved_at": data.get("saved_at", ""),
                    "sim_time_s": round(float(data.get("sim", {}).get("sim_time_s", 0.0)), 1),
                    "pits": len(data.get("layout", {}).get("pits", [])),
                    "dumps": len(data.get("layout", {}).get("dumps", [])),
                }
            )
        except (ValueError, KeyError, OSError):
            continue
    return out
