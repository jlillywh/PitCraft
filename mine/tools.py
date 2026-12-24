"""Build and control tools with proposals for PitCraft (used by commands and the agent).

Each tool is a plain function taking ``world`` plus keyword arguments and
returning ``{"ok": bool, "message": str, ...}``. Build tools store a proposal
in ``world.pending`` (one at a time; a new valid proposal replaces the old)
rather than modifying the layout directly. Call ``confirm_build`` to build it
or ``cancel_build`` to drop it.
"""
from __future__ import annotations

import math
from typing import Callable, Sequence

from . import commands, inbox
from .autoroute import plan_auto_haul_roads
from .construction import STAGE_EXPANSION
from .geotech import evaluate_pit_stability
from .plant import (
    PROCESSING_ROUTES,
    ProcessingPlant,
    estimate_channel_capex_usd,
    estimate_conveyor_capex_usd,
    estimate_paf_dump_capex_usd,
    estimate_pipeline_capex_usd,
    estimate_plant_capex_usd,
    estimate_pump_capex_usd,
    estimate_road_capex_usd,
    estimate_tsf_capex_usd,
    estimate_water_pipe_capex_usd,
    estimate_water_pond_capex_usd,
)
from .roads import RoadNetwork
from .terrain import Dump, Pit, bench_setback
from .water import WATER_POND_KINDS, TailingsFacility, WaterPond
from .world import World

MIN_SIDE_M = 10.0
MAX_SIDE_M = 400.0
MIN_DEPTH_M = 5.0
MAX_DEPTH_M = 100.0
MIN_LIFT_M = 1.0
MAX_LIFT_M = 50.0
DEFAULT_ACCESS_M = 20.0
DEFAULT_LOADING_OFFSET_M = 5.0
EPS = 1e-9


# --- validation & geometry helpers ------------------------------------------
def _to_float(val, name: str) -> float:
    if isinstance(val, bool) or val is None:
        raise ValueError(f"{name} must be a number.")
    f = float(val)
    if not math.isfinite(f):
        raise ValueError(f"{name} must be a finite number.")
    return f


def _to_int(val, name: str) -> int:
    if isinstance(val, bool) or val is None:
        raise ValueError(f"{name} must be an integer.")
    if isinstance(val, float) and not val.is_integer():
        raise ValueError(f"{name} must be an integer.")
    return int(val)


def _map_bounds(world: World) -> tuple[float, float]:
    t = world.sim.terrain
    return t.nx * t.cell, t.ny * t.cell


def _access_m(world: World) -> float:
    return float(world.cfg.get("roads", {}).get("access_m", DEFAULT_ACCESS_M))


def _loading_offset_m(world: World) -> float:
    return float(world.cfg.get("roads", {}).get("loading_offset_m", DEFAULT_LOADING_OFFSET_M))


def _resolve_rect(
    x: float | None,
    y: float | None,
    cx: float | None,
    cy: float | None,
    width: float,
    length: float,
) -> tuple[float, float, float, float]:
    has_sw = x is not None or y is not None
    has_center = cx is not None or cy is not None
    if has_sw and has_center:
        raise ValueError("Provide either south-west corner (x, y) or centre (cx, cy), not both.")
    if not has_sw and not has_center:
        raise ValueError("Provide either south-west corner (x, y) or centre (cx, cy).")
    if has_sw:
        if x is None or y is None:
            raise ValueError("Both x and y are required when specifying the south-west corner.")
        x0, y0 = _to_float(x, "x"), _to_float(y, "y")
    else:
        if cx is None or cy is None:
            raise ValueError("Both cx and cy are required when specifying the centre.")
        x0 = _to_float(cx, "cx") - width / 2.0
        y0 = _to_float(cy, "cy") - length / 2.0
    return x0, y0, width, length


def _rect_inside_map(rect: tuple[float, float, float, float], map_w: float, map_l: float) -> bool:
    x0, y0, w, l = rect
    return x0 >= -EPS and y0 >= -EPS and x0 + w <= map_w + EPS and y0 + l <= map_l + EPS


def _rects_overlap(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> bool:
    """True if two axis-aligned rectangles overlap with positive interior area."""
    ax, ay, aw, al = a
    bx, by, bw, bl = b
    return (
        ax < bx + bw - EPS
        and ax + aw > bx + EPS
        and ay < by + bl - EPS
        and ay + al > by + EPS
    )


def _check_footprint_free(world: World, rect: tuple[float, float, float, float], kind: str) -> str | None:
    map_w, map_l = _map_bounds(world)
    if not _rect_inside_map(rect, map_w, map_l):
        return f"Proposed {kind} extends outside the {map_w:g} x {map_l:g} m map."
    layout = world.layout
    for pid, pit in layout.pits.items():
        if _rects_overlap(rect, pit.rect):
            return f"Proposed {kind} overlaps existing pit {pid}."
    for did, dump in layout.dumps.items():
        if _rects_overlap(rect, dump.rect):
            return f"Proposed {kind} overlaps existing dump {did}."
    for plid, plant in layout.plants.items():
        if _rects_overlap(rect, plant.rect):
            return f"Proposed {kind} overlaps existing plant {plid}."
    for tid, tsf in layout.tsfs.items():
        if _rects_overlap(rect, tsf.rect):
            return f"Proposed {kind} overlaps existing TSF {tid}."
    for wpid, wp in layout.water_ponds.items():
        if _rects_overlap(rect, wp.rect):
            return f"Proposed {kind} overlaps existing water pond {wpid}."
    rn = layout.roads
    for rid, nids in rn.roads.items():
        for u, v in zip(nids, nids[1:]):
            if _segment_crosses_rect(rn.nodes[u], rn.nodes[v], rect):
                return f"Proposed {kind} overlaps existing haul road {rid}."
    return None


def _segment_crosses_rect(
    p0: tuple[float, float],
    p1: tuple[float, float],
    rect: tuple[float, float, float, float],
) -> bool:
    """True if segment p0->p1 enters the open interior of rect (Liang-Barsky)."""
    x0, y0 = p0
    x1, y1 = p1
    rx0, ry0, rw, rl = rect
    rx1, ry1 = rx0 + rw, ry0 + rl
    dx = x1 - x0
    dy = y1 - y0
    t_min, t_max = 0.0, 1.0

    if abs(dx) <= EPS:
        if not (rx0 + EPS < x0 < rx1 - EPS):
            return False
    else:
        tx1 = (rx0 - x0) / dx
        tx2 = (rx1 - x0) / dx
        t_min = max(t_min, min(tx1, tx2))
        t_max = min(t_max, max(tx1, tx2))

    if abs(dy) <= EPS:
        if not (ry0 + EPS < y0 < ry1 - EPS):
            return False
    else:
        ty1 = (ry0 - y0) / dy
        ty2 = (ry1 - y0) / dy
        t_min = max(t_min, min(ty1, ty2))
        t_max = min(t_max, max(ty1, ty2))

    return t_max - t_min > EPS


def _point_to_rect_distance(
    px: float, py: float, rect: tuple[float, float, float, float]
) -> float:
    x0, y0, w, l = rect
    cx = min(max(px, x0), x0 + w)
    cy = min(max(py, y0), y0 + l)
    return math.hypot(px - cx, py - cy)


def _offset_outside_rect(
    px: float,
    py: float,
    rect: tuple[float, float, float, float],
    offset: float,
    map_bounds: tuple[float, float] | None = None,
) -> tuple[float, float]:
    """Return the point ``offset`` m outside ``rect`` nearest to (px, py)."""
    x0, y0, w, l = rect
    x1, y1 = x0 + w, y0 + l
    cx = min(max(px, x0), x1)
    cy = min(max(py, y0), y1)
    dx, dy = px - cx, py - cy
    dist = math.hypot(dx, dy)
    if dist > EPS:
        ax = cx + offset * dx / dist
        ay = cy + offset * dy / dist
    else:
        # Point lies on an edge or inside the rectangle; step outward from nearest edge.
        edges = [
            (px - x0, (x0 - offset, cy)),
            (x1 - px, (x1 + offset, cy)),
            (py - y0, (cx, y0 - offset)),
            (y1 - py, (cx, y1 + offset)),
        ]
        _, (ax, ay) = min(edges, key=lambda item: item[0])
    if map_bounds is not None:
        map_w, map_l = map_bounds
        ax = min(max(ax, 0.0), map_w)
        ay = min(max(ay, 0.0), map_l)
    return ax, ay


def _access_point_for_rect(
    roads: RoadNetwork,
    rect: tuple[float, float, float, float],
    max_dist: float,
    offset: float,
    map_bounds: tuple[float, float] | None = None,
) -> tuple[float, float] | None:
    """Find the access point ``offset`` m outside ``rect`` nearest to the first road end within ``max_dist``."""
    # Prefer the first road (by creation order) that has an end point within max_dist.
    for rid in sorted(roads.roads):
        rnodes = roads.roads[rid]
        if not rnodes:
            continue
        ends = [roads.nodes[rnodes[0]]]
        if rnodes[-1] != rnodes[0]:
            ends.append(roads.nodes[rnodes[-1]])
        close = [
            (_point_to_rect_distance(px, py, rect), px, py)
            for px, py in ends
            if _point_to_rect_distance(px, py, rect) <= max_dist + EPS
        ]
        if close:
            _, px, py = min(close, key=lambda item: item[0])
            return _offset_outside_rect(px, py, rect, offset, map_bounds)

    # Fallback: any intermediate road vertex within max_dist.
    best: tuple[float, float, float] | None = None
    for px, py in roads.nodes.values():
        d = _point_to_rect_distance(px, py, rect)
        if d <= max_dist + EPS and (best is None or d < best[0]):
            best = (d, px, py)
    if best is not None:
        return _offset_outside_rect(best[1], best[2], rect, offset, map_bounds)
    return None


def _refresh_access_points(world: World) -> None:
    """Populate missing loading_point / tip_point on pits/dumps that now have a road within access_m."""
    layout = world.layout
    max_dist = _access_m(world)
    offset = _loading_offset_m(world)
    bounds = _map_bounds(world)
    for pid, pit in layout.pits.items():
        if pid not in layout.loading_points:
            lp = _access_point_for_rect(layout.roads, pit.rect, max_dist, offset, bounds)
            if lp is not None:
                layout.set_loading_point(pid, lp)
    for did, dump in layout.dumps.items():
        if did not in layout.tip_points:
            tp = _access_point_for_rect(layout.roads, dump.rect, max_dist, offset, bounds)
            if tp is not None:
                layout.set_tip_point(did, tp)


# --- build tools (propose / confirm / cancel) -------------------------------
def propose_pit(
    world: World,
    width: float,
    length: float,
    depth: float,
    x: float | None = None,
    y: float | None = None,
    cx: float | None = None,
    cy: float | None = None,
    bench_height: float | None = None,
    batter_angle_deg: float | None = None,
    berm_width_m: float | None = None,
) -> dict:
    """Propose a rectangular pit (does not build until confirm_build is called)."""
    pd = world.cfg.get("pit_design", {})
    try:
        w = _to_float(width, "width")
        l = _to_float(length, "length")
        d = _to_float(depth, "depth")
        bh = (
            float(pd.get("bench_height_m", world.cfg["pit"]["bench_height_m"]))
            if bench_height is None
            else _to_float(bench_height, "bench_height")
        )
        batter = (
            float(pd.get("batter_angle_deg", 70.0))
            if batter_angle_deg is None
            else _to_float(batter_angle_deg, "batter_angle_deg")
        )
        berm = (
            float(pd.get("berm_width_m", 4.0))
            if berm_width_m is None
            else _to_float(berm_width_m, "berm_width_m")
        )
        rect = _resolve_rect(x, y, cx, cy, w, l)
    except ValueError as e:
        return {"ok": False, "message": str(e)}

    if not (MIN_SIDE_M <= w <= MAX_SIDE_M and MIN_SIDE_M <= l <= MAX_SIDE_M):
        return {
            "ok": False,
            "message": f"Pit width and length must be between {MIN_SIDE_M:g} and {MAX_SIDE_M:g} m.",
        }
    if not (MIN_DEPTH_M <= d <= MAX_DEPTH_M):
        return {
            "ok": False,
            "message": f"Pit depth must be between {MIN_DEPTH_M:g} and {MAX_DEPTH_M:g} m.",
        }
    if bh <= 0 or bh > d:
        return {"ok": False, "message": f"Bench height must be positive and at most pit depth ({d:g} m)."}
    if not (0.0 < batter <= 90.0):
        return {"ok": False, "message": "Batter angle must be greater than 0 and at most 90 degrees."}
    if berm < 0.0:
        return {"ok": False, "message": "Berm width must be non-negative."}

    ramp = bool(pd.get("ramp", True))
    with world.lock:
        err = _check_footprint_free(world, rect, "pit")
        if err:
            return {"ok": False, "message": err}
        x0, y0, w, l = rect
        preview = Pit(
            world.sim.terrain,
            x0, y0, w, l, d, bh,
            start_xy=(x0 + w / 2.0, y0 + l / 2.0),
            batter_angle_deg=batter,
            berm_width_m=berm,
            ramp=ramp,
        )
        vol = preview.design_volume_m3
        tonnes = vol * world.sim.density
        bm = world.sim.block_model
        gt = evaluate_pit_stability(
            depth_m=d,
            bench_height_m=bh,
            batter_angle_deg=batter,
            berm_width_m=berm,
            density_t_m3=world.sim.density,
            overburden_depth_m=bm.overburden_depth_m,
            oxide_depth_m=bm.oxide_depth_m,
            transition_depth_m=bm.transition_depth_m,
            dewatering_on=world.sim.dewatering_on,
            pit_water_m3=0.0,
            pit_area_m2=w * l,
            min_safe_fos=float(pd.get("min_safe_fos", 1.30)),
            critical_fos=float(pd.get("critical_fos", 1.10)),
        )
        proposal = {
            "type": "pit",
            "rect": [x0, y0, w, l],
            "depth": d,
            "bench_height": bh,
            "batter_angle_deg": batter,
            "berm_width_m": berm,
            "ramp": ramp,
            "design_volume_m3": vol,
            "design_tonnes": tonnes,
            "geotech": gt,
        }
        world.pending = proposal

    warn = ""
    if gt["stability_status"] == "unstable":
        warn = " WARNING: high wall collapse risk (FoS < 1.10) — flatten batter angle or widen catch berm!"
    elif gt["stability_status"] == "caution":
        warn = " Note: marginal wall stability (FoS < 1.30) — consider widening the catch berm."
    return {
        "ok": True,
        "message": (
            f"Proposed pit {w:g} x {l:g} m, {d:g} m deep "
            f"(batter {batter:g} deg, berm {berm:g} m) at SW ({x0:g}, {y0:g}) "
            f"({vol:,.0f} bank m3, {tonnes:,.0f} t). "
            f"Overall slope {gt['overall_slope_deg']:.1f} deg, wall FoS {gt['wall_fos']:.2f} ({gt['stability_status'].upper()}).{warn} "
            f"Confirm to build or cancel."
        ),
        "proposal": proposal,
    }


def _propose_pad(
    world: World,
    width: float,
    length: float,
    lift_height: float | None,
    x: float | None,
    y: float | None,
    cx: float | None,
    cy: float | None,
    pad_type: str,
    kind: str,
    label: str,
) -> dict:
    try:
        w = _to_float(width, "width")
        l = _to_float(length, "length")
        lh = (
            float(world.cfg["dump"]["lift_height_m"])
            if lift_height is None
            else _to_float(lift_height, "lift_height")
        )
        rect = _resolve_rect(x, y, cx, cy, w, l)
    except ValueError as e:
        return {"ok": False, "message": str(e)}

    if not (MIN_SIDE_M <= w <= MAX_SIDE_M and MIN_SIDE_M <= l <= MAX_SIDE_M):
        return {
            "ok": False,
            "message": f"{label.capitalize()} width and length must be between {MIN_SIDE_M:g} and {MAX_SIDE_M:g} m.",
        }
    if not (MIN_LIFT_M <= lh <= MAX_LIFT_M):
        return {
            "ok": False,
            "message": f"{label.capitalize()} lift height must be between {MIN_LIFT_M:g} and {MAX_LIFT_M:g} m.",
        }

    with world.lock:
        err = _check_footprint_free(world, rect, label)
        if err:
            return {"ok": False, "message": err}
        x0, y0, w, l = rect
        proposal = {
            "type": pad_type,
            "kind": kind,
            "rect": [x0, y0, w, l],
            "lift_height": lh,
        }
        world.pending = proposal

    lift_cap = w * l * lh
    return {
        "ok": True,
        "message": (
            f"Proposed {label} {w:g} x {l:g} m, {lh:g} m lifts at SW ({x0:g}, {y0:g}) "
            f"({lift_cap:,.0f} loose m3 per lift). Confirm to build or cancel."
        ),
        "proposal": proposal,
    }


def propose_dump(
    world: World,
    width: float,
    length: float,
    lift_height: float | None = None,
    x: float | None = None,
    y: float | None = None,
    cx: float | None = None,
    cy: float | None = None,
) -> dict:
    """Propose a rectangular waste dump (does not build until confirm_build is called)."""
    return _propose_pad(world, width, length, lift_height, x, y, cx, cy, "dump", "waste", "dump")


def propose_stockpile(
    world: World,
    width: float,
    length: float,
    lift_height: float | None = None,
    x: float | None = None,
    y: float | None = None,
    cx: float | None = None,
    cy: float | None = None,
) -> dict:
    """Propose a rectangular ore stockpile (does not build until confirm_build is called)."""
    return _propose_pad(world, width, length, lift_height, x, y, cx, cy, "stockpile", "ore", "ore stockpile")


def propose_paf_dump(
    world: World,
    width: float,
    length: float,
    lift_height: float | None = None,
    x: float | None = None,
    y: float | None = None,
    cx: float | None = None,
    cy: float | None = None,
) -> dict:
    """Propose an engineered PAF (Potentially Acid Forming) waste dump for confirmation."""
    return _propose_pad(world, width, length, lift_height, x, y, cx, cy, "paf_dump", "waste", "PAF waste dump")


def propose_topsoil_stockpile(
    world: World,
    width: float,
    length: float,
    lift_height: float | None = None,
    x: float | None = None,
    y: float | None = None,
    cx: float | None = None,
    cy: float | None = None,
) -> dict:
    """Propose a dedicated organic Topsoil Stockpile for reclamation (required before topsoil stripping)."""
    lh = 5.0 if lift_height is None else lift_height
    return _propose_pad(world, width, length, lh, x, y, cx, cy, "topsoil", "topsoil", "topsoil stockpile")


def propose_plant(
    world: World,
    width: float | None = None,
    length: float | None = None,
    x: float | None = None,
    y: float | None = None,
    cx: float | None = None,
    cy: float | None = None,
    throughput_tpd: float | None = None,
    recovery: float | None = None,
    route: str | None = None,
) -> dict:
    """Propose a processing plant ('cil', 'heap_leach', 'flotation', or 'beneficiation') for confirmation."""
    pl = world.cfg.get("plant", {})
    default_route = world.sim.block_model.preset.get("default_route", "cil")
    rt = default_route if route is None else str(route).strip().lower().replace("-", "_")
    if rt not in PROCESSING_ROUTES:
        return {
            "ok": False,
            "message": f"Unknown processing route {route!r}. Choose from: {', '.join(PROCESSING_ROUTES)}.",
        }
    spec = PROCESSING_ROUTES[rt]
    try:
        w = float(pl.get("default_width_m", 60.0)) if width is None else _to_float(width, "width")
        l = float(pl.get("default_length_m", 40.0)) if length is None else _to_float(length, "length")
        default_tpd = float(pl.get("throughput_tpd", spec["default_tpd"])) if rt == "cil" else float(spec["default_tpd"])
        default_rec = float(pl.get("recovery", spec["default_recovery"])) if rt == "cil" else float(spec["default_recovery"])
        tpd = default_tpd if throughput_tpd is None else _to_float(throughput_tpd, "throughput_tpd")
        rec = default_rec if recovery is None else _to_float(recovery, "recovery")
        rect = _resolve_rect(x, y, cx, cy, w, l)
    except ValueError as e:
        return {"ok": False, "message": str(e)}

    if not (MIN_SIDE_M <= w <= MAX_SIDE_M and MIN_SIDE_M <= l <= MAX_SIDE_M):
        return {"ok": False, "message": f"Plant width and length must be between {MIN_SIDE_M:g} and {MAX_SIDE_M:g} m."}
    if tpd <= 0.0:
        return {"ok": False, "message": "Plant throughput_tpd must be positive."}
    if not (0.0 < rec <= 1.0):
        return {"ok": False, "message": "Plant recovery must be between 0 and 1."}

    unit_cost = float(world.cfg.get("economics", {}).get("processing_cost_usd_t", spec["cost_usd_t"])) if rt == "cil" else float(spec["cost_usd_t"])
    with world.lock:
        err = _check_footprint_free(world, rect, "processing plant")
        if err:
            return {"ok": False, "message": err}
        x0, y0, w, l = rect
        proposal = {
            "type": "plant",
            "route": rt,
            "rect": [x0, y0, w, l],
            "throughput_tpd": tpd,
            "recovery": rec,
            "unit_cost_usd_t": unit_cost,
        }
        world.pending = proposal

    return {
        "ok": True,
        "message": (
            f"Proposed processing plant {w:g} x {l:g} m ({spec['label']}) at SW ({x0:g}, {y0:g}) "
            f"({tpd:,.0f} t/day, {rec:.0%} base recovery, ${unit_cost:g}/t). Confirm to build or cancel."
        ),
        "proposal": proposal,
    }


def propose_tsf(
    world: World,
    width: float | None = None,
    length: float | None = None,
    x: float | None = None,
    y: float | None = None,
    cx: float | None = None,
    cy: float | None = None,
    dam_height_m: float | None = None,
) -> dict:
    """Propose a rectangular Tailings Storage Facility (TSF) for confirmation."""
    tl = world.cfg.get("tailings", {})
    try:
        w = float(tl.get("default_width_m", 120.0)) if width is None else _to_float(width, "width")
        l = float(tl.get("default_length_m", 100.0)) if length is None else _to_float(length, "length")
        dh = float(tl.get("dam_height_m", 15.0)) if dam_height_m is None else _to_float(dam_height_m, "dam_height_m")
        fb = float(tl.get("min_freeboard_m", 2.0))
        rect = _resolve_rect(x, y, cx, cy, w, l)
    except ValueError as e:
        return {"ok": False, "message": str(e)}

    if not (MIN_SIDE_M <= w <= MAX_SIDE_M and MIN_SIDE_M <= l <= MAX_SIDE_M):
        return {"ok": False, "message": f"TSF width and length must be between {MIN_SIDE_M:g} and {MAX_SIDE_M:g} m."}
    if not (3.0 <= dh <= 60.0):
        return {"ok": False, "message": "TSF dam height must be between 3 and 60 m."}
    if fb >= dh:
        fb = max(0.5, dh * 0.15)

    with world.lock:
        err = _check_footprint_free(world, rect, "tailings facility")
        if err:
            return {"ok": False, "message": err}
        x0, y0, w, l = rect
        proposal = {
            "type": "tsf",
            "rect": [x0, y0, w, l],
            "dam_height_m": dh,
            "min_freeboard_m": fb,
        }
        world.pending = proposal

    cap_m3 = w * l * (dh - fb)
    return {
        "ok": True,
        "message": (
            f"Proposed TSF {w:g} x {l:g} m, {dh:g} m dam at SW ({x0:g}, {y0:g}) "
            f"({cap_m3:,.0f} m3 storage below {fb:g} m freeboard). Confirm to build or cancel."
        ),
        "proposal": proposal,
    }


def propose_haul_road(world: World, points: Sequence[Sequence[float]]) -> dict:
    """Propose a haul road polyline (does not build until confirm_build is called)."""
    if not isinstance(points, Sequence) or isinstance(points, (str, bytes)) or len(points) < 2:
        return {"ok": False, "message": "A haul road needs at least 2 [x, y] points."}

    pts: list[list[float]] = []
    for idx, p in enumerate(points):
        if not isinstance(p, Sequence) or isinstance(p, (str, bytes)) or len(p) != 2:
            return {"ok": False, "message": f"Road point {idx + 1} must be an [x, y] pair."}
        try:
            px, py = _to_float(p[0], f"points[{idx}][0]"), _to_float(p[1], f"points[{idx}][1]")
        except ValueError as e:
            return {"ok": False, "message": str(e)}
        pts.append([px, py])

    total_len = sum(
        math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:])
    )
    if total_len <= EPS:
        return {"ok": False, "message": "Haul road must have positive length."}

    with world.lock:
        map_w, map_l = _map_bounds(world)
        for px, py in pts:
            if not (-EPS <= px <= map_w + EPS and -EPS <= py <= map_l + EPS):
                return {
                    "ok": False,
                    "message": f"Road point ({px:g}, {py:g}) is outside the {map_w:g} x {map_l:g} m map.",
                }
        for pid, pit in world.layout.pits.items():
            for a, b in zip(pts, pts[1:]):
                if _segment_crosses_rect((a[0], a[1]), (b[0], b[1]), pit.rect):
                    return {
                        "ok": False,
                        "message": f"Proposed haul road crosses pit {pid} footprint.",
                    }
        proposal = {"type": "road", "points": pts}
        world.pending = proposal

    return {
        "ok": True,
        "message": (
            f"Proposed haul road with {len(pts)} points ({total_len:.0f} m). "
            "Confirm to build or cancel."
        ),
        "proposal": proposal,
    }


def _nearest_edge_point(rect: tuple[float, float, float, float], target_xy: tuple[float, float]) -> list[float]:
    x0, y0, w, l = rect
    x1, y1 = x0 + w, y0 + l
    tx, ty = target_xy
    cx = min(max(tx, x0), x1)
    cy = min(max(ty, y0), y1)
    return [round(cx, 2), round(cy, 2)]


def _rect_center(rect: tuple[float, float, float, float]) -> tuple[float, float]:
    return rect[0] + rect[2] * 0.5, rect[1] + rect[3] * 0.5


def propose_conveyor(
    world: World,
    points: Sequence[Sequence[float]] | None = None,
    stockpile_id: int | None = None,
    plant_id: int | None = None,
) -> dict:
    """Propose an overland Ore Conveyor connecting an Ore Stockpile to a Processing Plant."""
    with world.lock:
        layout = world.layout
        ore_piles = {did: d for did, d in layout.dumps.items() if d.kind == "ore"}
        if not ore_piles:
            return {"ok": False, "message": "Build an Ore Stockpile before building an Ore Conveyor."}
        if not layout.plants:
            return {"ok": False, "message": "Build a Processing Plant before building an Ore Conveyor."}

        max_dist = max(_access_m(world), 25.0)
        map_w, map_l = _map_bounds(world)

        if points is not None:
            if not isinstance(points, Sequence) or isinstance(points, (str, bytes)) or len(points) < 2:
                return {"ok": False, "message": "Conveyor needs at least 2 [x, y] waypoints."}
            pts: list[list[float]] = []
            for idx, p in enumerate(points):
                if not isinstance(p, Sequence) or isinstance(p, (str, bytes)) or len(p) != 2:
                    return {"ok": False, "message": f"Conveyor point {idx + 1} must be an [x, y] pair."}
                try:
                    px, py = _to_float(p[0], f"points[{idx}][0]"), _to_float(p[1], f"points[{idx}][1]")
                except ValueError as e:
                    return {"ok": False, "message": str(e)}
                if not (-EPS <= px <= map_w + EPS and -EPS <= py <= map_l + EPS):
                    return {"ok": False, "message": f"Conveyor point ({px:g}, {py:g}) is outside the map."}
                pts.append([round(px, 2), round(py, 2)])

            def _best_match(pt, items):
                best = None
                for iid, obj in items.items():
                    d = _point_to_rect_distance(pt[0], pt[1], obj.rect)
                    if d <= max_dist + EPS and (best is None or d < best[0]):
                        best = (d, iid)
                return best[1] if best is not None else None

            sp_start = _best_match(pts[0], ore_piles)
            pl_end = _best_match(pts[-1], layout.plants)
            if sp_start is not None and pl_end is not None:
                sid, pid = sp_start, pl_end
            else:
                pl_start = _best_match(pts[0], layout.plants)
                sp_end = _best_match(pts[-1], ore_piles)
                if pl_start is not None and sp_end is not None:
                    sid, pid = sp_end, pl_start
                    pts = list(reversed(pts))
                else:
                    return {
                        "ok": False,
                        "message": (
                            f"Conveyor endpoints must start/end within {max_dist:g} m of an Ore Stockpile "
                            "and a Processing Plant."
                        ),
                    }
        else:
            sid = min(ore_piles) if stockpile_id is None else int(stockpile_id)
            pid = min(layout.plants) if plant_id is None else int(plant_id)
            if sid not in ore_piles:
                return {"ok": False, "message": f"Unknown Ore Stockpile id {sid}."}
            if pid not in layout.plants:
                return {"ok": False, "message": f"Unknown Processing Plant id {pid}."}
            sp_rect = ore_piles[sid].rect
            pl_rect = layout.plants[pid].rect
            p_start = _nearest_edge_point(sp_rect, _rect_center(pl_rect))
            p_end = _nearest_edge_point(pl_rect, _rect_center(sp_rect))
            pts = [p_start, p_end]

        total_len = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
        if total_len <= EPS:
            return {"ok": False, "message": "Conveyor must have positive length."}
        capex = estimate_conveyor_capex_usd(world.cfg, total_len)
        proposal = {
            "type": "conveyor",
            "stockpile_id": sid,
            "plant_id": pid,
            "points": pts,
            "length_m": round(total_len, 2),
            "capex_usd": round(capex, 2),
        }
        world.pending = proposal

    return {
        "ok": True,
        "message": (
            f"Proposed Ore Conveyor from Ore Stockpile {sid} to Plant {pid} "
            f"({total_len:.0f} m, CAPEX ${capex:,.0f}). Confirm to build or cancel."
        ),
        "proposal": proposal,
    }


def propose_pipeline(
    world: World,
    points: Sequence[Sequence[float]] | None = None,
    plant_id: int | None = None,
    tsf_id: int | None = None,
) -> dict:
    """Propose a twin HDPE Tailings Slurry & Reclaim Water Pipeline from a Plant to a TSF."""
    with world.lock:
        layout = world.layout
        if not layout.plants:
            return {"ok": False, "message": "Build a Processing Plant before building a Slurry Pipeline."}
        if not layout.tsfs:
            return {"ok": False, "message": "Build a Tailings Storage Facility (TSF) before building a Slurry Pipeline."}

        max_dist = max(_access_m(world), 25.0)
        map_w, map_l = _map_bounds(world)

        if points is not None:
            if not isinstance(points, Sequence) or isinstance(points, (str, bytes)) or len(points) < 2:
                return {"ok": False, "message": "Slurry pipeline needs at least 2 [x, y] waypoints."}
            pts: list[list[float]] = []
            for idx, p in enumerate(points):
                if not isinstance(p, Sequence) or isinstance(p, (str, bytes)) or len(p) != 2:
                    return {"ok": False, "message": f"Pipeline point {idx + 1} must be an [x, y] pair."}
                try:
                    px, py = _to_float(p[0], f"points[{idx}][0]"), _to_float(p[1], f"points[{idx}][1]")
                except ValueError as e:
                    return {"ok": False, "message": str(e)}
                if not (-EPS <= px <= map_w + EPS and -EPS <= py <= map_l + EPS):
                    return {"ok": False, "message": f"Pipeline point ({px:g}, {py:g}) is outside the map."}
                pts.append([round(px, 2), round(py, 2)])

            def _best_match(pt, items):
                best = None
                for iid, obj in items.items():
                    d = _point_to_rect_distance(pt[0], pt[1], obj.rect)
                    if d <= max_dist + EPS and (best is None or d < best[0]):
                        best = (d, iid)
                return best[1] if best is not None else None

            pl_start = _best_match(pts[0], layout.plants)
            tsf_end = _best_match(pts[-1], layout.tsfs)
            if pl_start is not None and tsf_end is not None:
                pid, tid = pl_start, tsf_end
            else:
                tsf_start = _best_match(pts[0], layout.tsfs)
                pl_end = _best_match(pts[-1], layout.plants)
                if tsf_start is not None and pl_end is not None:
                    pid, tid = pl_end, tsf_start
                    pts = list(reversed(pts))
                else:
                    return {
                        "ok": False,
                        "message": (
                            f"Slurry pipeline endpoints must start/end within {max_dist:g} m of a "
                            "Processing Plant and a TSF."
                        ),
                    }
        else:
            pid = min(layout.plants) if plant_id is None else int(plant_id)
            tid = min(layout.tsfs) if tsf_id is None else int(tsf_id)
            if pid not in layout.plants:
                return {"ok": False, "message": f"Unknown Processing Plant id {pid}."}
            if tid not in layout.tsfs:
                return {"ok": False, "message": f"Unknown TSF id {tid}."}
            pl_rect = layout.plants[pid].rect
            tsf_rect = layout.tsfs[tid].rect
            p_start = _nearest_edge_point(pl_rect, _rect_center(tsf_rect))
            p_end = _nearest_edge_point(tsf_rect, _rect_center(pl_rect))
            pts = [p_start, p_end]

        total_len = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
        if total_len <= EPS:
            return {"ok": False, "message": "Slurry pipeline must have positive length."}
        capex = estimate_pipeline_capex_usd(world.cfg, total_len)
        proposal = {
            "type": "pipeline",
            "plant_id": pid,
            "tsf_id": tid,
            "points": pts,
            "length_m": round(total_len, 2),
            "capex_usd": round(capex, 2),
        }
        world.pending = proposal

    return {
        "ok": True,
        "message": (
            f"Proposed Slurry & Reclaim Pipeline from Plant {pid} to TSF {tid} "
            f"({total_len:.0f} m, CAPEX ${capex:,.0f}). Confirm to build or cancel."
        ),
        "proposal": proposal,
    }


def _match_water_node(layout, pt: Sequence[float], max_dist: float, include_pads: bool = False) -> str | None:
    """Match a map [x, y] point to the nearest water-relevant facility within ``max_dist``."""
    px, py = float(pt[0]), float(pt[1])
    best: tuple[float, str] | None = None
    candidates: list[tuple[str, tuple[float, float, float, float]]] = []
    for pid, p in layout.water_ponds.items():
        candidates.append((f"pond:{pid}", p.rect))
    for tid, t in layout.tsfs.items():
        candidates.append((f"tsf:{tid}", t.rect))
    for pit_id, pit in layout.pits.items():
        candidates.append((f"pit:{pit_id}", pit.rect))
    if include_pads:
        for did, d in layout.dumps.items():
            candidates.append((f"dump:{did}", d.rect))
        for plid, pl in layout.plants.items():
            candidates.append((f"plant:{plid}", pl.rect))
    for key, rect in candidates:
        d = _point_to_rect_distance(px, py, rect)
        if d <= max_dist + EPS and (best is None or d < best[0]):
            best = (d, key)
    return best[1] if best is not None else None


def _pt_to_polyline_dist(px: float, py: float, pts: Sequence[Sequence[float]]) -> float:
    best = math.inf
    for a, b in zip(pts, pts[1:]):
        ax, ay = float(a[0]), float(a[1])
        bx, by = float(b[0]), float(b[1])
        vx, vy = bx - ax, by - ay
        l2 = vx * vx + vy * vy
        t = 0.0 if l2 <= EPS else max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / l2))
        d = math.hypot(px - (ax + t * vx), py - (ay + t * vy))
        if d < best:
            best = d
    return best


def propose_water_pond(
    world: World,
    width: float,
    length: float,
    kind: str = "contact_pond",
    depth_m: float | None = None,
    x: float | None = None,
    y: float | None = None,
    cx: float | None = None,
    cy: float | None = None,
) -> dict:
    """Propose an HDPE-lined Water Management Pond (Contact Water, Sediment, or Evaporation Pond)."""
    k = str(kind or "contact_pond").strip().lower()
    if k not in WATER_POND_KINDS:
        return {"ok": False, "message": f"Unknown pond kind {kind!r}. Choose: {', '.join(WATER_POND_KINDS)}."}
    spec = WATER_POND_KINDS[k]
    try:
        w = _to_float(width, "width")
        l = _to_float(length, "length")
        x0, y0, w, l = _resolve_rect(x, y, cx, cy, w, l)
        dep = float(spec["default_depth_m"]) if depth_m is None else _to_float(depth_m, "depth_m")
    except ValueError as e:
        return {"ok": False, "message": str(e)}
    if not (MIN_SIDE_M <= w <= MAX_SIDE_M and MIN_SIDE_M <= l <= MAX_SIDE_M):
        return {"ok": False, "message": f"Pond width and length must be between {MIN_SIDE_M:g} and {MAX_SIDE_M:g} m."}
    if not (1.5 <= dep <= 25.0):
        return {"ok": False, "message": "Pond depth must be between 1.5 and 25 m."}

    min_fb = min(float(spec["min_freeboard_m"]), dep * 0.3)
    rect = (x0, y0, w, l)
    with world.lock:
        err = _check_footprint_free(world, rect, spec["label"])
        if err:
            return {"ok": False, "message": err}
        cap_m3 = max(0.0, dep - min_fb) * w * l
        capex = estimate_water_pond_capex_usd(world.cfg, w, l)
        proposal = {
            "type": "water_pond",
            "kind": k,
            "label": spec["label"],
            "rect": [x0, y0, w, l],
            "depth_m": dep,
            "min_freeboard_m": round(min_fb, 2),
            "capacity_m3": round(cap_m3, 1),
            "capex_usd": round(capex, 2),
        }
        world.pending = proposal

    return {
        "ok": True,
        "message": (
            f"Proposed {spec['label']} {w:g} x {l:g} m, {dep:g} m deep ({cap_m3:,.0f} m3 usable storage, "
            f"evap {spec['evap_factor']:.2f}x, CAPEX ${capex:,.0f}). Confirm to build or cancel."
        ),
        "proposal": proposal,
    }


def propose_channel(
    world: World,
    points: Sequence[Sequence[float]],
    kind: str = "drainage",
    capacity_m3_day: float | None = None,
) -> dict:
    """Propose an open-channel water conveyance ('diversion' interceptor ditch or 'drainage' contact channel)."""
    k = str(kind or "drainage").strip().lower()
    if k not in ("diversion", "drainage"):
        return {"ok": False, "message": "Channel kind must be 'diversion' or 'drainage'."}
    if not isinstance(points, Sequence) or isinstance(points, (str, bytes)) or len(points) < 2:
        return {"ok": False, "message": "Channel needs at least 2 [x, y] waypoints."}
    pts: list[list[float]] = []
    for idx, p in enumerate(points):
        if not isinstance(p, Sequence) or isinstance(p, (str, bytes)) or len(p) != 2:
            return {"ok": False, "message": f"Channel point {idx + 1} must be an [x, y] pair."}
        try:
            px, py = _to_float(p[0], f"points[{idx}][0]"), _to_float(p[1], f"points[{idx}][1]")
        except ValueError as e:
            return {"ok": False, "message": str(e)}
        pts.append([round(px, 2), round(py, 2)])
    total_len = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
    if total_len <= EPS:
        return {"ok": False, "message": "Channel must have positive length."}

    with world.lock:
        map_w, map_l = _map_bounds(world)
        for px, py in pts:
            if not (-EPS <= px <= map_w + EPS and -EPS <= py <= map_l + EPS):
                return {"ok": False, "message": f"Channel point ({px:g}, {py:g}) is outside the map."}
        cap = (
            float(world.cfg.get("water", {}).get("default_channel_m3_day", 15000.0))
            if capacity_m3_day is None
            else float(capacity_m3_day)
        )
        max_dist = max(_access_m(world), 25.0)
        src = _match_water_node(world.layout, pts[0], max_dist, include_pads=True) if k == "drainage" else None
        dst = _match_water_node(world.layout, pts[-1], max_dist, include_pads=False) if k == "drainage" else None
        capex = estimate_channel_capex_usd(world.cfg, total_len)
        label = "Diversion Channel" if k == "diversion" else "Drainage Channel"
        proposal = {
            "type": "channel",
            "kind": k,
            "label": label,
            "source": src,
            "dest": dst,
            "points": pts,
            "length_m": round(total_len, 2),
            "capacity_m3_day": round(cap, 1),
            "capex_usd": round(capex, 2),
        }
        world.pending = proposal

    link_note = f" ({src or 'site'} -> {dst or 'catchment'})" if k == "drainage" else " (clean upgradient runoff diversion)"
    return {
        "ok": True,
        "message": f"Proposed {label}{link_note}, {total_len:.0f} m (CAPEX ${capex:,.0f}). Confirm to build or cancel.",
        "proposal": proposal,
    }


def propose_water_pipe(
    world: World,
    points: Sequence[Sequence[float]],
    capacity_m3_day: float | None = None,
) -> dict:
    """Propose a pressurized HDPE Water Transfer Pipeline between pits, water ponds, and TSF."""
    if not isinstance(points, Sequence) or isinstance(points, (str, bytes)) or len(points) < 2:
        return {"ok": False, "message": "Water pipe needs at least 2 [x, y] waypoints."}
    pts: list[list[float]] = []
    for idx, p in enumerate(points):
        if not isinstance(p, Sequence) or isinstance(p, (str, bytes)) or len(p) != 2:
            return {"ok": False, "message": f"Water pipe point {idx + 1} must be an [x, y] pair."}
        try:
            px, py = _to_float(p[0], f"points[{idx}][0]"), _to_float(p[1], f"points[{idx}][1]")
        except ValueError as e:
            return {"ok": False, "message": str(e)}
        pts.append([round(px, 2), round(py, 2)])
    total_len = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
    if total_len <= EPS:
        return {"ok": False, "message": "Water pipe must have positive length."}

    with world.lock:
        map_w, map_l = _map_bounds(world)
        for px, py in pts:
            if not (-EPS <= px <= map_w + EPS and -EPS <= py <= map_l + EPS):
                return {"ok": False, "message": f"Water pipe point ({px:g}, {py:g}) is outside the map."}
        max_dist = max(_access_m(world), 25.0)
        src = _match_water_node(world.layout, pts[0], max_dist, include_pads=False)
        dst = _match_water_node(world.layout, pts[-1], max_dist, include_pads=False)
        if src is None or dst is None or src == dst:
            return {
                "ok": False,
                "message": (
                    f"Water pipe endpoints must connect two different water nodes "
                    f"(Pit, Water Pond, or TSF) within {max_dist:g} m."
                ),
            }
        cap = (
            float(world.cfg.get("water", {}).get("default_pump_m3_day", 3000.0))
            if capacity_m3_day is None
            else float(capacity_m3_day)
        )
        capex = estimate_water_pipe_capex_usd(world.cfg, total_len)
        proposal = {
            "type": "water_pipe",
            "source": src,
            "dest": dst,
            "points": pts,
            "length_m": round(total_len, 2),
            "capacity_m3_day": round(cap, 1),
            "capex_usd": round(capex, 2),
        }
        world.pending = proposal

    return {
        "ok": True,
        "message": (
            f"Proposed Water Pipe ({src} -> {dst}, {total_len:.0f} m, {cap:,.0f} m3/day, "
            f"CAPEX ${capex:,.0f}). Confirm to build or cancel."
        ),
        "proposal": proposal,
    }


def propose_pump(
    world: World,
    x: float,
    y: float,
    capacity_m3_day: float | None = None,
) -> dict:
    """Propose a centrifugal Pump Station at (x, y) on a Pit, Water Pond, TSF, or Water Pipe."""
    try:
        px = _to_float(x, "x")
        py = _to_float(y, "y")
    except ValueError as e:
        return {"ok": False, "message": str(e)}
    with world.lock:
        map_w, map_l = _map_bounds(world)
        if not (-EPS <= px <= map_w + EPS and -EPS <= py <= map_l + EPS):
            return {"ok": False, "message": f"Pump location ({px:g}, {py:g}) is outside the map."}
        max_dist = max(_access_m(world), 25.0)
        node = _match_water_node(world.layout, (px, py), max_dist, include_pads=False)
        pipe_id = None
        best_pd = max_dist + EPS
        for pid_w, wp in world.layout.water_pipes.items():
            d = _pt_to_polyline_dist(px, py, wp["points"])
            if d <= best_pd:
                best_pd = d
                pipe_id = pid_w
        if node is None and pipe_id is None:
            return {
                "ok": False,
                "message": (
                    f"Place Pump Station within {max_dist:g} m of a Pit, Water Pond, TSF, or Water Pipe."
                ),
            }
        cap = (
            float(world.cfg.get("water", {}).get("default_pump_m3_day", 3000.0))
            if capacity_m3_day is None
            else float(capacity_m3_day)
        )
        capex = estimate_pump_capex_usd(world.cfg, 1)
        pz = world.sim.terrain.height_at(px, py)
        proposal = {
            "type": "pump",
            "x": round(px, 2),
            "y": round(py, 2),
            "z": round(pz, 2),
            "node": node,
            "pipe_id": pipe_id,
            "capacity_m3_day": round(cap, 1),
            "capex_usd": round(capex, 2),
        }
        world.pending = proposal

    attach = f"on {node}" if node else f"on water pipe {pipe_id}"
    return {
        "ok": True,
        "message": (
            f"Proposed Pump Station {attach} at ({px:g}, {py:g}) "
            f"({cap:,.0f} m3/day, CAPEX ${capex:,.0f}). Confirm to build or cancel."
        ),
        "proposal": proposal,
    }


def set_climate(
    world: World,
    rainfall_mm_day: float | None = None,
    evaporation_mm_day: float | None = None,
    zero_discharge: bool | None = None,
) -> dict:
    """Update live rainfall, evaporation, or zero-discharge environmental policy."""
    with world.lock:
        try:
            res = world.sim.set_climate(
                rainfall_mm_day=None if rainfall_mm_day is None else _to_float(rainfall_mm_day, "rainfall_mm_day"),
                evaporation_mm_day=None if evaporation_mm_day is None else _to_float(evaporation_mm_day, "evaporation_mm_day"),
                zero_discharge=None if zero_discharge is None else bool(zero_discharge),
            )
        except ValueError as e:
            return {"ok": False, "message": str(e)}
    zd_txt = "Zero-Discharge ON" if res["zero_discharge"] else "Controlled Discharge ON"
    return {
        "ok": True,
        "message": (
            f"Climate set: rainfall {res['rainfall_mm_day']:g} mm/day, "
            f"evaporation {res['evaporation_mm_day']:g} mm/day ({zd_txt})."
        ),
        **res,
    }


def _existing_facility_rects(world: World) -> list[tuple[float, float, float, float]]:
    layout = world.layout
    rects: list[tuple[float, float, float, float]] = []
    for p in layout.pits.values():
        rects.append(p.rect)
    for d in layout.dumps.values():
        rects.append(d.rect)
    for pl in layout.plants.values():
        rects.append(pl.rect)
    for tsf in layout.tsfs.values():
        rects.append(tsf.rect)
    for wp in layout.water_ponds.values():
        rects.append(wp.rect)
    return rects


def _apply_pad_grading(world: World, rect: tuple[float, float, float, float]) -> tuple[dict, str]:
    if world.sim.blueprint.mode:
        return {"graded": False, "deferred_to_blueprint": True}, ""
    skirt_m = float(world.cfg.get("roads", {}).get("pad_skirt_m", 6.0))
    excl = _existing_facility_rects(world)
    g = world.sim.terrain.grade_pad(rect[0], rect[1], rect[2], rect[3], skirt_m=skirt_m, exclude_rects=excl)
    if not g.get("graded"):
        return g, ""
    rate = float(world.cfg.get("economics", {}).get("earthworks_capex_usd_m3", 4.50))
    ew_m3 = float(g.get("earthworks_m3", 0.0))
    ew_capex = ew_m3 * rate
    world.sim.earthworks_cut_m3 += float(g.get("cut_m3", 0.0))
    world.sim.earthworks_fill_m3 += float(g.get("fill_m3", 0.0))
    world.sim.earthworks_capex_usd += ew_capex
    g["earthworks_capex_usd"] = round(ew_capex, 2)
    note = f", graded level pad @ {g['pad_z']:.1f} m ({ew_m3:,.0f} m3 cut/fill, +${ew_capex:,.0f})"
    return g, note


def _apply_road_grading(world: World, points: list[list[float]]) -> tuple[dict, str]:
    if world.sim.blueprint.mode:
        return {"graded": False, "deferred_to_blueprint": True}, ""
    roads_cfg = world.cfg.get("roads", {})
    corridor_w = float(roads_cfg.get("corridor_width_m", 12.0))
    max_g = float(roads_cfg.get("max_grade", 0.10))
    excl = _existing_facility_rects(world)
    # Protect already-graded parent roads (excluding the just-added polyline itself)
    excl_segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    new_segs: set[tuple[tuple[float, float], tuple[float, float]]] = set()
    for a, b in zip(points[:-1], points[1:]):
        pa = (round(float(a[0]), 1), round(float(a[1]), 1))
        pb = (round(float(b[0]), 1), round(float(b[1]), 1))
        new_segs.add((pa, pb))
        new_segs.add((pb, pa))
    rn = world.layout.roads
    for nids in rn.roads.values():
        for u, v in zip(nids[:-1], nids[1:]):
            if u in rn.nodes and v in rn.nodes:
                pa, pb = rn.nodes[u], rn.nodes[v]
                key = ((round(pa[0], 1), round(pa[1], 1)), (round(pb[0], 1), round(pb[1], 1)))
                if key not in new_segs:
                    excl_segs.append((pa, pb))
    g = world.sim.terrain.grade_road_corridor(
        points,
        width_m=corridor_w,
        skirt_m=4.0,
        exclude_rects=excl,
        max_grade=max_g,
        exclude_segments=excl_segs,
    )
    if not g.get("graded"):
        return g, ""
    rate = float(world.cfg.get("economics", {}).get("earthworks_capex_usd_m3", 4.50))
    ew_m3 = float(g.get("earthworks_m3", 0.0))
    ew_capex = ew_m3 * rate
    world.sim.earthworks_cut_m3 += float(g.get("cut_m3", 0.0))
    world.sim.earthworks_fill_m3 += float(g.get("fill_m3", 0.0))
    world.sim.earthworks_capex_usd += ew_capex
    g["earthworks_capex_usd"] = round(ew_capex, 2)
    note = f", graded road bench ({ew_m3:,.0f} m3 cut/fill, +${ew_capex:,.0f})"
    return g, note


def _unconnected_haul_pairs(world: World) -> int:
    layout = world.layout
    if not layout.pits or not layout.dumps:
        return 0
    return sum(
        1
        for pid in layout.pits
        for did in layout.dumps
        if layout.route_between(pid, did) is None
    )


def propose_auto_roads(
    world: World,
    pit_id: int | None = None,
    dump_ids: list[int] | None = None,
) -> dict:
    """Automatically design a terrain-aware, grade-limited (<=10%), obstacle-avoiding haul road
    network connecting all unconnected Pit <-> Dump / Stockpile / Topsoil Pile pairs."""
    with world.lock:
        if not world.layout.pits:
            return {"ok": False, "message": "Build a pit first before auto-routing haul roads."}
        if not world.layout.dumps:
            return {"ok": False, "message": "Build at least one Topsoil Pile, Waste Dump, or Ore Stockpile first."}
        pid = None if pit_id is None else _to_int(pit_id, "pit_id")
        dids = None if dump_ids is None else [_to_int(d, "dump_id") for d in dump_ids]
        planned = plan_auto_haul_roads(world.sim.terrain, world.layout, world.cfg, pit_id=pid, dump_ids=dids)
        if not planned:
            return {
                "ok": False,
                "message": "All pits and dumps/stockpiles are already connected by haul roads (or no unobstructed path found).",
            }
        total_len = round(sum(float(r["length_m"]) for r in planned), 1)
        max_grade = round(max(float(r["max_grade_pct"]) for r in planned), 1)
        capex = round(estimate_road_capex_usd(world.cfg, total_len), 2)
        proposal = {
            "type": "auto_roads",
            "roads": planned,
            "count": len(planned),
            "total_length_m": total_len,
            "max_grade_pct": max_grade,
            "capex_usd": capex,
        }
        world.pending = proposal

    labels = ", ".join(r["label"] for r in planned)
    return {
        "ok": True,
        "message": (
            f"Proposed {len(planned)} terrain-aware haul road(s) ({total_len:,.0f} m total, "
            f"max grade {max_grade:.1f}%, CAPEX ${capex:,.0f}): {labels}. Confirm to build or cancel."
        ),
        "proposal": proposal,
    }


def _register_confirmed_in_blueprint(world: World, prop: dict, res: dict) -> dict:
    """Register a facility confirmed during 2D Blueprint Mode as 'planned' (zero upfront CAPEX)."""
    bp = world.sim.blueprint
    kind = str(prop.get("type", res.get("type", ""))).lower()
    capex = float(res.get("capex_usd", 0.0) or 0.0)
    layout = world.layout

    if kind == "auto_roads":
        ids = res.get("ids") or []
        roads_spec = prop.get("roads") or []
        tot_len = max(1.0, float(res.get("total_length_m", 1.0)))
        tids = []
        for idx, rid in enumerate(ids):
            pts = roads_spec[idx]["points"] if idx < len(roads_spec) else []
            rlen = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
            rcap = capex * (rlen / tot_len) if rlen > 0 else capex / max(1, len(ids))
            t = bp.add_task(
                "road",
                f"Haul Road {rid} ({rlen:.0f} m)",
                target_id=int(rid),
                geometry={"points": pts},
                capex_usd=rcap,
                length_m=rlen,
                payload={"defer_grading": True},
            )
            tids.append(t.id)
        world.sim.record_cashflow_point(force=True)
        res["planned"] = True
        res["blueprint_task_ids"] = tids
        res["message"] = f"Planned in 2D Blueprint: {len(ids)} haul road(s) (est. CAPEX ${capex:,.0f}; $0 spent until approved)."
        return res

    tid_val = res.get("id")
    obj_id = int(tid_val) if tid_val is not None else None
    geom: dict = {}
    length_m = float(res.get("length_m", 0.0) or 0.0)
    area_m2 = 0.0
    if "rect" in prop:
        rect = list(prop["rect"])
        geom["rect"] = rect
        area_m2 = float(rect[2] * rect[3])
    elif "points" in prop:
        pts = prop["points"]
        geom["points"] = pts
        if length_m <= 0.0:
            length_m = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
    elif "x" in prop and "y" in prop:
        geom["point"] = [float(prop["x"]), float(prop["y"])]

    lbl_map = {
        "pit": f"Pit {obj_id} Pioneer Prep",
        "topsoil": f"Topsoil Pile {obj_id} Pad",
        "dump": f"Waste Dump {obj_id} Pad",
        "stockpile": f"Ore Stockpile {obj_id} Pad",
        "paf_dump": f"PAF Dump {obj_id} Lined Pad",
        "plant": f"Processing Plant {obj_id}",
        "tsf": f"TSF {obj_id} Starter Dam",
        "road": f"Haul Road {obj_id} ({length_m:.0f} m)",
        "conveyor": f"Ore Conveyor {obj_id} ({length_m:.0f} m)",
        "pipeline": f"Slurry Pipeline {obj_id} ({length_m:.0f} m)",
        "water_pond": f"Water Pond {obj_id}",
        "channel": f"Channel {obj_id} ({length_m:.0f} m)",
        "water_pipe": f"Water Pipe {obj_id} ({length_m:.0f} m)",
        "pump": f"Pump Station {obj_id}",
    }
    label = lbl_map.get(kind, f"{kind.replace('_', ' ').title()} {obj_id}")
    defer_grade = kind in ("road", "dump", "stockpile", "paf_dump", "topsoil", "water_pond", "plant", "tsf")
    task = bp.add_task(
        kind,
        label,
        target_id=obj_id,
        geometry=geom,
        capex_usd=capex,
        length_m=length_m,
        area_m2=area_m2,
        payload={"defer_grading": True} if defer_grade else None,
    )
    if kind == "plant" and obj_id is not None and obj_id in layout.plants:
        layout.plants[obj_id].state = "planned"
    world.sim.record_cashflow_point(force=True)
    res["planned"] = True
    res["blueprint_task_id"] = task.id
    res["message"] = (
        f"Planned in 2D Blueprint: {label} (est. {task.duration_s / 3600.0:.0f} h, "
        f"CAPEX ${capex:,.0f} deferred until staged construction)."
    )
    return res


def confirm_build(world: World) -> dict:
    """Build the currently pending proposal (or stage it as planned in Blueprint Mode)."""
    with world.lock:
        prop_snap = dict(world.pending) if isinstance(world.pending, dict) else None
    res = _confirm_build_inner(world)
    if res.get("ok") and prop_snap is not None:
        with world.lock:
            if world.sim.blueprint.mode:
                res = _register_confirmed_in_blueprint(world, prop_snap, res)
    return res


def _confirm_build_inner(world: World) -> dict:
    """Build the currently pending proposal and clear world.pending."""
    with world.lock:
        proposal = world.pending
        if proposal is None:
            return {"ok": False, "message": "Nothing pending to confirm."}

        kind = proposal["type"]
        layout = world.layout
        bounds = _map_bounds(world)
        max_dist = _access_m(world)
        offset = _loading_offset_m(world)

        if kind == "pit":
            rect = tuple(proposal["rect"])
            err = _check_footprint_free(world, rect, "pit")
            if err:
                world.pending = None
                return {"ok": False, "message": err}
            x0, y0, w, l = rect
            lp = _access_point_for_rect(layout.roads, rect, max_dist, offset, bounds)
            start_xy = lp if lp is not None else (x0 + w / 2.0, y0 + l / 2.0)
            pd = world.cfg.get("pit_design", {})
            pit = Pit(
                world.sim.terrain,
                x0, y0, w, l,
                proposal["depth"],
                proposal["bench_height"],
                start_xy=start_xy,
                batter_angle_deg=proposal.get("batter_angle_deg", float(pd.get("batter_angle_deg", 70.0))),
                berm_width_m=proposal.get("berm_width_m", float(pd.get("berm_width_m", 4.0))),
                ramp=proposal.get("ramp", bool(pd.get("ramp", True))),
            )
            pit_id = layout.add_pit(pit, loading_point=lp)
            world.pending = None
            unconn = _unconnected_haul_pairs(world)
            return {
                "ok": True,
                "message": f"Built pit {pit_id} ({w:g} x {l:g} m, {proposal['depth']:g} m deep).",
                "id": pit_id,
                "type": "pit",
                "unconnected_haul_pairs": unconn,
            }

        if kind in ("dump", "stockpile", "paf_dump", "topsoil"):
            pad_kind = (
                "topsoil" if kind == "topsoil"
                else ("ore" if kind == "stockpile" else proposal.get("kind", "waste"))
            )
            waste_class = (
                "topsoil" if kind == "topsoil"
                else ("paf" if kind == "paf_dump" else ("ore" if pad_kind == "ore" else "naf"))
            )
            label = (
                "topsoil stockpile" if kind == "topsoil"
                else ("PAF waste dump" if kind == "paf_dump" else ("ore stockpile" if pad_kind == "ore" else "dump"))
            )
            rect = tuple(proposal["rect"])
            err = _check_footprint_free(world, rect, label)
            if err:
                world.pending = None
                return {"ok": False, "message": err}
            x0, y0, w, l = rect
            grade_info, grade_note = _apply_pad_grading(world, rect)
            tp = _access_point_for_rect(layout.roads, rect, max_dist, offset, bounds)
            tip_xy = tp if tp is not None else (x0 + w / 2.0, y0 + l / 2.0)
            repose_deg = float(world.cfg.get("dump", {}).get("repose_deg", 37.0))
            dump = Dump(
                world.sim.terrain,
                x0, y0, w, l,
                proposal["lift_height"],
                tip_xy=tip_xy,
                kind=pad_kind,
                waste_class=waste_class,
                repose_deg=repose_deg,
            )
            dump_id = layout.add_dump(dump, tip_point=tp)
            world.pending = None
            capex = estimate_paf_dump_capex_usd(world.cfg, w, l) if kind == "paf_dump" else 0.0
            if capex > 0.0 or grade_info.get("graded"):
                world.sim.record_cashflow_point(force=True)
            cap_note = f" (CAPEX ${capex:,.0f})" if capex > 0.0 else ""
            unconn = _unconnected_haul_pairs(world)
            return {
                "ok": True,
                "message": f"Built {label} {dump_id} ({w:g} x {l:g} m, {proposal['lift_height']:g} m lifts){grade_note}{cap_note}.",
                "id": dump_id,
                "type": kind,
                "kind": pad_kind,
                "waste_class": waste_class,
                "capex_usd": round(capex, 2),
                "grading": grade_info,
                "unconnected_haul_pairs": unconn,
            }

        if kind == "plant":
            rect = tuple(proposal["rect"])
            err = _check_footprint_free(world, rect, "processing plant")
            if err:
                world.pending = None
                return {"ok": False, "message": err}
            x0, y0, w, l = rect
            grade_info, grade_note = _apply_pad_grading(world, rect)
            plant = ProcessingPlant(
                rect=rect,
                throughput_tpd=proposal["throughput_tpd"],
                recovery=proposal["recovery"],
                route=proposal.get("route", "cil"),
                unit_cost_usd_t=proposal.get("unit_cost_usd_t"),
            )
            plant_id = layout.add_plant(plant)
            world.sim.ensure_plant_process()
            world.sim.record_cashflow_point(force=True)
            world.pending = None
            capex = estimate_plant_capex_usd(world.cfg, plant.route, plant.throughput_tpd)
            return {
                "ok": True,
                "message": (
                    f"Built processing plant {plant_id} ({plant.route_spec['label']}, {w:g} x {l:g} m, "
                    f"{plant.throughput_tpd:,.0f} t/day{grade_note}, CAPEX ${capex:,.0f})."
                ),
                "id": plant_id,
                "type": "plant",
                "route": plant.route,
                "capex_usd": round(capex, 2),
                "grading": grade_info,
            }

        if kind == "tsf":
            rect = tuple(proposal["rect"])
            err = _check_footprint_free(world, rect, "tailings facility")
            if err:
                world.pending = None
                return {"ok": False, "message": err}
            x0, y0, w, l = rect
            grade_info, grade_note = _apply_pad_grading(world, rect)
            tsf = TailingsFacility(
                world.sim.terrain,
                x0, y0, w, l,
                dam_height_m=proposal["dam_height_m"],
                min_freeboard_m=proposal["min_freeboard_m"],
            )
            tsf_id = layout.add_tsf(tsf)
            world.sim.ensure_water_process()
            world.sim.record_cashflow_point(force=True)
            world.pending = None
            capex = estimate_tsf_capex_usd(world.cfg, w, l)
            return {
                "ok": True,
                "message": f"Built TSF {tsf_id} ({w:g} x {l:g} m, {tsf.dam_height_m:g} m embankment{grade_note}, CAPEX ${capex:,.0f}).",
                "id": tsf_id,
                "type": "tsf",
                "capex_usd": round(capex, 2),
                "grading": grade_info,
            }

        if kind == "road":
            pts = proposal["points"]
            for pid, pit in layout.pits.items():
                for a, b in zip(pts, pts[1:]):
                    if _segment_crosses_rect((a[0], a[1]), (b[0], b[1]), pit.rect):
                        world.pending = None
                        return {
                            "ok": False,
                            "message": f"Proposed haul road crosses pit {pid} footprint.",
                        }
            grade_info, grade_note = _apply_road_grading(world, pts)
            road_len = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
            road_id = layout.add_road(pts)
            _refresh_access_points(world)
            world.sim.record_cashflow_point(force=True)
            world.pending = None
            capex = estimate_road_capex_usd(world.cfg, road_len)
            return {
                "ok": True,
                "message": f"Built haul road {road_id} ({len(pts)} points{grade_note}, CAPEX ${capex:,.0f}).",
                "id": road_id,
                "type": "road",
                "capex_usd": round(capex, 2),
                "grading": grade_info,
            }

        if kind == "auto_roads":
            roads_spec = proposal.get("roads", [])
            built_ids: list[int] = []
            total_len = 0.0
            total_ew = 0.0
            for rspec in roads_spec:
                pts = rspec["points"]
                g_info, _ = _apply_road_grading(world, pts)
                total_ew += float(g_info.get("earthworks_m3", 0.0))
                total_len += sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
                built_ids.append(layout.add_road(pts))
            _refresh_access_points(world)
            world.sim.record_cashflow_point(force=True)
            world.pending = None
            capex = estimate_road_capex_usd(world.cfg, total_len)
            ew_note = f", graded {total_ew:,.0f} m3 road benches" if total_ew > 0 else ""
            return {
                "ok": True,
                "message": (
                    f"Built {len(built_ids)} auto-routed haul road(s) ({total_len:,.0f} m total{ew_note}, "
                    f"CAPEX ${capex:,.0f})."
                ),
                "ids": built_ids,
                "type": "auto_roads",
                "total_length_m": round(total_len, 1),
                "earthworks_m3": round(total_ew, 1),
                "capex_usd": round(capex, 2),
            }

        if kind == "conveyor":
            pts = proposal["points"]
            sid = int(proposal["stockpile_id"])
            pid = int(proposal["plant_id"])
            cid = layout.add_conveyor(sid, pid, pts)
            length_m = layout.conveyors[cid]["length_m"]
            capex = estimate_conveyor_capex_usd(world.cfg, length_m)
            world.sim.record_cashflow_point(force=True)
            world.pending = None
            return {
                "ok": True,
                "message": (
                    f"Built Ore Conveyor {cid} (Ore Stockpile {sid} -> Plant {pid}, "
                    f"{length_m:.0f} m, CAPEX ${capex:,.0f})."
                ),
                "id": cid,
                "type": "conveyor",
                "length_m": length_m,
                "capex_usd": round(capex, 2),
            }

        if kind == "pipeline":
            pts = proposal["points"]
            pid = int(proposal["plant_id"])
            tid = int(proposal["tsf_id"])
            pipe_id = layout.add_pipeline(pid, tid, pts)
            length_m = layout.pipelines[pipe_id]["length_m"]
            capex = estimate_pipeline_capex_usd(world.cfg, length_m)
            world.sim.record_cashflow_point(force=True)
            world.pending = None
            return {
                "ok": True,
                "message": (
                    f"Built Slurry & Reclaim Pipeline {pipe_id} (Plant {pid} -> TSF {tid}, "
                    f"{length_m:.0f} m, CAPEX ${capex:,.0f})."
                ),
                "id": pipe_id,
                "type": "pipeline",
                "length_m": length_m,
                "capex_usd": round(capex, 2),
            }

        if kind == "water_pond":
            rect = tuple(proposal["rect"])
            err = _check_footprint_free(world, rect, proposal.get("label", "water pond"))
            if err:
                world.pending = None
                return {"ok": False, "message": err}
            x0, y0, w, l = rect
            grade_info, grade_note = _apply_pad_grading(world, rect)
            pond = WaterPond(
                world.sim.terrain,
                x0, y0, w, l,
                kind=proposal["kind"],
                depth_m=proposal["depth_m"],
                min_freeboard_m=proposal["min_freeboard_m"],
            )
            wp_id = layout.add_water_pond(pond)
            world.sim.ensure_water_process()
            world.sim.record_cashflow_point(force=True)
            world.pending = None
            capex = estimate_water_pond_capex_usd(world.cfg, w, l)
            return {
                "ok": True,
                "message": (
                    f"Built {pond.spec['label']} {wp_id} ({w:g} x {l:g} m, "
                    f"{pond.usable_capacity_m3:,.0f} m3 usable{grade_note}, CAPEX ${capex:,.0f})."
                ),
                "id": wp_id,
                "type": "water_pond",
                "kind": pond.kind,
                "capex_usd": round(capex, 2),
                "grading": grade_info,
            }

        if kind == "channel":
            ch_id = layout.add_channel(
                proposal["kind"],
                proposal["points"],
                source=proposal.get("source"),
                dest=proposal.get("dest"),
                capacity_m3_day=proposal.get("capacity_m3_day", 15000.0),
            )
            length_m = layout.channels[ch_id]["length_m"]
            capex = estimate_channel_capex_usd(world.cfg, length_m)
            world.sim.ensure_water_process()
            world.sim.record_cashflow_point(force=True)
            world.pending = None
            return {
                "ok": True,
                "message": f"Built {proposal['label']} {ch_id} ({length_m:.0f} m, CAPEX ${capex:,.0f}).",
                "id": ch_id,
                "type": "channel",
                "kind": proposal["kind"],
                "capex_usd": round(capex, 2),
            }

        if kind == "water_pipe":
            wp_id = layout.add_water_pipe(
                proposal["points"],
                source=proposal.get("source"),
                dest=proposal.get("dest"),
                capacity_m3_day=proposal.get("capacity_m3_day", 3000.0),
            )
            length_m = layout.water_pipes[wp_id]["length_m"]
            capex = estimate_water_pipe_capex_usd(world.cfg, length_m)
            world.sim.ensure_water_process()
            world.sim.record_cashflow_point(force=True)
            world.pending = None
            return {
                "ok": True,
                "message": (
                    f"Built Water Pipe {wp_id} ({proposal['source']} -> {proposal['dest']}, "
                    f"{length_m:.0f} m, CAPEX ${capex:,.0f})."
                ),
                "id": wp_id,
                "type": "water_pipe",
                "capex_usd": round(capex, 2),
            }

        if kind == "pump":
            pm_id = layout.add_pump(
                proposal["x"], proposal["y"], proposal["z"],
                node=proposal.get("node"),
                pipe_id=proposal.get("pipe_id"),
                capacity_m3_day=proposal.get("capacity_m3_day", 3000.0),
            )
            capex = estimate_pump_capex_usd(world.cfg, 1)
            world.sim.ensure_water_process()
            world.sim.record_cashflow_point(force=True)
            world.pending = None
            return {
                "ok": True,
                "message": (
                    f"Built Pump Station {pm_id} ({proposal['capacity_m3_day']:,.0f} m3/day, "
                    f"CAPEX ${capex:,.0f})."
                ),
                "id": pm_id,
                "type": "pump",
                "capex_usd": round(capex, 2),
            }

        world.pending = None
        return {"ok": False, "message": f"Unknown proposal type: {kind!r}."}


def cancel_build(world: World) -> dict:
    """Drop the currently pending proposal."""
    with world.lock:
        if world.pending is None:
            return {"ok": False, "message": "Nothing pending to cancel."}
        kind = world.pending["type"]
        world.pending = None
    return {"ok": True, "message": f"Cancelled proposed {kind}."}


# --- assignment & control tools ---------------------------------------------
def assign_excavator(
    world: World,
    pit_id: int,
    dump_id: int,
    stockpile_id: int | None = None,
    paf_dump_id: int | None = None,
) -> dict:
    """Assign the excavator to dig pit_id and haul waste to dump_id (plus optional stockpile / PAF dump)."""
    try:
        pid = _to_int(pit_id, "pit_id")
        did = _to_int(dump_id, "dump_id")
        sid = None if stockpile_id is None else _to_int(stockpile_id, "stockpile_id")
        paf_id = None if paf_dump_id is None else _to_int(paf_dump_id, "paf_dump_id")
    except ValueError as e:
        return {"ok": False, "message": str(e)}

    with world.lock:
        layout = world.layout
        if pid not in layout.pits:
            return {"ok": False, "message": f"Pit {pid} does not exist."}
        if did not in layout.dumps:
            return {"ok": False, "message": f"Dump {did} does not exist."}
        if sid is not None:
            if sid not in layout.dumps:
                return {"ok": False, "message": f"Ore stockpile {sid} does not exist."}
            if layout.dumps[sid].kind != "ore":
                return {"ok": False, "message": f"Dump {sid} is a waste dump, not an ore stockpile."}
        if paf_id is not None:
            if paf_id not in layout.dumps:
                return {"ok": False, "message": f"PAF waste dump {paf_id} does not exist."}
            if layout.dumps[paf_id].waste_class != "paf":
                return {"ok": False, "message": f"Dump {paf_id} is not an engineered PAF waste dump."}

        max_dist = _access_m(world)
        offset = _loading_offset_m(world)
        bounds = _map_bounds(world)

        lp = layout.loading_points.get(pid)
        if lp is None or layout.roads.nearest_node(lp[0], lp[1], layout.roads.snap_m) is None:
            lp = _access_point_for_rect(layout.roads, layout.pits[pid].rect, max_dist, offset, bounds)
            if lp is None:
                return {
                    "ok": False,
                    "message": (
                        f"No road within {max_dist:g} m of pit {pid}; "
                        "a haul road is needed to access the pit."
                    ),
                }
            layout.set_loading_point(pid, lp)

        tp = layout.tip_points.get(did)
        if tp is None or layout.roads.nearest_node(tp[0], tp[1], layout.roads.snap_m) is None:
            tp = _access_point_for_rect(layout.roads, layout.dumps[did].rect, max_dist, offset, bounds)
            if tp is None:
                return {
                    "ok": False,
                    "message": (
                        f"No road within {max_dist:g} m of dump {did}; "
                        "a haul road is needed to access the dump."
                    ),
                }
            layout.set_tip_point(did, tp)

        if sid is not None:
            stp = layout.tip_points.get(sid)
            if stp is None or layout.roads.nearest_node(stp[0], stp[1], layout.roads.snap_m) is None:
                stp = _access_point_for_rect(layout.roads, layout.dumps[sid].rect, max_dist, offset, bounds)
                if stp is None:
                    return {
                        "ok": False,
                        "message": (
                            f"No road within {max_dist:g} m of ore stockpile {sid}; "
                            "a haul road is needed to access the stockpile."
                        ),
                    }
                layout.set_tip_point(sid, stp)

        if paf_id is not None:
            ptp = layout.tip_points.get(paf_id)
            if ptp is None or layout.roads.nearest_node(ptp[0], ptp[1], layout.roads.snap_m) is None:
                ptp = _access_point_for_rect(layout.roads, layout.dumps[paf_id].rect, max_dist, offset, bounds)
                if ptp is None:
                    return {
                        "ok": False,
                        "message": (
                            f"No road within {max_dist:g} m of PAF waste dump {paf_id}; "
                            "a haul road is needed to access the PAF dump."
                        ),
                    }
                layout.set_tip_point(paf_id, ptp)

        try:
            route = world.sim.assign_excavator(pid, did, stockpile_id=sid, paf_dump_id=paf_id)
        except ValueError as e:
            return {"ok": False, "message": str(e)}

        trucks = world.sim.active_trucks
        ore_route = world.sim.route_ore
        paf_route = world.sim.route_paf
        cutoff = world.sim.cutoff_grade_gt
        unit = world.sim.block_model.unit

    parts = [f"Assigned excavator to pit {pid} -> dump {did} ({route.length:.0f} m waste haul)"]
    if sid is not None and ore_route is not None:
        parts.append(f"ore stockpile {sid} ({ore_route.length:.0f} m ore haul, cutoff {cutoff:g} {unit})")
    if paf_id is not None and paf_route is not None:
        parts.append(f"PAF dump {paf_id} ({paf_route.length:.0f} m PAF haul)")
    if len(parts) == 1:
        msg = f"Assigned excavator to pit {pid} -> dump {did} ({route.length:.0f} m haul, {trucks} trucks)."
    else:
        msg = parts[0] + " and " + ", ".join(parts[1:]) + f" ({trucks} trucks)."
    out = {
        "ok": True,
        "message": msg,
        "pit_id": pid,
        "dump_id": did,
        "route_length_m": round(route.length, 1),
        "trucks": trucks,
    }
    if sid is not None and ore_route is not None:
        out["stockpile_id"] = sid
        out["ore_route_length_m"] = round(ore_route.length, 1)
    if paf_id is not None and paf_route is not None:
        out["paf_dump_id"] = paf_id
        out["paf_route_length_m"] = round(paf_route.length, 1)
    return out


def set_cutoff(world: World, grade_gt: float) -> dict:
    """Set the gold cutoff grade (g/t Au) separating ore from waste."""
    try:
        g = _to_float(grade_gt, "grade_gt")
    except ValueError as e:
        return {"ok": False, "message": str(e)}
    if g < 0.0:
        return {"ok": False, "message": "Cutoff grade must be non-negative."}
    with world.lock:
        val = world.sim.set_cutoff(g)
    return {
        "ok": True,
        "message": f"Cutoff grade set to {val:g} g/t Au.",
        "cutoff_grade_gt": val,
    }


def set_plant_rate(world: World, throughput_tpd: float, plant_id: int | None = None) -> dict:
    """Set the milling throughput (tonnes/day) on a specific or all built processing plants."""
    try:
        tpd = _to_float(throughput_tpd, "throughput_tpd")
        pid = None if plant_id is None else _to_int(plant_id, "plant_id")
    except ValueError as e:
        return {"ok": False, "message": str(e)}
    if tpd <= 0.0:
        return {"ok": False, "message": "Plant throughput must be positive."}
    with world.lock:
        if not world.layout.plants:
            return {"ok": False, "message": "No processing plant built yet."}
        if pid is not None:
            if pid not in world.layout.plants:
                return {"ok": False, "message": f"Unknown plant id {pid}."}
            world.layout.plants[pid].throughput_tpd = tpd
            return {
                "ok": True,
                "message": f"Processing plant {pid} rate set to {tpd:,.0f} t/day.",
                "plant_id": pid,
                "throughput_tpd": tpd,
            }
        for plant in world.layout.plants.values():
            plant.throughput_tpd = tpd
    return {
        "ok": True,
        "message": f"Processing plant rate set to {tpd:,.0f} t/day.",
        "throughput_tpd": tpd,
    }


def set_budget(world: World, amount_usd: float, add: bool = False) -> dict:
    """Set or increase investor seed funding budget (USD)."""
    try:
        amt = _to_float(amount_usd, "amount_usd")
    except ValueError as e:
        return {"ok": False, "message": str(e)}
    with world.lock:
        try:
            if add:
                new_budget = world.sim.add_investment(amt)
            else:
                new_budget = world.sim.set_budget(amt)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
        econ = world.sim.economics()
    action = f"Raised ${amt:,.0f} from investors (total budget ${new_budget:,.0f})" if add else f"Set investor budget to ${new_budget:,.0f}"
    return {
        "ok": True,
        "message": f"{action}. Cash balance: ${econ['cash_balance_usd']:,.0f}.",
        "investor_budget_usd": econ["investor_budget_usd"],
        "cash_balance_usd": econ["cash_balance_usd"],
    }


def economics_summary(world: World) -> dict:
    """Return investor budget, cash balance, revenue, OPEX, CAPEX, and cashflow."""
    with world.lock:
        econ = world.sim.economics()
        s = world.sim.stats()
    cpo = f"${econ['cost_per_oz_usd']:,.0f}/oz" if econ["cost_per_oz_usd"] is not None else "n/a"
    msg = (
        f"Economics: budget ${econ['investor_budget_usd']:,.0f} | cash ${econ['cash_balance_usd']:,.0f} | "
        f"poured {econ['gold_recovered_oz']:,.1f} oz Au @ ${econ['gold_price_usd_oz']:,.0f}/oz = "
        f"${econ['revenue_usd']:,.0f} revenue | ${econ['total_cost_usd']:,.0f} opex "
        f"(mining ${econ['mining_cost_usd']:,.0f}, haul ${econ['haul_cost_usd']:,.0f}, "
        f"blast ${econ['blasting_cost_usd']:,.0f}, mill ${econ['processing_cost_usd']:,.0f}, "
        f"drill ${econ['drilling_cost_usd']:,.0f}, ARD ${econ['ard_treatment_cost_usd']:,.0f}, "
        f"G&A ${econ['ga_cost_usd']:,.0f}) | CAPEX ${econ['capex_usd']:,.0f} | "
        f"op cashflow ${econ['net_cashflow_usd']:,.0f} | project cashflow ${econ['project_cashflow_usd']:,.0f} | "
        f"unit cost {cpo} | milled {s['ore_processed_t']:,.0f} t."
    )
    return {"ok": True, "message": msg, "economics": econ}


def set_dewatering(world: World, on: bool) -> dict:
    """Enable or disable pit dewatering pumps."""
    if not isinstance(on, bool):
        return {"ok": False, "message": "on must be a boolean."}
    with world.lock:
        enabled = world.sim.set_dewatering(on)
    return {
        "ok": True,
        "message": f"Pit dewatering {'enabled' if enabled else 'disabled'}.",
        "dewatering_on": enabled,
    }


def set_ard_treatment(world: World, on: bool) -> dict:
    """Enable or disable hydrated-lime ARD neutralization treatment."""
    if not isinstance(on, bool):
        return {"ok": False, "message": "on must be a boolean."}
    with world.lock:
        enabled = world.sim.set_ard_treatment(on)
    return {
        "ok": True,
        "message": f"ARD lime treatment {'enabled' if enabled else 'disabled'}.",
        "ard_treatment_on": enabled,
    }


def water_balance_summary(world: World) -> dict:
    """Return site-wide water and tailings solids balance."""
    with world.lock:
        wb = world.sim.water_balance()
        tsf = world.sim._primary_tsf()
        fb_str = f"freeboard {tsf.freeboard_m:.2f} m" if tsf is not None else "no TSF"
    msg = (
        f"Water balance: inflows {wb['inflows_m3']:,.0f} m3 "
        f"(makeup {wb['makeup_m3']:,.0f}, rain {wb['rainfall_m3']:,.0f}, gw {wb['groundwater_m3']:,.0f}) | "
        f"outflows {wb['outflows_m3']:,.0f} m3 "
        f"(evap {wb['evaporation_m3']:,.0f}, seep {wb['seepage_m3']:,.0f}, "
        f"entrained {wb['entrained_m3']:,.0f}, river {wb['river_discharge_m3']:,.0f}) | "
        f"storage: TSF pond {wb['tsf_pond_m3']:,.0f} m3 ({fb_str}), pit {wb['pit_water_m3']:,.0f} m3 | "
        f"reclaim {wb['reclaim_m3']:,.0f} m3 | TSF solids {wb['tsf_solids_t']:,.0f} t | "
        f"err {wb['water_balance_error_m3']:.1e} m3."
    )
    return {"ok": True, "message": msg, "water_balance": wb}


def load_dem(world: World, path: str) -> dict:
    """Load a real DEM ('flat', 'sample', or path to .asc/.npy/.npz/.tif) and reset the scenario."""
    spec = str(path or "").strip()
    if not spec:
        return {"ok": False, "message": "Provide 'flat', 'sample', or a DEM file path (.asc, .npy, .npz, .tif)."}
    if spec.lower() == "flat":
        world.reset({"terrain": {"dem_path": ""}})
        z0 = float(world.cfg["terrain"]["ground_elevation_m"])
        return {
            "ok": True,
            "message": f"Loaded flat terrain at {z0:g} m elevation. Scenario reset.",
            "dem_path": "",
        }
    from . import dem as dem_mod

    t = world.cfg["terrain"]
    nx = int(round(t["width_m"] / t["cell_size_m"]))
    ny = int(round(t["length_m"] / t["cell_size_m"]))
    try:
        arr = dem_mod.load_dem(spec, nx, ny)
    except ValueError as e:
        return {"ok": False, "message": str(e)}
    world.reset({"terrain": {"dem_path": spec}})
    return {
        "ok": True,
        "message": (
            f"Loaded DEM '{spec}' ({nx} x {ny} grid, elevation {arr.min():.1f}–{arr.max():.1f} m). "
            "Scenario reset."
        ),
        "dem_path": spec,
        "min_z": round(float(arr.min()), 2),
        "max_z": round(float(arr.max()), 2),
    }


def set_deposit(world: World, preset: str) -> dict:
    """Switch the hidden mineral deposit preset ('gold', 'gold_copper', 'copper', 'iron') and reset."""
    from .geology import DEPOSIT_PRESETS

    key = str(preset or "").strip().lower().replace("-", "_")
    if key not in DEPOSIT_PRESETS:
        return {
            "ok": False,
            "message": f"Unknown deposit preset {preset!r}. Choose from: {', '.join(DEPOSIT_PRESETS)}.",
        }
    info = DEPOSIT_PRESETS[key]
    world.reset(
        {
            "geology": {
                "deposit": key,
                "cutoff_grade_gt": float(info["default_cutoff"]),
            }
        }
    )
    return {
        "ok": True,
        "message": (
            f"Switched deposit to {info['label']} (default cutoff {info['default_cutoff']:g} {info['unit']}, "
            f"typical route: {info['default_route']}). Scenario reset."
        ),
        "deposit": key,
        "cutoff_grade_gt": float(info["default_cutoff"]),
    }


def set_fleet(world: World, count: int) -> dict:
    """Set the truck fleet size (0-50), reusing commands.set_fleet."""
    try:
        n = _to_int(count, "count")
    except ValueError as e:
        return {"ok": False, "message": str(e)}
    msg = commands.set_fleet(world, n)
    ok = 0 <= n <= 50 and (n == 0 or world.sim.ready)
    return {"ok": ok, "message": msg, "trucks": world.sim.active_trucks}


def buy_equipment(world: World, kind: str, count: int = 1) -> dict:
    """Purchase additional capital equipment ('excavator' or 'truck') from cash balance."""
    k = str(kind or "").strip().lower()
    try:
        n = _to_int(count, "count")
    except ValueError as e:
        return {"ok": False, "message": str(e)}
    with world.lock:
        try:
            if k in ("excavator", "excavators", "shovel"):
                res = world.sim.buy_excavator(n)
                return {
                    "ok": True,
                    "message": (
                        f"Purchased {n} hydraulic excavator(s) for ${res['capex_usd']:,.0f} CAPEX "
                        f"(now {res['excavators']} excavators loading in parallel; cash ${res['cash_balance_usd']:,.0f})."
                    ),
                    **res,
                }
            if k in ("truck", "trucks", "haul_truck"):
                res = world.sim.buy_truck(n)
                return {
                    "ok": True,
                    "message": (
                        f"Purchased {n} haul truck(s) for ${res['capex_usd']:,.0f} CAPEX "
                        f"(now {res['trucks']} trucks; cash ${res['cash_balance_usd']:,.0f})."
                    ),
                    **res,
                }
            return {"ok": False, "message": f"Unknown equipment kind {kind!r}. Choose 'excavator' or 'truck'."}
        except ValueError as e:
            return {"ok": False, "message": str(e)}


def buy_upgrade(world: World, kind: str, add_tpd: float = 2000.0, plant_id: int | None = None) -> dict:
    """Invest in a capital improvement ('bucket' hydraulics upgrade or 'plant_expansion')."""
    k = str(kind or "").strip().lower()
    with world.lock:
        try:
            if k in ("bucket", "hydraulics", "excavator_upgrade"):
                res = world.sim.buy_bucket_upgrade()
                return {
                    "ok": True,
                    "message": (
                        f"Upgraded excavator bucket & hydraulics to Tier {res['level']} for ${res['capex_usd']:,.0f} CAPEX "
                        f"(bucket {res['bucket_t']:.1f} t, pass {res['pass_time_s']:.1f} s; cash ${res['cash_balance_usd']:,.0f})."
                    ),
                    **res,
                }
            if k in ("plant", "plant_expansion", "mill"):
                delta = _to_float(add_tpd, "add_tpd")
                pid = None if plant_id is None else _to_int(plant_id, "plant_id")
                res = world.sim.expand_plant_capacity(delta, plant_id=pid)
                return {
                    "ok": True,
                    "message": (
                        f"Expanded Plant {res['plant_id']} by +{res['add_tpd']:,.0f} t/day to {res['throughput_tpd']:,.0f} t/day "
                        f"for ${res['capex_usd']:,.0f} CAPEX (cash ${res['cash_balance_usd']:,.0f})."
                    ),
                    **res,
                }
            return {"ok": False, "message": f"Unknown upgrade kind {kind!r}. Choose 'bucket' or 'plant_expansion'."}
        except ValueError as e:
            return {"ok": False, "message": str(e)}


def start(world: World) -> dict:
    """Start (resume) the simulation."""
    return {"ok": True, "message": commands.start(world)}


def pause(world: World) -> dict:
    """Pause the simulation."""
    return {"ok": True, "message": commands.pause(world)}


def set_speed(world: World, speed: float) -> dict:
    """Set simulation speed (simulated seconds per real second)."""
    try:
        s = _to_float(speed, "speed")
    except ValueError as e:
        return {"ok": False, "message": str(e)}
    msg = commands.set_speed(world, s)
    return {"ok": True, "message": msg, "speed": world.speed}


def status(world: World) -> dict:
    """Return current simulation statistics."""
    return {"ok": True, "message": commands.status(world), "stats": world.sim.stats()}


# --- blasting & pre-strip tools (immediate, no proposal step) ---------------
def _resolve_pit_id(world: World, pit_id: int | None) -> int:
    if pit_id is not None:
        return _to_int(pit_id, "pit_id")
    if world.sim.active_pit_id is not None:
        return int(world.sim.active_pit_id)
    if len(world.layout.pits) == 1:
        return next(iter(world.layout.pits))
    if not world.layout.pits:
        raise ValueError("No pit exists yet. Build a pit first.")
    raise ValueError("Multiple pits exist; specify pit_id.")


def strip_topsoil(
    world: World,
    pit_id: int | None = None,
    topsoil_id: int | None = None,
    simulated: bool = False,
) -> dict:
    """Strip organic topsoil from a pit (free-dig, $0 explosives) to a road-connected Topsoil Stockpile.

    When ``simulated=True``, dispatches a live SimPy topsoil crew (bulldozers, wheel loader, and haul
    trucks) and starts the simulation clock so stripping unfolds progressively in 3D.
    """
    with world.lock:
        try:
            pid = _resolve_pit_id(world, pit_id)
            tid = None if topsoil_id is None else _to_int(topsoil_id, "topsoil_id")
            if simulated:
                res = world.sim.start_topsoil_stripping(pid, topsoil_id=tid)
                world.running = True
                return {
                    "ok": True,
                    "message": (
                        f"Started topsoil stripping on pit {res['pit_id']} ({res['target_tonnes']:,.0f} t, "
                        f"0 kg explosives): {res['dozers']} bulldozers, 1 wheel loader, and {res['trucks']} "
                        f"haul trucks hauling {res['road_m']:,.0f} m to Topsoil Pile {res['topsoil_id']}. "
                        f"Watch live at {world.speed:g}x or use Speed / Skip to fast-forward."
                    ),
                    **res,
                }
            res = world.sim.strip_topsoil(pid, topsoil_id=tid)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
    return {
        "ok": True,
        "message": (
            f"Stripped {res['bank_m3']:,.0f} bank m3 ({res['tonnes']:,.0f} t) of organic topsoil from pit {res['pit_id']} "
            f"(free-dig, 0 kg explosives) and hauled {res['road_m']:,.0f} m to Topsoil Stockpile {res['topsoil_id']} "
            f"({res['loose_m3']:,.0f} loose m3 salvaged for reclamation)."
        ),
        **res,
    }


def strip_overburden(
    world: World,
    pit_id: int | None = None,
    dump_id: int | None = None,
) -> dict:
    """Release Bench 1 overburden for free-digging (zero explosives); requires topsoil stripped + Waste Dump road."""
    with world.lock:
        try:
            pid = _resolve_pit_id(world, pit_id)
            did = None if dump_id is None else _to_int(dump_id, "dump_id")
            res = world.sim.strip_overburden(pid, dump_id=did)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
    return {
        "ok": True,
        "message": (
            f"Released {res['bank_m3']:,.0f} bank m3 ({res['tonnes']:,.0f} t) of Bench 1 overburden in pit {res['pit_id']} "
            f"for free-digging (0 kg explosives) via {res['road_m']:,.0f} m haul road to Waste Dump {res['dump_id']}."
        ),
        **res,
    }


def blast(
    world: World,
    pit_id: int,
    volume_m3: float | None = None,
    require_prestrip: bool = False,
) -> dict:
    """Immediately blast the next in-situ bank volume in dig order in pit_id."""
    try:
        pid = _to_int(pit_id, "pit_id")
        vol = None if volume_m3 is None else _to_float(volume_m3, "volume_m3")
    except ValueError as e:
        return {"ok": False, "message": str(e)}
    if vol is not None and vol <= 0.0:
        return {"ok": False, "message": "Blast volume must be positive."}

    with world.lock:
        if pid not in world.layout.pits:
            return {"ok": False, "message": f"Pit {pid} does not exist."}
        pit = world.layout.pits[pid]
        if require_prestrip and not pit.topsoil_stripped and pit.removed_bank_m3 <= EPS:
            return {
                "ok": False,
                "message": (
                    f"Pit {pid} still has {world.sim.topsoil_depth_m:g} m of organic topsoil! "
                    f"Build a Topsoil Pile + connecting Haul Road and run 'Strip Topsoil' first "
                    f"(then Free-Dig Overburden before blasting bedrock)."
                ),
            }
        try:
            blasted_m3, explosives_kg = world.sim.blast_pit(pid, vol)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
        blasted_t = blasted_m3 * world.sim.density
        blasted_in_place = pit.blasted_in_place_m3
        in_situ = pit.in_situ_m3

    if blasted_m3 <= EPS:
        return {
            "ok": False,
            "message": f"Pit {pid} has no unblasted in-situ rock remaining.",
            "pit_id": pid,
            "blasted_bank_m3": 0.0,
            "blasted_tonnes": 0.0,
            "explosives_kg": 0.0,
            "blasted_in_place_m3": blasted_in_place,
            "in_situ_m3": in_situ,
        }
    return {
        "ok": True,
        "message": (
            f"Blasted {blasted_m3:,.0f} bank m3 ({blasted_t:,.0f} t) in pit {pid} "
            f"using {explosives_kg:,.0f} kg explosives "
            f"({blasted_in_place:,.0f} bank m3 blasted in place)."
        ),
        "pit_id": pid,
        "blasted_bank_m3": blasted_m3,
        "blasted_tonnes": blasted_t,
        "explosives_kg": explosives_kg,
        "blasted_in_place_m3": blasted_in_place,
        "in_situ_m3": in_situ,
    }


def blast_strip(
    world: World,
    pit_id: int,
    x: float,
    y: float,
    width: float,
    length: float,
    require_prestrip: bool = False,
) -> dict:
    """Immediately blast current-bench in-situ cells inside (x, y, width, length) in pit_id."""
    try:
        pid = _to_int(pit_id, "pit_id")
        x0 = _to_float(x, "x")
        y0 = _to_float(y, "y")
        w = _to_float(width, "width")
        l = _to_float(length, "length")
    except ValueError as e:
        return {"ok": False, "message": str(e)}
    if w <= 0.0 or l <= 0.0:
        return {"ok": False, "message": "Strip width and length must be positive."}

    with world.lock:
        if pid not in world.layout.pits:
            return {"ok": False, "message": f"Pit {pid} does not exist."}
        pit = world.layout.pits[pid]
        if require_prestrip and not pit.topsoil_stripped and pit.removed_bank_m3 <= EPS:
            return {
                "ok": False,
                "message": (
                    f"Pit {pid} still has {world.sim.topsoil_depth_m:g} m of organic topsoil! "
                    f"Build a Topsoil Pile + connecting Haul Road and click 'Strip Topsoil' first "
                    f"(then Free-Dig OB before blasting bedrock)."
                ),
            }
        try:
            blasted_m3, explosives_kg = world.sim.blast_strip(pid, x0, y0, w, l)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
        blasted_t = blasted_m3 * world.sim.density
        blasted_in_place = pit.blasted_in_place_m3
        in_situ = pit.in_situ_m3

    if blasted_m3 <= EPS:
        return {
            "ok": False,
            "message": f"No unblasted in-situ cells inside that strip on pit {pid}'s current bench.",
            "pit_id": pid,
            "blasted_bank_m3": 0.0,
            "blasted_tonnes": 0.0,
            "explosives_kg": 0.0,
            "blasted_in_place_m3": blasted_in_place,
            "in_situ_m3": in_situ,
        }
    return {
        "ok": True,
        "message": (
            f"Blasted strip {w:g} x {l:g} m at ({x0:g}, {y0:g}) in pit {pid}: "
            f"{blasted_m3:,.0f} bank m3 ({blasted_t:,.0f} t), {explosives_kg:,.0f} kg explosives "
            f"({blasted_in_place:,.0f} bank m3 blasted in place)."
        ),
        "pit_id": pid,
        "blasted_bank_m3": blasted_m3,
        "blasted_tonnes": blasted_t,
        "explosives_kg": explosives_kg,
        "blasted_in_place_m3": blasted_in_place,
        "in_situ_m3": in_situ,
    }


def set_auto_blast(world: World, on: bool) -> dict:
    """Enable or disable automatic blasting when the excavator runs out of blasted rock."""
    if not isinstance(on, bool):
        return {"ok": False, "message": "on must be a boolean."}
    with world.lock:
        enabled = world.sim.set_auto_blast(on)
    return {
        "ok": True,
        "message": f"Auto-blast {'enabled' if enabled else 'disabled'}.",
        "auto_blast": enabled,
    }


# --- exploration drilling tools (immediate, no proposal step) ---------------
def _format_hole_line(dh, cutoff: float) -> str:
    ore_m = dh.ore_metres(cutoff)
    best = dh.best_interval
    u = dh.unit if hasattr(dh, "unit") else "g/t"
    extra = ""
    if getattr(dh, "primary_element", "Au") == "Au" and getattr(dh, "max_cu_pct", 0.0) >= 0.25:
        extra += f", peak {dh.max_cu_pct:.2f}% Cu"
    if getattr(dh, "has_paf", False):
        extra += " [PAF sulfide]"
    if ore_m > EPS and best is not None:
        dom = best.get("domain", "")
        dom_s = f" {dom}" if dom else ""
        return (
            f"DH{dh.id} at ({dh.x:g}, {dh.y:g}) to {dh.depth_m:g} m: "
            f"peak {dh.max_grade_gt:.2f} {u} ({best['from_m']:g}-{best['to_m']:g} m{dom_s}), "
            f"{ore_m:g} m ore (>= {cutoff:g} {u}){extra}"
        )
    return (
        f"DH{dh.id} at ({dh.x:g}, {dh.y:g}) to {dh.depth_m:g} m: "
        f"barren (max {dh.max_grade_gt:.2f} {u}, < {cutoff:g} {u} cutoff){extra}"
    )


def drill(world: World, x: float, y: float, depth_m: float | None = None) -> dict:
    """Immediately drill one vertical exploration hole at (x, y) and return gold assays."""
    try:
        px = _to_float(x, "x")
        py = _to_float(y, "y")
        depth = None if depth_m is None else _to_float(depth_m, "depth_m")
    except ValueError as e:
        return {"ok": False, "message": str(e)}

    with world.lock:
        try:
            dh = world.sim.drill_hole(px, py, depth)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
        cutoff = world.sim.cutoff_grade_gt
        data = dh.to_dict(cutoff_gt=cutoff)
        strata = data.get("strata") or []
        strata_str = " -> ".join(
            f"{s['from_m']:g}-{s['to_m']:g}m {s['lithology']}{' [PAF]' if s['paf'] else ''}"
            for s in strata
        )

    msg = _format_hole_line(dh, cutoff) + "."
    if strata_str:
        msg += f" Strata: {strata_str}."
    return {
        "ok": True,
        "message": msg,
        "drillhole": data,
    }


def drill_grid(
    world: World,
    x: float,
    y: float,
    width: float,
    length: float,
    spacing_m: float | None = None,
    depth_m: float | None = None,
) -> dict:
    """Immediately drill a regular grid of vertical exploration holes inside a rectangle."""
    dr = world.cfg.get("drilling", {})
    default_spacing = float(dr.get("default_grid_spacing_m", 40.0))
    max_holes = int(dr.get("max_grid_holes", 25))
    try:
        x0 = _to_float(x, "x")
        y0 = _to_float(y, "y")
        w = _to_float(width, "width")
        l = _to_float(length, "length")
        spacing = default_spacing if spacing_m is None else _to_float(spacing_m, "spacing_m")
        depth = None if depth_m is None else _to_float(depth_m, "depth_m")
    except ValueError as e:
        return {"ok": False, "message": str(e)}

    if w < 0.0 or l < 0.0:
        return {"ok": False, "message": "Grid width and length must be non-negative."}
    if spacing <= 0.0:
        return {"ok": False, "message": "Grid spacing must be positive."}
    map_w, map_l = _map_bounds(world)
    if x0 < 0.0 or y0 < 0.0 or x0 + w > map_w + EPS or y0 + l > map_l + EPS:
        return {
            "ok": False,
            "message": f"Drill grid runs off the {map_w:g} x {map_l:g} m map.",
        }

    nx = int(math.floor(w / spacing + EPS)) + 1 if w > EPS else 1
    ny = int(math.floor(l / spacing + EPS)) + 1 if l > EPS else 1
    total = nx * ny
    if total > max_holes:
        return {
            "ok": False,
            "message": (
                f"Grid would drill {total} holes (max {max_holes} per call). "
                "Increase spacing or shrink the area."
            ),
        }

    if depth is not None and (depth <= 0.0 or depth > world.sim.max_drill_depth_m + EPS):
        return {
            "ok": False,
            "message": f"Drill depth must be between 0 and {world.sim.max_drill_depth_m:g} m.",
        }

    holes = []
    with world.lock:
        cutoff = world.sim.cutoff_grade_gt
        for j in range(ny):
            py = min(y0 + j * spacing, map_l)
            for i in range(nx):
                px = min(x0 + i * spacing, map_w)
                holes.append(world.sim.drill_hole(px, py, depth))
        hits = [h for h in holes if h.ore_metres(cutoff) > EPS]
        best = max(holes, key=lambda h: h.max_grade_gt) if holes else None
        serialized = [h.to_dict(cutoff_gt=cutoff) for h in holes]

    msg = f"Drilled {len(holes)} holes on {spacing:g} m spacing: {len(hits)} hit ore (>= {cutoff:g} g/t)."
    if best is not None and best.ore_metres(cutoff) > EPS:
        msg += f" Best: {_format_hole_line(best, cutoff)}."
    elif best is not None:
        msg += f" Highest grade seen: {best.max_grade_gt:.2f} g/t in DH{best.id}."
    return {
        "ok": True,
        "message": msg,
        "count": len(holes),
        "hits": len(hits),
        "drillholes": serialized,
    }


def exploration_summary(world: World) -> dict:
    """Summarize all drillholes drilled so far (never exposes un-drilled blocks)."""
    with world.lock:
        holes = list(world.layout.drillholes.values())
        cutoff = world.sim.cutoff_grade_gt
        if not holes:
            return {
                "ok": True,
                "message": f"No drillholes drilled yet (cutoff {cutoff:g} g/t). Drill points on the map to explore.",
                "count": 0,
                "hits": 0,
                "drillholes": [],
            }
        ranked = sorted(holes, key=lambda h: h.max_grade_gt, reverse=True)
        hits = [h for h in ranked if h.ore_metres(cutoff) > EPS]
        top_lines = [_format_hole_line(h, cutoff) for h in ranked[:5]]
        serialized = [h.to_dict(cutoff_gt=cutoff) for h in ranked]

    header = f"Exploration: {len(holes)} drillholes, {len(hits)} mineralized (>= {cutoff:g} g/t cutoff)."
    return {
        "ok": True,
        "message": header + " Top results: " + "; ".join(top_lines) + ".",
        "count": len(holes),
        "hits": len(hits),
        "drillholes": serialized,
    }


def describe_mine(world: World) -> dict:
    """Return a short text summary of the mine (ids, sizes, positions, what is running)."""
    with world.lock:
        map_w, map_l = _map_bounds(world)
        layout = world.layout
        sim = world.sim
        s = sim.stats()
        state_str = "running" if world.running else "paused"
        lines = [
            f"Map: {map_w:g} x {map_l:g} m | {state_str} at {world.speed:g}x | t = {s['sim_time_s'] / 3600:.2f} h"
        ]

        if layout.pits:
            pit_parts = []
            for pid, pit in sorted(layout.pits.items()):
                x, y, w, l = pit.rect
                pct = (pit.removed_bank_m3 / pit.design_volume_m3) if pit.design_volume_m3 > 0 else 0.0
                pit_parts.append(
                    f"pit {pid}: {w:g}x{l:g}x{pit.depth:g} m at ({x:g}, {y:g}) "
                    f"({pct:.0%} dug, {pit.blasted_in_place_m3:,.0f} m3 blasted in place)"
                )
            lines.append("Pits: " + "; ".join(pit_parts))
        else:
            lines.append("Pits: none")

        if layout.dumps:
            dump_parts = []
            for did, dump in sorted(layout.dumps.items()):
                x, y, w, l = dump.rect
                tag = (
                    "PAF waste dump" if dump.waste_class == "paf"
                    else ("topsoil pile" if dump.kind == "topsoil"
                          else ("ore stockpile" if dump.kind == "ore" else "dump"))
                )
                extra = f"{dump.placed_loose_m3:,.0f} loose m3"
                if dump.kind == "ore" and dump.placed_tonnes > EPS:
                    extra = f"{dump.placed_tonnes:,.0f} t @ {dump.avg_grade_gt:.2f} g/t"
                dump_parts.append(
                    f"{tag} {did}: {w:g}x{l:g} m ({dump.lift_height:g} m lifts) at ({x:g}, {y:g}) "
                    f"({extra})"
                )
            lines.append("Dumps/Stockpiles: " + "; ".join(dump_parts))
        else:
            lines.append("Dumps: none")

        if layout.plants:
            pl_parts = [
                f"plant {plid}: {pl.rect[2]:g}x{pl.rect[3]:g} m at ({pl.rect[0]:g}, {pl.rect[1]:g}) "
                f"({pl.throughput_tpd:,.0f} t/day, {pl.state}, {pl.gold_recovered_oz:,.1f} oz poured)"
                for plid, pl in sorted(layout.plants.items())
            ]
            lines.append("Plants: " + "; ".join(pl_parts))

        if layout.tsfs:
            tsf_parts = [
                f"TSF {tid}: {t.rect[2]:g}x{t.rect[3]:g} m at ({t.rect[0]:g}, {t.rect[1]:g}) "
                f"({t.solids_t:,.0f} t solids, pond {t.pond_volume_m3:,.0f} m3, freeboard {t.freeboard_m:.1f} m)"
                for tid, t in sorted(layout.tsfs.items())
            ]
            lines.append("TSFs: " + "; ".join(tsf_parts))

        if layout.roads.roads:
            road_parts = []
            for rid, rnodes in sorted(layout.roads.roads.items()):
                coords = [layout.roads.nodes[n] for n in rnodes]
                length = sum(
                    math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(coords, coords[1:])
                )
                pts_str = "->".join(f"({p[0]:g}, {p[1]:g})" for p in coords)
                road_parts.append(f"road {rid}: {pts_str} ({length:.0f} m)")
            lines.append("Roads: " + "; ".join(road_parts))
        else:
            lines.append("Roads: none")

        if layout.conveyors:
            cv_parts = []
            for cid in sorted(layout.conveyors):
                ct = layout.conveyor_telemetry(cid, sim_time_s=float(sim.env.now))
                cv_parts.append(
                    f"conveyor {cid} (stockpile {ct['stockpile_id']}->plant {ct['plant_id']}, "
                    f"{ct['length_m']:.0f} m, {ct['state']}, {ct['rate_tph']:.1f} t/h / "
                    f"{ct['rate_tpd']:,.0f} t/d, util {ct['utilization_pct']:.0f}%, "
                    f"{ct['ore_conveyed_t']:,.0f} t conveyed)"
                )
            lines.append("Conveyors: " + "; ".join(cv_parts))
        if layout.pipelines:
            pp_parts = [
                f"slurry/reclaim pipe {pid} (plant {p['plant_id']}->TSF {p['tsf_id']}, {p['length_m']:.0f} m)"
                for pid, p in sorted(layout.pipelines.items())
            ]
            lines.append("Slurry Pipelines: " + "; ".join(pp_parts))
        if layout.water_ponds:
            wp_parts = []
            for wpid, wp in sorted(layout.water_ponds.items()):
                ov_tag = (
                    f", OVERFLOW {wp.overflow_m3:,.0f} m3 (+{wp.last_overflow_m3_day:,.0f} m3/d)"
                    if wp.overflow_m3 > 1.0 or wp.last_overflow_m3_day > 0.5 else ""
                )
                wp_parts.append(
                    f"{wp.label} {wpid} ({wp.kind}): {wp.rect[2]:g}x{wp.rect[3]:g}x{wp.depth_m:g} m "
                    f"at ({wp.rect[0]:g}, {wp.rect[1]:g}) ({wp.volume_m3:,.0f}/{wp.usable_capacity_m3:,.0f} m3{ov_tag})"
                )
            lines.append("Water Ponds: " + "; ".join(wp_parts))
        if layout.channels:
            ch_parts = [
                f"{ch['kind']} channel {cid}: {ch.get('source') or 'site'}->{ch.get('dest') or 'catchment'} "
                f"({ch['length_m']:.0f} m)"
                for cid, ch in sorted(layout.channels.items())
            ]
            lines.append("Channels: " + "; ".join(ch_parts))
        if layout.water_pipes:
            wpi_parts = [
                f"water pipe {pid}: {p.get('source')}->{p.get('dest')} ({p['length_m']:.0f} m, {p['capacity_m3_day']:,.0f} m3/d)"
                for pid, p in sorted(layout.water_pipes.items())
            ]
            lines.append("Water Pipes: " + "; ".join(wpi_parts))
        if layout.pumps:
            pm_parts = [
                f"pump {pid} at ({p['x']:g}, {p['y']:g}) ({p['capacity_m3_day']:,.0f} m3/d)"
                for pid, p in sorted(layout.pumps.items())
            ]
            lines.append("Pumps: " + "; ".join(pm_parts))

        lines.append(
            f"Water & Climate: rain {s['rainfall_mm_day']:g} mm/d, evap {s['evaporation_mm_day']:g} mm/d, "
            f"zero_discharge={'ON' if s['zero_discharge'] else 'OFF'}, "
            f"dewatering={'ON' if s['dewatering_on'] else 'OFF'}, "
            f"pit_water {s['pit_water_m3']:,.0f} m3 ({s['pit_water_depth_m']:.1f} m), "
            f"water_ponds {s['water_ponds_m3']:,.0f} m3"
        )
        lines.append(
            f"Finance: cash ${s['cash_balance_usd']:,.0f} (budget ${s['investor_budget_usd']:,.0f}, "
            f"CAPEX ${s['capex_usd']:,.0f}, revenue ${s['revenue_usd']:,.0f}, OPEX ${s['total_cost_usd']:,.0f}) | "
            f"Fleet: {s['excavators']} excavator(s), {s['trucks']} truck(s), bucket T{s['bucket_upgrade_level']}"
        )

        if layout.drillholes:
            cutoff = sim.cutoff_grade_gt
            ranked = sorted(layout.drillholes.values(), key=lambda h: h.max_grade_gt, reverse=True)
            hits = [h for h in ranked if h.ore_metres(cutoff) > EPS]
            top = ranked[0]
            lines.append(
                f"Drillholes: {len(ranked)} drilled ({len(hits)} hit ore >= {cutoff:g} g/t; "
                f"best DH{top.id} at ({top.x:g}, {top.y:g}) max {top.max_grade_gt:.2f} g/t)"
            )
        else:
            lines.append("Drillholes: none")

        if sim.ready:
            ore_part = ""
            if sim.active_stockpile_id is not None and sim.route_ore is not None:
                ore_part = (
                    f", ore -> stockpile {sim.active_stockpile_id} ({sim.route_ore.length:.0f} m, "
                    f"cutoff {sim.cutoff_grade_gt:g} g/t)"
                )
            lines.append(
                f"Excavator: pit {sim.active_pit_id} -> dump {sim.active_dump_id} "
                f"({sim.route.length:.0f} m haul{ore_part}) | {sim.active_trucks} trucks | "
                f"dug {s['tonnes_dug']:,.0f} t, dumped {s['tonnes_dumped']:,.0f} t ({s['loads']} loads)"
            )
        else:
            lines.append("Excavator: unassigned (0 trucks)")

        bp_snap = sim.blueprint.snapshot()
        if bp_snap["mode"] or bp_snap["total_tasks"] > 0:
            act = bp_snap.get("active_task")
            act_str = (
                f", building {act['label']} ({act['progress'] * 100:.0f}%)"
                if act else ""
            )
            lines.append(
                f"Blueprint: mode={'ON' if bp_snap['mode'] else 'OFF'}, "
                f"{bp_snap['built_tasks']}/{bp_snap['total_tasks']} built, "
                f"{bp_snap['unapproved_tasks']} unapproved{act_str} "
                f"(est. CAPEX ${bp_snap['total_capex_usd']:,.0f}, {bp_snap['remaining_hours']:.1f} h left)"
            )

        ms = s.get("mission_status")
        if ms:
            lines.append(
                f"Campaign Mission: M{ms['number']} ({ms['title']}) — "
                f"{'PASSED' if ms['completed'] else 'IN PROGRESS'} "
                f"({ms['stars']}/3 stars, {ms['passed_count']}/{ms['total_criteria']} criteria)"
            )

        if s.get("feedback_alerts"):
            fb_parts = [
                f"[{a['severity'].upper()}] {a['source']}->{a['target']}: {a.get('cause', a['message'])} -> {a.get('effect', '')} (Fix: {a.get('fix', '')})"
                for a in s["feedback_alerts"]
            ]
            lines.append("Active Feedback Loops: " + " | ".join(fb_parts))

        if world.pending is not None:
            p = world.pending
            if p["type"] == "pit":
                x, y, w, l = p["rect"]
                lines.append(f"Pending: pit {w:g}x{l:g}x{p['depth']:g} m at ({x:g}, {y:g})")
            elif p["type"] == "dump":
                x, y, w, l = p["rect"]
                lines.append(f"Pending: dump {w:g}x{l:g} m at ({x:g}, {y:g})")
            elif p["type"] == "stockpile":
                x, y, w, l = p["rect"]
                lines.append(f"Pending: ore stockpile {w:g}x{l:g} m at ({x:g}, {y:g})")
            elif p["type"] == "paf_dump":
                x, y, w, l = p["rect"]
                lines.append(f"Pending: PAF waste dump {w:g}x{l:g} m at ({x:g}, {y:g})")
            elif p["type"] == "topsoil":
                x, y, w, l = p["rect"]
                lines.append(f"Pending: topsoil pile {w:g}x{l:g} m at ({x:g}, {y:g})")
            elif p["type"] == "plant":
                x, y, w, l = p["rect"]
                lines.append(f"Pending: processing plant {w:g}x{l:g} m at ({x:g}, {y:g})")
            elif p["type"] == "tsf":
                x, y, w, l = p["rect"]
                lines.append(f"Pending: TSF {w:g}x{l:g} m ({p['dam_height_m']:g} m dam) at ({x:g}, {y:g})")
            elif p["type"] == "water_pond":
                x, y, w, l = p["rect"]
                lines.append(f"Pending: {p['label']} {w:g}x{l:g}x{p['depth_m']:g} m at ({x:g}, {y:g})")
            elif p["type"] == "road":
                lines.append(f"Pending: road with {len(p['points'])} points")
            elif p["type"] in ("conveyor", "pipeline", "channel", "water_pipe"):
                lines.append(f"Pending: {p['type']} ({p.get('length_m', 0):.0f} m)")
            elif p["type"] == "pump":
                lines.append(f"Pending: pump station at ({p['x']:g}, {p['y']:g})")

    return {"ok": True, "message": "\n".join(lines)}


def message_developer(
    world: World,
    message: str,
    category: str = "feature_request",
) -> dict:
    """Relay a message, feature request, bug report, or question from the user to the local developer coding agent."""
    text = str(message or "").strip()
    if not text:
        return {"ok": False, "message": "Provide a non-empty message for the developer agent."}
    summary = describe_mine(world)["message"]
    with world.lock:
        clicks = [list(p) for p in world.clicks]
    rec = inbox.append_message(
        text,
        category=category,
        sender="embedded_agent",
        clicks=clicks,
        mine_summary=summary,
    )
    return {
        "ok": True,
        "message": f"Sent to your developer agent (#{rec['id']}, {rec['category']}): {rec['message']}",
        "record": rec,
    }


def set_display(
    world: World,
    show_drillholes: bool | None = None,
    show_drillhole_labels: bool | None = None,
    show_labels: bool | None = None,
    subsurface_open: bool | None = None,
    corelog_open: bool | None = None,
    ground_opacity: float | None = None,
    wireframe: bool | None = None,
    collapse_dashboard: bool | None = None,
    collapse_toolbar: bool | None = None,
    collapse_console: bool | None = None,
) -> dict:
    """Control 3D viewport layers, panels, and visual display settings."""
    bool_fields = {
        "show_drillholes": show_drillholes,
        "show_drillhole_labels": show_drillhole_labels,
        "show_labels": show_labels,
        "subsurface_open": subsurface_open,
        "corelog_open": corelog_open,
        "wireframe": wireframe,
        "collapse_dashboard": collapse_dashboard,
        "collapse_toolbar": collapse_toolbar,
        "collapse_console": collapse_console,
    }
    if all(v is None for v in bool_fields.values()) and ground_opacity is None:
        return {"ok": False, "message": "Specify at least one display setting to change."}
    changed: list[str] = []
    with world.lock:
        for k, v in bool_fields.items():
            if v is not None:
                world.display[k] = bool(v)
                changed.append(f"{k}={'ON' if bool(v) else 'OFF'}")
        if ground_opacity is not None:
            op = max(0.05, min(1.0, float(ground_opacity)))
            world.display["ground_opacity"] = round(op, 2)
            changed.append(f"ground_opacity={int(round(op * 100))}%")
        d = dict(world.display)
    return {"ok": True, "message": "Display updated: " + ", ".join(changed) + ".", "display": d}


def control_camera(
    world: World,
    preset: str | None = None,
    target: str | None = None,
    x: float | None = None,
    y: float | None = None,
    zoom: str = "medium",
    inspect: bool = False,
) -> dict:
    """Move/focus the 3D browser camera on a view preset, component (e.g. 'pit:1', 'pond:3', 'plant:1', 'tsf:1', 'dump:2'), or (x, y) coordinates."""
    z_key = str(zoom or "medium").strip().lower()
    if z_key not in ("close", "medium", "wide"):
        z_key = "medium"
    dist_map = {"close": 95.0, "medium": 175.0, "wide": 340.0}
    dist = dist_map[z_key]

    with world.lock:
        map_w, map_l = _map_bounds(world)
        layout = world.layout
        tx, ty = map_w / 2.0, map_l / 2.0
        desc = "overview"
        inspect_ref: dict | None = None

        if preset:
            p = str(preset).strip().lower()
            if p not in ("overview", "top_down", "north", "south", "east", "west"):
                return {"ok": False, "message": "Preset must be one of: overview, top_down, north, south, east, west."}
            desc = p
            world.queue_ui_action({"type": "camera", "preset": p, "x": tx, "y": ty, "dist": dist})
            return {"ok": True, "message": f"Camera set to {p} view."}

        if target:
            t_raw = str(target).strip().lower()
            kind_tok, _, id_tok = t_raw.partition(":")
            want_id = int(id_tok) if id_tok.isdigit() else None
            resolved = None
            if kind_tok in ("pit", "pits") and layout.pits:
                pid = want_id if want_id in layout.pits else min(layout.pits)
                r = layout.pits[pid].rect
                resolved = (r[0] + r[2] / 2.0, r[1] + r[3] / 2.0, f"Pit {pid}", {"type": "pit", "id": pid})
            elif kind_tok in ("dump", "dumps", "waste", "ore", "stockpile", "paf", "topsoil") and layout.dumps:
                did = want_id if want_id in layout.dumps else None
                if did is None:
                    for k_d, d_obj in sorted(layout.dumps.items()):
                        if kind_tok in ("ore", "stockpile") and d_obj.kind == "ore":
                            did = k_d; break
                        if kind_tok == "paf" and d_obj.waste_class == "paf":
                            did = k_d; break
                        if kind_tok == "topsoil" and d_obj.kind == "topsoil":
                            did = k_d; break
                        if kind_tok in ("dump", "dumps", "waste") and d_obj.kind == "waste":
                            did = k_d; break
                if did is None:
                    did = min(layout.dumps)
                r = layout.dumps[did].rect
                resolved = (r[0] + r[2] / 2.0, r[1] + r[3] / 2.0, f"Dump {did}", {"type": "dump", "id": did})
            elif kind_tok in ("plant", "plants", "mill") and layout.plants:
                plid = want_id if want_id in layout.plants else min(layout.plants)
                r = layout.plants[plid].rect
                resolved = (r[0] + r[2] / 2.0, r[1] + r[3] / 2.0, f"Plant {plid}", {"type": "plant", "id": plid})
            elif kind_tok in ("tsf", "tsfs", "tailings") and layout.tsfs:
                tid = want_id if want_id in layout.tsfs else min(layout.tsfs)
                r = layout.tsfs[tid].rect
                resolved = (r[0] + r[2] / 2.0, r[1] + r[3] / 2.0, f"TSF {tid}", {"type": "tsf", "id": tid})
            elif kind_tok in ("pond", "water_pond", "contact", "sediment", "evap", "evaporation") and layout.water_ponds:
                wpid = want_id if want_id in layout.water_ponds else None
                if wpid is None:
                    for k_w, wp_obj in sorted(layout.water_ponds.items()):
                        if kind_tok in ("evap", "evaporation") and wp_obj.kind == "evap_pond":
                            wpid = k_w; break
                        if kind_tok == "sediment" and wp_obj.kind == "sediment_pond":
                            wpid = k_w; break
                        if kind_tok == "contact" and wp_obj.kind == "contact_pond":
                            wpid = k_w; break
                if wpid is None:
                    wpid = min(layout.water_ponds)
                r = layout.water_ponds[wpid].rect
                resolved = (r[0] + r[2] / 2.0, r[1] + r[3] / 2.0, f"Water Pond {wpid}", {"type": "water_pond", "id": wpid})
            elif kind_tok in ("pump", "pumps") and layout.pumps:
                pmid = want_id if want_id in layout.pumps else min(layout.pumps)
                pm = layout.pumps[pmid]
                resolved = (pm["x"], pm["y"], f"Pump {pmid}", {"type": "pump", "id": pmid})
            if resolved is None:
                return {"ok": False, "message": f"Could not find target {target!r} on the map."}
            tx, ty, desc, inspect_ref = resolved
        elif x is not None and y is not None:
            tx, ty = float(x), float(y)
            desc = f"({tx:g}, {ty:g})"
        else:
            return {"ok": False, "message": "Provide preset, target (e.g. 'pit:1', 'evap', 'plant:1'), or (x, y)."}

        act: dict = {"type": "camera", "x": tx, "y": ty, "dist": dist}
        if inspect and inspect_ref is not None:
            act["inspect"] = inspect_ref
        world.queue_ui_action(act)
    return {"ok": True, "message": f"Focused camera on {desc} ({z_key} zoom)."}


def restart_simulation(world: World) -> dict:
    """Rewind simulation time to Day 1 (t = 0) keeping all built mine infrastructure, roads, ponds,
    drillholes, and fleet intact while resetting the pit, dumps, plant, TSF, and water ledgers."""
    info = world.restart_simulation()
    return {
        "ok": True,
        "message": (
            f"Simulation restarted at Day 1 00:00 (paused) — kept all infrastructure "
            f"({info['pits']} pit, {info['dumps']} dumps/piles, {info['plants']} plant, "
            f"{info['tsfs']} TSF, {info['water_ponds']} ponds, {info['excavators']} EX, {info['trucks']} trucks); "
            f"pit is unexcavated with topsoil intact."
        ),
        **info,
    }


def reset_mine(world: World) -> dict:
    """Clear everything and reset to bare untouched ground at Day 1 00:00."""
    world.reset()
    return {
        "ok": True,
        "message": "Blank slate reset complete — bare ground at Day 1 00:00.",
    }


def _check_extension_free(
    world: World,
    strip_rect: tuple[float, float, float, float],
    kind: str,
    *,
    ignore_pit: int | None = None,
    ignore_dump: int | None = None,
    check_roads: bool = False,
) -> str | None:
    map_w, map_l = _map_bounds(world)
    if not _rect_inside_map(strip_rect, map_w, map_l):
        return f"Proposed {kind} extends outside the {map_w:g} x {map_l:g} m map."
    layout = world.layout
    for pid, pit in layout.pits.items():
        if pid != ignore_pit and _rects_overlap(strip_rect, pit.rect):
            return f"Proposed {kind} overlaps existing pit {pid}."
    for did, dump in layout.dumps.items():
        if did != ignore_dump and _rects_overlap(strip_rect, dump.rect):
            return f"Proposed {kind} overlaps existing dump {did}."
    for plid, plant in layout.plants.items():
        if _rects_overlap(strip_rect, plant.rect):
            return f"Proposed {kind} overlaps existing plant {plid}."
    for tid, tsf in layout.tsfs.items():
        if _rects_overlap(strip_rect, tsf.rect):
            return f"Proposed {kind} overlaps existing TSF {tid}."
    for wpid, wp in layout.water_ponds.items():
        if _rects_overlap(strip_rect, wp.rect):
            return f"Proposed {kind} overlaps existing water pond {wpid}."
    if check_roads and layout.roads.roads:
        for rid, rnodes in layout.roads.roads.items():
            pts = [layout.roads.nodes[n] for n in rnodes]
            for a, b in zip(pts, pts[1:]):
                if _segment_crosses_rect((a[0], a[1]), (b[0], b[1]), strip_rect):
                    return f"Proposed {kind} crosses existing haul road {rid} — choose a clear side."
    return None


def _estimate_strip_ore_t(world: World, strip_rect: tuple[float, float, float, float], depth_m: float, batter_deg: float, berm_m: float) -> float | None:
    """Estimate ore tonnes inside a pushback strip if exploration drilling (>=4 holes) has mapped the area."""
    if len(world.layout.drillholes) < int(world.cfg.get("drilling", {}).get("min_holes_for_3d", 4)):
        return None
    x0, y0, w, l = strip_rect
    bm = world.sim.block_model
    cutoff = float(world.sim.cutoff_grade_gt)
    density = float(world.sim.density)
    step = 5.0
    ore_m3 = 0.0
    n_benches = max(1, int(math.ceil(depth_m / 5.0 - EPS)))
    x = x0 + step * 0.5
    while x < x0 + w:
        y = y0 + step * 0.5
        while y < y0 + l:
            z_top = world.sim.terrain.height_at(x, y)
            for b in range(n_benches):
                cz = z_top - (b + 0.5) * 5.0
                g_map = bm.element_grades_at(x, y, cz)
                dep = bm.deposit
                g = g_map["Cu"] if dep == "copper" else (g_map["Fe"] if dep == "iron" else g_map["Au"])
                if g >= cutoff - EPS:
                    ore_m3 += step * step * 5.0
            y += step
        x += step
    return round(ore_m3 * density, 0)


def pushback_pit(
    world: World,
    pit_id: int | None = None,
    direction: str = "north",
    expand_m: float = 20.0,
) -> dict:
    """Phase 11b: Stage a lateral Phase 2 pit pushback (east/west/north/south) via simulated excavation."""
    try:
        ex = _to_float(expand_m, "expand_m")
    except ValueError as e:
        return {"ok": False, "message": str(e)}
    with world.lock:
        try:
            pid = _resolve_pit_id(world, pit_id)
            pit = world.layout.pits[pid]
            new_rect, strip_rect = Pit.compute_lateral_rect(pit.rect, direction, ex)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
        err = _check_extension_free(world, strip_rect, f"pit {pid} pushback", ignore_pit=pid, check_roads=True)
        if err:
            return {"ok": False, "message": err}
        lp = world.layout.loading_points.get(pid)
        try:
            res = pit.pushback_lateral(direction, ex, start_xy=lp)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
        # Site clearing & grubbing prep CAPEX ($12/m2 on newly annexed pushback strip)
        capex_usd = round(res["added_area_m2"] * 12.0, 2)
        world.sim.earthworks_capex_usd += capex_usd
        world.sim.expansion_actions_count += 1
        world.sim.notify_pit_changed()
        world.sim.record_cashflow_point(force=True)
        gt = world.sim.pit_geotech(pit)
        ore_est = _estimate_strip_ore_t(world, strip_rect, pit.depth, pit.batter_angle_deg, pit.berm_width_m)
    fos = gt.get("wall_fos") if gt else None
    ore_txt = f", est. +{ore_est:,.0f} t ore" if ore_est is not None else ""
    fos_txt = f", FoS {fos:.2f} ({str(gt.get('stability_status', '')).upper()})" if fos is not None else ""
    return {
        "ok": True,
        "message": (
            f"Pit {pid} Phase {res['pushback_count'] + 1} Pushback ({res['direction']} +{res['expand_m']:g} m) staged "
            f"for simulated excavation (zero instant cut): +{res['delta_volume_m3']:,.0f} bank m3{ore_txt}{fos_txt}, "
            f"prep CAPEX ${capex_usd:,.0f}."
        ),
        "pit_id": pid,
        **res,
        "est_ore_t": ore_est,
        "wall_fos": fos,
        "capex_usd": capex_usd,
    }


def expand_dump_footprint(
    world: World,
    dump_id: int,
    direction: str = "east",
    expand_m: float = 20.0,
) -> dict:
    """Phase 11b: Extend a Waste Dump, Ore Stockpile, PAF Dump, or Topsoil Pile footprint laterally."""
    try:
        did = _to_int(dump_id, "dump_id")
        ex = _to_float(expand_m, "expand_m")
    except ValueError as e:
        return {"ok": False, "message": str(e)}
    with world.lock:
        dump = world.layout.dumps.get(did)
        if dump is None:
            return {"ok": False, "message": f"Unknown dump/stockpile id {did}."}
        try:
            new_rect, strip_rect = Pit.compute_lateral_rect(dump.rect, direction, ex)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
        err = _check_extension_free(world, strip_rect, f"pad {did} extension", ignore_dump=did)
        if err:
            return {"ok": False, "message": err}
        tp = world.layout.tip_points.get(did)
        try:
            res = dump.expand_footprint(direction, ex, tip_xy=tp)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
        if dump.waste_class == "paf":
            rate_m2 = float(world.cfg.get("economics", {}).get("paf_dump_capex_usd_m2", 25.0))
        else:
            rate_m2 = 8.0
        capex_usd = round(res["added_area_m2"] * rate_m2, 2)
        world.sim.earthworks_capex_usd += capex_usd
        world.sim.expansion_actions_count += 1
        bays = world.sim.refresh_dump_bay_resource(dump)
        world.sim._pad_is_halted(did, dump)
        world.sim.record_cashflow_point(force=True)
        new_pct = round(min(100.0, dump.fill_pct * 100.0), 1)
    label = (
        "Ore Stockpile" if dump.kind == "ore"
        else ("Topsoil Pile" if dump.kind == "topsoil" else ("PAF Dump" if dump.waste_class == "paf" else "Waste Dump"))
    )
    return {
        "ok": True,
        "message": (
            f"{label} {did} footprint extended {res['direction']} +{res['expand_m']:g} m "
            f"(+{res['added_capacity_m3']:,.0f} loose m3 capacity, fill now {new_pct:.1f}%, "
            f"{bays} tipping bays, CAPEX ${capex_usd:,.0f})."
        ),
        "dump_id": did,
        **res,
        "fill_pct": new_pct,
        "tipping_bays": bays,
        "capex_usd": capex_usd,
    }


def preview_modification(
    world: World,
    kind: str,
    target_id: int = 1,
    depth_m: float | None = None,
    batter_angle_deg: float | None = None,
    berm_width_m: float | None = None,
    direction: str = "north",
    expand_m: float = 20.0,
    extra_lifts: int = 1,
    raise_m: float = 3.0,
    add_tpd: float = 2000.0,
) -> dict:
    """Phase 11b Read-only pre-confirm engineering delta preview (CAPEX, FoS, ore/volume, new fill %)."""
    k = str(kind or "").strip().lower()
    with world.lock:
        if k == "pit_redesign":
            pit = world.layout.pits.get(int(target_id))
            if pit is None:
                return {"ok": False, "message": f"Unknown pit {target_id}."}
            new_d = float(pit.depth if depth_m is None else depth_m)
            new_bat = float(pit.batter_angle_deg if batter_angle_deg is None else batter_angle_deg)
            new_berm = float(pit.berm_width_m if berm_width_m is None else berm_width_m)
            pd_cfg = world.cfg.get("pit_design", {})
            from .geotech import evaluate_pit_stability
            gt = evaluate_pit_stability(
                depth_m=new_d, bench_height_m=pit.bench_height,
                batter_angle_deg=new_bat, berm_width_m=new_berm,
                density_t_m3=world.sim.density,
                overburden_depth_m=world.sim.block_model.overburden_depth_m,
                oxide_depth_m=world.sim.block_model.oxide_depth_m,
                transition_depth_m=world.sim.block_model.transition_depth_m,
                dewatering_on=world.sim.dewatering_on,
                pit_water_m3=world.sim._pit_water_share_m3(pit),
                pit_area_m2=float(pit.rect[2] * pit.rect[3]),
                min_safe_fos=float(pd_cfg.get("min_safe_fos", 1.30)),
                critical_fos=float(pd_cfg.get("critical_fos", 1.10)),
            )
            # Estimate new vs current design volume using identical frustum formula (exact 0 delta when unchanged)
            setb = bench_setback(pit.bench_height, new_bat, new_berm)
            old_setb = pit.setback
            w0, l0 = pit.rect[2], pit.rect[3]
            def _frustum_vol(depth_val: float, sb: float) -> float:
                nb_v = max(1, int(math.ceil(depth_val / pit.bench_height - EPS)))
                tot_v = 0.0
                for bi in range(nb_v):
                    bh = min(pit.bench_height, depth_val - bi * pit.bench_height)
                    bw = max(0.0, w0 - 2.0 * bi * sb)
                    bl = max(0.0, l0 - 2.0 * bi * sb)
                    if bw <= EPS or bl <= EPS:
                        break
                    tot_v += bw * bl * bh
                return tot_v
            est_vol = _frustum_vol(new_d, setb)
            old_est = _frustum_vol(pit.depth, old_setb)
            delta_m3 = est_vol - old_est
            if abs(delta_m3) < 1.0:
                delta_m3 = 0.0
            st_lbl = str(gt.get("stability_status", "safe")).upper()
            delta_lbl = "No geometry change" if delta_m3 == 0.0 else f"{'+' if delta_m3 > 0 else ''}{delta_m3:,.0f} bank m³"
            summary = (
                f"{delta_lbl} · "
                f"FoS {gt['wall_fos']:.2f} ({st_lbl}) · CAPEX $0"
            )
            return {
                "ok": True,
                "kind": k,
                "delta_volume_m3": round(delta_m3, 0),
                "delta_tonnes": round(delta_m3 * world.sim.density, 0),
                "new_fos": round(float(gt["wall_fos"]), 2),
                "fos_status": st_lbl,
                "capex_usd": 0.0,
                "summary": summary,
                "message": summary,
            }

        if k == "pit_pushback":
            pit = world.layout.pits.get(int(target_id))
            if pit is None:
                return {"ok": False, "message": f"Unknown pit {target_id}."}
            try:
                new_rect, strip_rect = Pit.compute_lateral_rect(pit.rect, direction, float(expand_m))
            except ValueError as e:
                return {"ok": False, "message": str(e)}
            err = _check_extension_free(world, strip_rect, f"pit {target_id} pushback", ignore_pit=int(target_id), check_roads=True)
            if err:
                return {"ok": False, "message": err}
            area_add = strip_rect[2] * strip_rect[3]
            # Approximate bank volume added across stepped benches
            setb = pit.setback
            nb = max(1, int(math.ceil(pit.depth / pit.bench_height - EPS)))
            old_est, new_est = 0.0, 0.0
            for bi in range(nb):
                bh = min(pit.bench_height, pit.depth - bi * pit.bench_height)
                old_est += max(0.0, pit.rect[2] - 2 * bi * setb) * max(0.0, pit.rect[3] - 2 * bi * setb) * bh
                new_est += max(0.0, new_rect[2] - 2 * bi * setb) * max(0.0, new_rect[3] - 2 * bi * setb) * bh
            delta_m3 = max(0.0, new_est - old_est)
            ore_est = _estimate_strip_ore_t(world, strip_rect, pit.depth, pit.batter_angle_deg, pit.berm_width_m)
            capex = round(area_add * 12.0, 0)
            gt = world.sim.pit_geotech(pit)
            fos = gt["wall_fos"] if gt else 2.0
            ore_str = f" · Est. +{ore_est:,.0f} t ore" if ore_est is not None else ""
            summary = f"+{delta_m3:,.0f} bank m³{ore_str} · FoS {fos:.2f} · CAPEX ${capex:,.0f}"
            return {
                "ok": True,
                "kind": k,
                "delta_volume_m3": round(delta_m3, 0),
                "est_ore_t": ore_est,
                "new_fos": round(float(fos), 2),
                "capex_usd": capex,
                "summary": summary,
                "message": summary,
            }

        if k == "dump_footprint":
            dump = world.layout.dumps.get(int(target_id))
            if dump is None:
                return {"ok": False, "message": f"Unknown dump {target_id}."}
            try:
                new_rect, strip_rect = Pit.compute_lateral_rect(dump.rect, direction, float(expand_m))
            except ValueError as e:
                return {"ok": False, "message": str(e)}
            err = _check_extension_free(world, strip_rect, f"pad {target_id} extension", ignore_dump=int(target_id))
            if err:
                return {"ok": False, "message": err}
            area_add = strip_rect[2] * strip_rect[3]
            rate_m2 = float(world.cfg.get("economics", {}).get("paf_dump_capex_usd_m2", 25.0)) if dump.waste_class == "paf" else 8.0
            capex = round(area_add * rate_m2, 0)
            # Estimate new geometric capacity via frustum formula
            h_max = dump.max_lifts * dump.lift_height
            if dump.repose_deg >= 89.5:
                new_cap = new_rect[2] * new_rect[3] * h_max
            else:
                tan_r = math.tan(math.radians(max(15.0, min(85.0, dump.repose_deg))))
                h_eff = min(h_max, 0.5 * min(new_rect[2], new_rect[3]) * tan_r)
                w1, l1 = new_rect[2], new_rect[3]
                w2, l2 = max(0.0, w1 - 2 * h_eff / tan_r), max(0.0, l1 - 2 * h_eff / tan_r)
                new_cap = (h_eff / 6.0) * (w1 * l1 + w2 * l2 + (w1 + w2) * (l1 + l2))
            delta_cap = max(0.0, new_cap - dump.design_capacity_m3)
            new_fill = min(100.0, (dump.placed_loose_m3 / max(new_cap, EPS)) * 100.0)
            summary = f"+{delta_cap:,.0f} m³ cap · Fill → {new_fill:.1f}% · CAPEX ${capex:,.0f}"
            return {
                "ok": True,
                "kind": k,
                "added_capacity_m3": round(delta_cap, 0),
                "new_fill_pct": round(new_fill, 1),
                "capex_usd": capex,
                "summary": summary,
                "message": summary,
            }

        if k in ("dump_lift", "dump_capacity"):
            dump = world.layout.dumps.get(int(target_id))
            if dump is None:
                return {"ok": False, "message": f"Unknown dump/stockpile {target_id}."}
            if dump.kind == "topsoil":
                return {"ok": False, "message": "Topsoil piles are limited to shallow low-compaction lifts; build another topsoil pad instead."}
            add = max(1, min(3, int(extra_lifts)))
            new_max_lifts = dump.max_lifts + add
            capex = round(120000.0 * add, 2)
            summary = f"+{add} lift(s) -> {new_max_lifts} max lifts · CAPEX ${capex:,.0f}"
            return {
                "ok": True,
                "kind": k,
                "extra_lifts": add,
                "new_max_lifts": new_max_lifts,
                "capex_usd": capex,
                "summary": summary,
                "message": summary,
            }

        if k == "tsf_raise":
            tsf = world.layout.tsfs.get(int(target_id))
            if tsf is None:
                return {"ok": False, "message": f"Unknown TSF {target_id}."}
            dh = float(raise_m)
            perim_m = 2.0 * (tsf.rect[2] + tsf.rect[3])
            ew_rate = float(world.cfg.get("economics", {}).get("earthworks_capex_usd_m3", 4.50))
            capex = round(perim_m * dh * 10.0 * ew_rate, 0)
            days = dh / max(tsf.raise_rate_m_day, 0.1)
            new_fb = tsf.freeboard_m + dh
            summary = f"+{dh:g} m ({days:.1f} sim d) · New FB {new_fb:.1f} m · CAPEX ${capex:,.0f}"
            return {
                "ok": True,
                "kind": k,
                "new_freeboard_m": round(new_fb, 2),
                "days": round(days, 1),
                "capex_usd": capex,
                "summary": summary,
                "message": summary,
            }

        if k in ("plant_expansion", "plant_expand"):
            if not world.layout.plants:
                return {"ok": False, "message": "No processing plant built yet. Build a processing plant first."}
            plant = world.layout.plants.get(int(target_id))
            if plant is None:
                return {"ok": False, "message": f"Unknown plant {target_id}."}
            delta = float(add_tpd)
            if not math.isfinite(delta) or delta <= 0.0 or delta > 20000.0:
                return {"ok": False, "message": "Plant expansion must be between 1 and 20,000 t/day."}
            from .plant import estimate_plant_capex_usd
            capex = round(estimate_plant_capex_usd(world.cfg, plant.route, delta), 0)
            new_tpd = plant.throughput_tpd + delta
            summary = f"+{delta:,.0f} t/d ({plant.throughput_tpd:,.0f} → {new_tpd:,.0f} t/d) · CAPEX ${capex:,.0f}"
            return {
                "ok": True,
                "kind": "plant_expansion",
                "add_tpd": round(delta, 1),
                "new_throughput_tpd": round(new_tpd, 1),
                "capex_usd": capex,
                "summary": summary,
                "message": summary,
            }

        return {"ok": False, "message": f"Unknown preview kind {kind!r}."}


def modify_pit(
    world: World,
    pit_id: int | None = None,
    depth_m: float | None = None,
    batter_angle_deg: float | None = None,
    berm_width_m: float | None = None,
) -> dict:
    """Phase 11.2: Deepen target depth or redesign batter/berm slope angles for remaining unexcavated benches."""
    with world.lock:
        try:
            pid = _resolve_pit_id(world, pit_id)
            pit = world.layout.pits[pid]
            res = pit.redesign(
                depth_m=None if depth_m is None else _to_float(depth_m, "depth_m"),
                batter_angle_deg=None if batter_angle_deg is None else _to_float(batter_angle_deg, "batter_angle_deg"),
                berm_width_m=None if berm_width_m is None else _to_float(berm_width_m, "berm_width_m"),
            )
            world.sim.notify_pit_changed()
            world.sim.expansion_actions_count += 1
            gt = world.sim.pit_geotech(pit)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
    delta = res["delta_volume_m3"]
    sign = "+" if delta >= 0 else ""
    fos = gt.get("wall_fos") if gt else None
    fos_txt = f", Wall FoS {fos:.2f} ({str(gt.get('stability_status', '')).upper()})" if fos is not None else ""
    return {
        "ok": True,
        "message": (
            f"Pit {pid} redesigned (simulated excavation — no instant cut): depth {res['depth_m']:g} m "
            f"({res['n_benches']} benches), batter {res['batter_angle_deg']:g} deg, berm {res['berm_width_m']:g} m "
            f"({sign}{delta:,.0f} bank m3 design volume{fos_txt})."
        ),
        "pit_id": pid,
        **res,
        "wall_fos": fos,
    }


def set_water_setpoint(
    world: World,
    target_type: str = "pond",
    target_id: int = 1,
    target_depth_m: float | None = None,
    target_freeboard_m: float | None = None,
    clear: bool = False,
) -> dict:
    """Phase 11.1: Set or clear an active water-level / freeboard setpoint on a Water Pond or TSF (simulated pumping)."""
    kind = str(target_type or "pond").strip().lower()
    try:
        tid = _to_int(target_id, "target_id")
    except ValueError as e:
        return {"ok": False, "message": str(e)}

    with world.lock:
        if kind in ("pond", "water_pond"):
            wp = world.layout.water_ponds.get(tid)
            if wp is None:
                return {"ok": False, "message": f"Unknown water pond id {tid}."}
            if clear:
                wp.target_depth_m = None
                wp.setpoint_status = "none"
                return {"ok": True, "message": f"Cleared water-level setpoint on {wp.label} {tid}."}
            if target_depth_m is None:
                return {"ok": False, "message": "Provide target_depth_m (or clear=true)."}
            try:
                td = _to_float(target_depth_m, "target_depth_m")
            except ValueError as e:
                return {"ok": False, "message": str(e)}
            max_op = max(0.0, wp.depth_m - wp.min_freeboard_m)
            if not (0.0 <= td <= max_op + EPS):
                return {"ok": False, "message": f"target_depth_m must be between 0 and {max_op:.2f} m."}
            wp.target_depth_m = td
            wp.setpoint_status = "holding" if wp.water_depth_m <= td + 0.01 else "pumping"
            world.sim.expansion_actions_count += 1
            return {
                "ok": True,
                "message": (
                    f"{wp.label} {tid} setpoint set to {td:.2f} m depth (current {wp.water_depth_m:.2f} m) — "
                    f"connected pumps will draw down water in simulated time."
                ),
                "target_type": "pond",
                "target_id": tid,
                "target_depth_m": td,
            }
        if kind == "tsf":
            tsf = world.layout.tsfs.get(tid)
            if tsf is None:
                return {"ok": False, "message": f"Unknown TSF id {tid}."}
            if clear:
                tsf.target_freeboard_m = None
                tsf.setpoint_status = "none"
                return {"ok": True, "message": f"Cleared freeboard setpoint on TSF {tid}."}
            if target_freeboard_m is None:
                return {"ok": False, "message": "Provide target_freeboard_m (or clear=true)."}
            try:
                tfb = _to_float(target_freeboard_m, "target_freeboard_m")
            except ValueError as e:
                return {"ok": False, "message": str(e)}
            if not (0.5 <= tfb <= tsf.dam_height_m):
                return {"ok": False, "message": f"target_freeboard_m must be between 0.5 and {tsf.dam_height_m:g} m."}
            tsf.target_freeboard_m = tfb
            tsf.setpoint_status = "holding" if tsf.freeboard_m >= tfb - 0.01 else "pumping"
            world.sim.expansion_actions_count += 1
            return {
                "ok": True,
                "message": (
                    f"TSF {tid} freeboard setpoint set to {tfb:.2f} m (current {tsf.freeboard_m:.2f} m) — "
                    f"connected pumps will draw down supernatant water in simulated time."
                ),
                "target_type": "tsf",
                "target_id": tid,
                "target_freeboard_m": tfb,
            }
        return {"ok": False, "message": "target_type must be 'pond' or 'tsf'."}


def raise_tsf_dam(
    world: World,
    tsf_id: int | None = None,
    raise_m: float = 3.0,
    staged: bool = False,
) -> dict:
    """Phase 11.3: Stage an engineered TSF perimeter embankment crest raise (+1..+15 m) with CAPEX.

    When ``staged=True``, schedules progressive earthworks construction at 1.5 m/day over simulated time.
    """
    try:
        dh = _to_float(raise_m, "raise_m")
    except ValueError as e:
        return {"ok": False, "message": str(e)}
    with world.lock:
        if not world.layout.tsfs:
            return {"ok": False, "message": "No TSF exists yet."}
        tid = min(world.layout.tsfs) if tsf_id is None else int(tsf_id)
        tsf = world.layout.tsfs.get(tid)
        if tsf is None:
            return {"ok": False, "message": f"Unknown TSF id {tid}."}
        try:
            target_h = tsf.raise_embankment(dh, staged=bool(staged))
        except ValueError as e:
            return {"ok": False, "message": str(e)}
        perim_m = 2.0 * (tsf.rect[2] + tsf.rect[3])
        ew_rate = float(world.cfg.get("economics", {}).get("earthworks_capex_usd_m3", 4.50))
        # Embankment crest raise volume ~ perimeter * raise_m * 10 m average berm cross-section
        capex_usd = round(perim_m * dh * 10.0 * ew_rate, 2)
        world.sim.earthworks_capex_usd += capex_usd
        world.sim.expansion_actions_count += 1
        world.sim.record_cashflow_point(force=True)
        fb = tsf.freeboard_m
        cur_h = tsf.dam_height_m
    if staged:
        days_est = dh / max(tsf.raise_rate_m_day, 0.1)
        msg = (
            f"Scheduled staged +{dh:g} m TSF {tid} embankment raise (target {target_h:.1f} m over ~{days_est:.1f} sim days, "
            f"CAPEX ${capex_usd:,.0f}) — watch crest lift rise progressively in simulated time."
        )
    else:
        msg = (
            f"TSF {tid} embankment raised +{dh:g} m to {cur_h:.1f} m crest height "
            f"(new freeboard {fb:.2f} m, CAPEX ${capex_usd:,.0f})."
        )
    return {
        "ok": True,
        "message": msg,
        "tsf_id": tid,
        "dam_height_m": round(cur_h, 2),
        "target_dam_height_m": round(target_h, 2),
        "staged": bool(staged),
        "freeboard_m": round(fb, 2),
        "capex_usd": capex_usd,
    }


def expand_dump_capacity(world: World, dump_id: int, extra_lifts: int = 1) -> dict:
    """Phase 11.3: Expand a Waste Dump, Ore Stockpile, or PAF Dump lift limit (+1..3 lifts) with CAPEX."""
    try:
        did = _to_int(dump_id, "dump_id")
        add = _to_int(extra_lifts, "extra_lifts")
    except ValueError as e:
        return {"ok": False, "message": str(e)}
    with world.lock:
        dump = world.layout.dumps.get(did)
        if dump is None:
            return {"ok": False, "message": f"Unknown dump/stockpile id {did}."}
        if dump.kind == "topsoil":
            return {"ok": False, "message": "Topsoil piles are limited to shallow low-compaction lifts; build another topsoil pad instead."}
        try:
            res = dump.expand_lifts(add)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
        capex_usd = round(120000.0 * add, 2)
        world.sim.earthworks_capex_usd += capex_usd
        world.sim.expansion_actions_count += 1
        world.sim.record_cashflow_point(force=True)
        # Re-evaluate hysteresis halt immediately if new capacity drops fill below resume threshold
        world.sim._pad_is_halted(did, dump)
        new_pct = round(min(100.0, dump.fill_pct * 100.0), 1)
    label = "Ore Stockpile" if dump.kind == "ore" else ("PAF Dump" if dump.waste_class == "paf" else "Waste Dump")
    return {
        "ok": True,
        "message": (
            f"{label} {did} expanded +{add} lift to {res['max_lifts']} lifts "
            f"(+{res['added_capacity_m3']:,.0f} loose m3 capacity, fill now {new_pct:.1f}%, CAPEX ${capex_usd:,.0f})."
        ),
        "dump_id": did,
        **res,
        "fill_pct": new_pct,
        "capex_usd": capex_usd,
    }


def toggle_pump(
    world: World,
    pump_id: int,
    active: bool | None = None,
    capacity_m3_day: float | None = None,
) -> dict:
    """Phase 11: Switch a Pump Station ON/OFF or update its rated pumping rate (m3/day)."""
    try:
        pid = _to_int(pump_id, "pump_id")
    except ValueError as e:
        return {"ok": False, "message": str(e)}
    with world.lock:
        pm = world.layout.pumps.get(pid)
        if pm is None:
            return {"ok": False, "message": f"Unknown pump station id {pid}."}
        if active is not None:
            pm["active"] = bool(active)
        if capacity_m3_day is not None:
            try:
                cap = _to_float(capacity_m3_day, "capacity_m3_day")
            except ValueError as e:
                return {"ok": False, "message": str(e)}
            if not (100.0 <= cap <= 50000.0):
                return {"ok": False, "message": "Pump capacity must be between 100 and 50,000 m3/day."}
            pm["capacity_m3_day"] = round(cap, 1)
        st_txt = "ON" if pm.get("active", True) else "OFF"
        rate = float(pm.get("capacity_m3_day", 3000.0))
    return {
        "ok": True,
        "message": f"Pump Station {pid} set to {st_txt} ({rate:,.0f} m3/day).",
        "pump_id": pid,
        "active": bool(pm.get("active", True)),
        "capacity_m3_day": rate,
    }


def load_scenario(world: World, scenario_id: str) -> dict:
    """Load one of the 3 real-world commodity starter scenarios (gold_heap_leach, copper_flotation, iron_beneficiation)."""
    from .scenarios import load_starter_scenario
    return load_starter_scenario(world, scenario_id)


def rehabilitate_dump(world: World, dump_id: int, fraction: float = 1.0) -> dict:
    """Phase 13C: Progressively rehabilitate a Waste or PAF Dump by re-spreading organic topsoil and revegetating."""
    try:
        did = _to_int(dump_id, "dump_id")
        frac = _to_float(fraction, "fraction")
    except ValueError as e:
        return {"ok": False, "message": str(e)}
    with world.lock:
        try:
            res = world.sim.rehabilitate_dump(did, fraction=frac)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
    return {
        "ok": True,
        "message": (
            f"Rehabilitated Dump {did} to {res['rehab_frac'] * 100:.0f}% ({res['rehab_area_m2']:,.0f} m2, "
            f"topsoil re-spread {res['topsoil_used_t']:,.0f} t, cost ${res['rehab_cost_usd']:,.0f}; "
            f"site closure bond reduced to ${res['closure_bond_usd']:,.0f})."
        ),
        **res,
    }


def set_shift_availability(world: World, availability: float = 0.85) -> dict:
    """Phase 13C: Set equipment shift availability factor (0.50-1.00; e.g. 0.85 for two 12h shifts)."""
    try:
        val = _to_float(availability, "availability")
    except ValueError as e:
        return {"ok": False, "message": str(e)}
    with world.lock:
        try:
            applied = world.sim.set_shift_availability(val)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
    return {
        "ok": True,
        "message": f"Equipment shift availability set to {applied * 100:.0f}% ({'24/7 continuous' if applied >= 0.99 else 'shift-adjusted'}).",
        "availability_factor": round(applied, 2),
    }


def set_blueprint_mode(world: World, enabled: bool = True) -> dict:
    """Phase 14: Toggle 2D Blueprint Planning Mode (facilities placed as planned until approved)."""
    with world.lock:
        world.sim.blueprint.mode = bool(enabled)
        snap = world.sim.blueprint.snapshot()
    state_lbl = "ON (2D Blueprint Planning — builds stage as planned footprints)" if snap["mode"] else "OFF (3D Operations View)"
    return {
        "ok": True,
        "mode": snap["mode"],
        "blueprint": snap,
        "message": f"Blueprint Mode {state_lbl}. {snap['unapproved_tasks']} planned item(s) awaiting approval.",
    }


def blueprint_summary(world: World) -> dict:
    """Phase 14: Return current 2D Blueprint & Staged Construction schedule, progress, and CAPEX."""
    with world.lock:
        snap = world.sim.blueprint.snapshot()
    return {
        "ok": True,
        "blueprint": snap,
        "message": (
            f"Blueprint ({'2D ON' if snap['mode'] else '3D'}): {snap['built_tasks']}/{snap['total_tasks']} built, "
            f"{snap['unapproved_tasks']} awaiting approval, est. CAPEX ${snap['total_capex_usd']:,.0f}, "
            f"{snap['remaining_hours']:.1f} h remaining."
        ),
    }


def approve_blueprint(world: World, start_sim: bool = True) -> dict:
    """Phase 14: Lock planned blueprint, auto-insert Stage 1 Early Works, and launch staged construction."""
    with world.lock:
        bp = world.sim.blueprint
        t = world.sim.terrain
        pit_rect = next(iter(world.layout.pits.values())).rect if world.layout.pits else None
        approved_n = bp.approve_all(t.nx, t.ny, t.cell, pit_rect=pit_rect)
        bp.mode = False
        if bp.has_pending_approved():
            world.sim.ensure_construction_process()
            if start_sim:
                world.running = True
        snap = bp.snapshot()
    return {
        "ok": True,
        "approved_count": approved_n,
        "blueprint": snap,
        "message": (
            f"Blueprint approved ({approved_n} task(s) scheduled, {snap['total_tasks']} total, "
            f"est. {snap['remaining_hours']:.1f} h / ${snap['total_capex_usd']:,.0f} CAPEX). "
            "Staged construction launched in dependency order (Early Works -> Roads/Pipes -> Pads -> Facilities)."
        ),
    }


def remove_blueprint_task(
    world: World,
    task_id: int | None = None,
    facility_ref: str | None = None,
) -> dict:
    """Undo/remove an unapproved 'planned' Blueprint item or expansion draft (never deletes built works)."""
    with world.lock:
        bp = world.sim.blueprint
        removed = bp.remove_unapproved_task(task_id=task_id, facility_ref=facility_ref)
        if removed is None:
            return {
                "ok": False,
                "message": "No matching unapproved planned Blueprint task to remove (built or approved works cannot be undone).",
            }

        layout = world.layout
        sim = world.sim
        tid = removed.target_id
        if removed.stage != STAGE_EXPANSION and tid is not None:
            k = str(removed.kind).lower()
            if k == "pit":
                layout.pits.pop(tid, None)
                layout.loading_points.pop(tid, None)
                if sim.active_pit_id == tid:
                    sim.active_pit_id = None
                    sim.pit = None
                    sim.route = None
                    sim.route_ore = None
                    sim.route_paf = None
            elif k in ("dump", "stockpile", "paf_dump", "topsoil", "waste", "ore"):
                layout.dumps.pop(tid, None)
                layout.tip_points.pop(tid, None)
                if sim.active_dump_id == tid:
                    sim.active_dump_id = None
                    sim.dump = None
                    sim.route = None
                if sim.active_stockpile_id == tid:
                    sim.active_stockpile_id = None
                    sim.stockpile = None
                    sim.route_ore = None
                if sim.active_paf_dump_id == tid:
                    sim.active_paf_dump_id = None
                    sim.paf_dump = None
                    sim.route_paf = None
            elif k == "plant":
                layout.plants.pop(tid, None)
            elif k == "tsf":
                layout.tsfs.pop(tid, None)
            elif k == "road":
                layout.roads.remove_road(tid)
                bounds = _map_bounds(world)
                max_dist = _access_m(world)
                offset = _loading_offset_m(world)
                for pid, pit in layout.pits.items():
                    lp = _access_point_for_rect(layout.roads, pit.rect, max_dist, offset, bounds)
                    if lp is None:
                        layout.loading_points.pop(pid, None)
                    else:
                        layout.loading_points[pid] = lp
                for did, dmp in layout.dumps.items():
                    tp = _access_point_for_rect(layout.roads, dmp.rect, max_dist, offset, bounds)
                    if tp is None:
                        layout.tip_points.pop(did, None)
                    else:
                        layout.tip_points[did] = tp
            elif k == "conveyor":
                layout.conveyors.pop(tid, None)
            elif k == "pipeline":
                layout.pipelines.pop(tid, None)
            elif k in ("water_pond", "contact_pond", "sediment_pond", "evap_pond"):
                layout.water_ponds.pop(tid, None)
            elif k == "channel":
                layout.channels.pop(tid, None)
            elif k == "water_pipe":
                layout.water_pipes.pop(tid, None)
            elif k == "pump":
                layout.pumps.pop(tid, None)

            # Cascade-remove any unapproved Stage 5 expansion drafts targeting this removed facility
            exp_kinds_by_parent = {
                "pit": {"pit_pushback", "pit_redesign"},
                "dump": {"dump_extension", "dump_lift"},
                "stockpile": {"dump_extension", "dump_lift"},
                "paf_dump": {"dump_extension", "dump_lift"},
                "topsoil": {"dump_extension", "dump_lift"},
                "waste": {"dump_extension", "dump_lift"},
                "ore": {"dump_extension", "dump_lift"},
                "tsf": {"tsf_raise"},
                "plant": {"plant_expansion"},
                "road": {"road_reroute"},
                "water_pipe": {"pipe_reroute"},
            }.get(k, set())
            if exp_kinds_by_parent:
                orphan_ids = [
                    t.id for t in bp.tasks
                    if t.stage == STAGE_EXPANSION and not t.approved and t.status == "planned"
                    and t.target_id == tid and str(t.kind).lower() in exp_kinds_by_parent
                ]
                for oid in orphan_ids:
                    bp.remove_unapproved_task(task_id=oid)

        sim.record_cashflow_point(force=True)
        snap = bp.snapshot()

    return {
        "ok": True,
        "removed_task": removed.to_dict(),
        "blueprint": snap,
        "message": f"Removed planned Blueprint item: {removed.label}. {snap['unapproved_tasks']} planned item(s) remaining.",
    }


def draft_blueprint_expansion(
    world: World,
    kind: str,
    target_id: int = 1,
    depth_m: float | None = None,
    batter_angle_deg: float | None = None,
    berm_width_m: float | None = None,
    direction: str = "north",
    expand_m: float = 20.0,
    extra_lifts: int = 1,
    raise_m: float = 3.0,
    add_tpd: float = 2000.0,
    approve_now: bool = False,
) -> dict:
    """Phase 14: Draft a mid-run mine expansion into the Blueprint queue (with cost/schedule preview)."""
    k_in = str(kind or "").strip().lower()
    prev_kind = (
        "dump_footprint" if k_in == "dump_extension"
        else ("dump_capacity" if k_in == "dump_lift" else ("plant_expansion" if k_in == "plant_expand" else k_in))
    )
    prev = preview_modification(
        world,
        kind=prev_kind,
        target_id=target_id,
        depth_m=depth_m,
        batter_angle_deg=batter_angle_deg,
        berm_width_m=berm_width_m,
        direction=direction,
        expand_m=expand_m,
        extra_lifts=extra_lifts,
        raise_m=raise_m,
        add_tpd=add_tpd,
    )
    if not prev.get("ok"):
        return prev

    task_kind = (
        "dump_extension" if prev_kind == "dump_footprint"
        else ("dump_lift" if prev_kind == "dump_capacity" else prev_kind)
    )
    capex = float(prev.get("capex_usd", 0.0) or 0.0)
    payload: dict = {}
    geom: dict = {}
    with world.lock:
        if task_kind == "pit_pushback":
            payload = {"direction": str(direction).lower(), "expand_m": float(expand_m)}
            pit = world.layout.pits.get(int(target_id))
            if pit is not None:
                _, strip = Pit.compute_lateral_rect(pit.rect, direction, expand_m)
                geom["rect"] = [round(v, 2) for v in strip]
            label = f"Pit {target_id} Phase 2 Pushback ({direction} +{expand_m:g} m)"
        elif task_kind == "pit_redesign":
            payload = {
                "depth_m": depth_m,
                "batter_angle_deg": batter_angle_deg,
                "berm_width_m": berm_width_m,
            }
            pit = world.layout.pits.get(int(target_id))
            if pit is not None:
                geom["rect"] = list(pit.rect)
            label = f"Pit {target_id} Slope/Depth Redesign"
        elif task_kind == "dump_extension":
            d = world.layout.dumps.get(int(target_id))
            payload = {
                "direction": str(direction).lower(),
                "expand_m": float(expand_m),
                "repriced_in_layout": bool(d is not None and d.waste_class == "paf"),
            }
            if d is not None:
                _, strip = Pit.compute_lateral_rect(d.rect, direction, expand_m)
                geom["rect"] = [round(v, 2) for v in strip]
            label = f"Pad {target_id} Footprint Extension ({direction} +{expand_m:g} m)"
        elif task_kind == "dump_lift":
            payload = {"extra_lifts": int(extra_lifts)}
            d = world.layout.dumps.get(int(target_id))
            if d is not None:
                geom["rect"] = list(d.rect)
            label = f"Pad {target_id} +{int(extra_lifts)} Lift Capacity"
        elif task_kind == "tsf_raise":
            payload = {"raise_m": float(raise_m)}
            tsf = world.layout.tsfs.get(int(target_id))
            if tsf is not None:
                geom["rect"] = list(tsf.rect)
            label = f"TSF {target_id} +{float(raise_m):g} m Embankment Raise"
        elif task_kind == "plant_expansion":
            delta = float(add_tpd)
            payload = {"add_tpd": delta, "repriced_in_layout": True}
            pl_obj = world.layout.plants.get(int(target_id))
            if pl_obj is not None:
                geom["rect"] = list(pl_obj.rect)
            label = f"Plant {target_id} Mill Expansion (+{delta:,.0f} t/d)"
        else:
            return {"ok": False, "message": f"Unsupported blueprint expansion kind: {kind!r}."}

        bp = world.sim.blueprint
        task = bp.add_task(
            task_kind,
            label,
            target_id=int(target_id),
            geometry=geom,
            capex_usd=capex,
            payload=payload,
            approved=bool(approve_now),
        )
        if approve_now:
            world.sim.ensure_construction_process()
        snap = bp.snapshot()

    status_txt = "approved & building progressively" if approve_now else "drafted in Blueprint (awaiting approval)"
    return {
        "ok": True,
        "task": task.to_dict(),
        "preview": prev,
        "blueprint": snap,
        "message": (
            f"Blueprint Expansion {status_txt}: {label} — {prev.get('summary', '')} "
            f"(build time {task.duration_s / 3600.0:.0f} h)."
        ),
    }


def reroute_haul_road(
    world: World,
    road_id: int,
    points: list[list[float]],
    staged_blueprint: bool = True,
) -> dict:
    """Phase 13D + Phase 14: Reroute an existing haul road (staged through Blueprint flow by default)."""
    if not isinstance(points, list) or len(points) < 2:
        return {"ok": False, "message": "Provide at least 2 [x, y] waypoints."}
    pts: list[tuple[float, float]] = []
    for p in points:
        if not isinstance(p, (list, tuple)) or len(p) < 2:
            return {"ok": False, "message": "Each waypoint must be a [x, y] pair."}
        try:
            x, y = float(p[0]), float(p[1])
        except (TypeError, ValueError):
            return {"ok": False, "message": "Waypoints must be numeric [x, y] pairs."}
        if not (math.isfinite(x) and math.isfinite(y)):
            return {"ok": False, "message": "Waypoints must be finite numbers."}
        pts.append((x, y))
    with world.lock:
        layout = world.layout
        rn = layout.roads
        rid = int(road_id)
        if rid not in rn.roads:
            return {"ok": False, "message": f"Unknown haul road {rid}."}
        bounds = _map_bounds(world)
        for x, y in pts:
            if not (0.0 <= x <= bounds[0] and 0.0 <= y <= bounds[1]):
                return {"ok": False, "message": f"Waypoint ({x:.1f}, {y:.1f}) is outside map bounds."}
        for pid, pit in layout.pits.items():
            for a, b in zip(pts, pts[1:]):
                if _segment_crosses_rect(a, b, pit.rect):
                    return {"ok": False, "message": f"Rerouted haul road crosses pit {pid} footprint."}

        old_nids = rn.roads[rid]
        old_len = sum(
            math.hypot(rn.nodes[b][0] - rn.nodes[a][0], rn.nodes[b][1] - rn.nodes[a][1])
            for a, b in zip(old_nids, old_nids[1:])
            if a in rn.nodes and b in rn.nodes
        )
        new_len = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
        delta_len = max(0.0, new_len - old_len)
        capex_delta = estimate_road_capex_usd(world.cfg, delta_len)

        if staged_blueprint:
            task = world.sim.blueprint.add_task(
                "road_reroute",
                f"Reroute Haul Road {rid} ({new_len:.0f} m)",
                target_id=rid,
                geometry={"points": [[round(x, 2), round(y, 2)] for x, y in pts]},
                capex_usd=capex_delta,
                length_m=new_len,
                payload={"points": [[round(x, 2), round(y, 2)] for x, y in pts]},
                approved=False,
            )
            return {
                "ok": True,
                "staged": True,
                "road_id": rid,
                "length_m": round(new_len, 1),
                "capex_delta_usd": round(capex_delta, 2),
                "task": task.to_dict(),
                "blueprint": world.sim.blueprint.snapshot(),
                "message": (
                    f"Haul Road {rid} reroute drafted in Blueprint ({new_len:.0f} m, CAPEX delta ${capex_delta:,.0f}, "
                    f"build time {task.duration_s / 3600.0:.0f} h — approve to build)."
                ),
            }

        # Direct immediate reroute (only when staged_blueprint=False)
        other_polylines = [
            (other_id, [rn.nodes[n] for n in nids if n in rn.nodes])
            for other_id, nids in sorted(rn.roads.items())
            if other_id != rid
        ]
        from .roads import RoadNetwork
        new_rn = RoadNetwork(snap_m=rn.snap_m)
        for _, poly in other_polylines:
            if len(poly) >= 2:
                new_rn.add_road(poly)
        new_rid = new_rn.add_road(pts)
        layout.roads = new_rn
        _refresh_access_points(world)
        new_route = world.sim._resolve_route()
        if new_route is not None:
            world.sim.route = new_route
        world.sim.record_cashflow_point(force=True)
        gm = world.sim.route_grade_metrics()
    return {
        "ok": True,
        "staged": False,
        "road_id": new_rid,
        "length_m": round(new_len, 1),
        "capex_delta_usd": round(capex_delta, 2),
        **gm,
        "message": (
            f"Rerouted haul road {rid} -> {new_rid} ({new_len:.0f} m, max grade {gm['max_route_grade_pct']:.1f}%, "
            f"CAPEX delta ${capex_delta:,.0f})."
        ),
    }


def reroute_water_pipe(
    world: World,
    pipe_id: int,
    points: list[list[float]],
    staged_blueprint: bool = True,
) -> dict:
    """Phase 13D + Phase 14: Reroute an existing water transfer pipe (staged through Blueprint flow by default)."""
    if not isinstance(points, list) or len(points) < 2:
        return {"ok": False, "message": "Provide at least 2 [x, y] waypoints."}
    pts: list[list[float]] = []
    for p in points:
        if not isinstance(p, (list, tuple)) or len(p) < 2:
            return {"ok": False, "message": "Each waypoint must be a [x, y] pair."}
        try:
            x, y = float(p[0]), float(p[1])
        except (TypeError, ValueError):
            return {"ok": False, "message": "Waypoints must be numeric [x, y] pairs."}
        if not (math.isfinite(x) and math.isfinite(y)):
            return {"ok": False, "message": "Waypoints must be finite numbers."}
        pts.append([round(x, 2), round(y, 2)])
    with world.lock:
        bounds = _map_bounds(world)
        for x, y in pts:
            if not (0.0 <= x <= bounds[0] and 0.0 <= y <= bounds[1]):
                return {"ok": False, "message": f"Waypoint ({x:.1f}, {y:.1f}) is outside map bounds."}
        wp = world.layout.water_pipes.get(int(pipe_id))
        if wp is None:
            return {"ok": False, "message": f"Unknown water pipe {pipe_id}."}
        old_len = float(wp.get("length_m", 0.0))
        new_len = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
        delta_len = max(0.0, new_len - old_len)
        capex_delta = estimate_water_pipe_capex_usd(world.cfg, delta_len)

        if staged_blueprint:
            task = world.sim.blueprint.add_task(
                "pipe_reroute",
                f"Reroute Water Pipe {pipe_id} ({new_len:.0f} m)",
                target_id=int(pipe_id),
                geometry={"points": pts},
                capex_usd=capex_delta,
                length_m=new_len,
                payload={"points": pts},
                approved=False,
            )
            return {
                "ok": True,
                "staged": True,
                "pipe_id": int(pipe_id),
                "length_m": round(new_len, 1),
                "capex_delta_usd": round(capex_delta, 2),
                "task": task.to_dict(),
                "blueprint": world.sim.blueprint.snapshot(),
                "message": (
                    f"Water Pipe {pipe_id} reroute drafted in Blueprint ({new_len:.0f} m, CAPEX delta ${capex_delta:,.0f}, "
                    f"build time {task.duration_s / 3600.0:.0f} h — approve to build)."
                ),
            }

        wp["points"] = pts
        wp["length_m"] = round(new_len, 1)
        world.sim.record_cashflow_point(force=True)
    return {
        "ok": True,
        "staged": False,
        "pipe_id": int(pipe_id),
        "length_m": round(new_len, 1),
        "capex_delta_usd": round(capex_delta, 2),
        "message": f"Rerouted water pipe {pipe_id} ({new_len:.0f} m, CAPEX delta ${capex_delta:,.0f}).",
    }


def list_campaign_missions(world: World) -> dict:
    """Phase 15: List all 4 student campaign missions with unlock status, goals, and best star scores."""
    from .missions import list_missions_status
    with world.lock:
        active_id = getattr(world.sim, "active_mission_id", None)
    missions = list_missions_status(active_mission_id=active_id)
    summary = "; ".join(
        f"M{m['number']} {m['title']} ({'ACTIVE' if m['active'] else ('UNLOCKED' if m['unlocked'] else 'LOCKED')}, {m['best_stars']}/3*)"
        for m in missions
    )
    return {"ok": True, "missions": missions, "active_mission_id": active_id, "message": f"Campaign Missions: {summary}"}


def start_campaign_mission(world: World, mission_id: str, force_unlock: bool = False) -> dict:
    """Phase 15: Launch a student campaign mission with its seeded geology, climate, budget, and Blueprint Mode."""
    from .geology import DEPOSIT_PRESETS, decode_seed_code
    from .missions import MISSIONS_BY_ID, load_campaign_progress

    mid = str(mission_id or "").strip().lower()
    m = MISSIONS_BY_ID.get(mid)
    if m is None:
        return {"ok": False, "message": f"Unknown mission {mission_id!r}. Choose from: {', '.join(MISSIONS_BY_ID)}"}
    prog = load_campaign_progress()
    if not force_unlock and mid not in set(prog.get("unlocked") or []):
        return {"ok": False, "message": f"Mission {m.number} ({m.title}) is locked. Complete the previous mission first!"}

    parsed = decode_seed_code(m.seed_code)
    preset = DEPOSIT_PRESETS[parsed["deposit"]]
    world.reset({
        "scenario": {"start": "bare"},
        "geology": {
            "deposit": parsed["deposit"],
            "difficulty": parsed["difficulty"],
            "seed": parsed["seed"],
            "cutoff_grade_gt": float(preset["default_cutoff"]),
        },
        "plant": {"route": str(preset["default_route"])},
        "economics": {"investor_budget_usd": float(m.budget_usd)},
    })
    with world.lock:
        world.sim.set_climate_profile(m.climate_profile)
        world.sim.zero_discharge = True
        world.sim.blueprint.mode = bool(m.blueprint_start)
        world.sim.active_mission_id = m.id
        world.sim.active_scenario = f"mission:{m.id}"
        world.sim.record_cashflow_point(force=True)
    return {
        "ok": True,
        "reset": True,
        "mission_id": m.id,
        "number": m.number,
        "title": m.title,
        "seed_code": m.seed_code,
        "primary_goal": m.primary_goal_text,
        "student_tip": m.student_tip,
        "message": (
            f"Started Mission {m.number}: {m.title} ({m.seed_code}, {m.climate_profile}, "
            f"Budget ${m.budget_usd / 1e6:.0f}M, 2D Blueprint Mode ON). Goal: {m.primary_goal_text}"
        ),
    }


def evaluate_campaign_mission(world: World) -> dict:
    """Phase 15: Score the active campaign mission (3-star Cost/Time/Safety rubric) and unlock next mission on completion."""
    from .missions import evaluate_mission
    with world.lock:
        mid = getattr(world.sim, "active_mission_id", None)
        if not mid:
            return {"ok": False, "message": "No active campaign mission. Start one with start_campaign_mission."}
        st = world.sim.stats()
    return evaluate_mission(mid, st, persist=True)


def set_geology_seed(
    world: World,
    seed: int | None = None,
    difficulty: str | None = None,
    deposit: str | None = None,
    seed_code: str | None = None,
) -> dict:
    """Phase 15a: Reset the 3D orebody using a reproducible seed, difficulty ('easy'|'standard'|'hard'), or shareable seed_code."""
    from .geology import DEPOSIT_PRESETS, decode_seed_code, encode_seed_code

    cur_geo = world.cfg.get("geology", {})
    dep = str(deposit or cur_geo.get("deposit", "gold")).strip().lower()
    diff = str(difficulty or cur_geo.get("difficulty", "standard")).strip().lower()
    sd = int(cur_geo.get("seed", 42)) if seed is None else int(seed)

    if seed_code:
        try:
            parsed = decode_seed_code(seed_code)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
        dep = parsed["deposit"]
        diff = parsed["difficulty"]
        sd = parsed["seed"]

    try:
        code = encode_seed_code(dep, diff, sd)
    except ValueError as e:
        return {"ok": False, "message": str(e)}

    preset = DEPOSIT_PRESETS[dep]
    world.reset({
        "geology": {
            "deposit": dep,
            "difficulty": diff,
            "seed": sd,
            "cutoff_grade_gt": float(preset["default_cutoff"]),
        },
        "plant": {"route": str(preset["default_route"])},
    })
    bm = world.sim.block_model
    return {
        "ok": True,
        "reset": True,
        "seed": bm.seed,
        "difficulty": bm.difficulty,
        "deposit": bm.deposit,
        "seed_code": bm.seed_code,
        "zones": len(bm.zones),
        "message": (
            f"Generated {bm.preset['label']} orebody ({bm.difficulty} difficulty, seed code {code}, "
            f"{len(bm.zones)} mineralized zone(s)). Drill exploration holes to discover it!"
        ),
    }


def review_blueprint(world: World) -> dict:
    """Phase 17: Friendly AI Blueprint Mentor deterministic engineering review with student WHY & one-tap fixes."""
    from .mentor import review_mine_blueprint
    return review_mine_blueprint(world)


def _compute_blueprint_plan_metrics(world: World, label: str = "Current Plan") -> dict:
    """Compute side-by-side Blueprint Plan KPIs (CAPEX, build hours, strip ratio, Mentor grade/score)."""
    from .mentor import review_mine_blueprint
    mentor = review_mine_blueprint(world)
    with world.lock:
        sim = world.sim
        bp = sim.blueprint.snapshot()
        layout = world.layout
        bm = sim.block_model
        cutoff = float(sim.cutoff_grade_gt)
        ore_cells = 0
        waste_cells = 0
        for pit in layout.pits.values():
            px, py, pw, pl = pit.rect
            step = max(5.0, min(pw, pl) / 8.0)
            z_top = float(sim.terrain.height_at(px + pw * 0.5, py + pl * 0.5))
            n_z = max(1, int(round(pit.depth / 5.0)))
            x = px + step * 0.5
            while x < px + pw:
                y = py + step * 0.5
                while y < py + pl:
                    for kz in range(n_z):
                        z = z_top - (kz + 0.5) * 5.0
                        g_map = bm.element_grades_at(x, y, z)
                        g = g_map["Cu"] if bm.deposit == "copper" else (g_map["Fe"] if bm.deposit == "iron" else g_map["Au"])
                        if g >= cutoff:
                            ore_cells += 1
                        else:
                            waste_cells += 1
                    y += step
                x += step
        strip_ratio = round(waste_cells / max(1, ore_cells), 2) if (ore_cells + waste_cells) > 0 else None
        return {
            "name": str(label),
            "total_tasks": int(bp["total_tasks"]),
            "unapproved_tasks": int(bp["unapproved_tasks"]),
            "total_capex_usd": round(float(bp["total_capex_usd"]), 2),
            "remaining_hours": round(float(bp["remaining_hours"]), 1),
            "est_strip_ratio": strip_ratio,
            "mentor_grade": str(mentor.get("grade", "A")),
            "mentor_score": int(mentor.get("score", 100)),
            "findings_count": len(mentor.get("findings", [])),
            "facilities": {
                "pits": len(layout.pits),
                "dumps": len(layout.dumps),
                "plants": len(layout.plants),
                "tsfs": len(layout.tsfs),
                "ponds": len(layout.water_ponds),
                "roads": len(layout.roads.roads),
            },
        }


def snapshot_blueprint_plan(world: World, name: str = "Plan A") -> dict:
    """V61: Snapshot the current Blueprint draft as Plan A for side-by-side comparison."""
    snap = _compute_blueprint_plan_metrics(world, label=str(name or "Plan A").strip()[:40] or "Plan A")
    with world.lock:
        world.sim.blueprint.saved_plan_a = snap
    return {
        "ok": True,
        "plan_a": snap,
        "message": (
            f"Saved {snap['name']}: Est. CAPEX ${snap['total_capex_usd']:,.0f}, "
            f"{snap['remaining_hours']:.1f} h build, Mentor {snap['mentor_grade']} ({snap['mentor_score']}/100)."
        ),
    }


def compare_blueprint_plans(world: World) -> dict:
    """V61: Compare saved Plan A against the current Blueprint draft (Plan B)."""
    plan_b = _compute_blueprint_plan_metrics(world, label="Plan B (Current)")
    with world.lock:
        plan_a = dict(world.sim.blueprint.saved_plan_a) if world.sim.blueprint.saved_plan_a else None
    if plan_a is None:
        return {
            "ok": True,
            "has_plan_a": False,
            "plan_a": None,
            "plan_b": plan_b,
            "deltas": None,
            "recommendation": "Click 'Save as Plan A' to snapshot your current Blueprint draft, then adjust your layout to compare Plan B side by side.",
            "message": "No Plan A saved yet — snapshot your current Blueprint draft first.",
        }
    capex_delta = round(float(plan_b["total_capex_usd"]) - float(plan_a["total_capex_usd"]), 2)
    hours_delta = round(float(plan_b["remaining_hours"]) - float(plan_a["remaining_hours"]), 1)
    score_delta = int(plan_b["mentor_score"]) - int(plan_a["mentor_score"])
    sr_a, sr_b = plan_a.get("est_strip_ratio"), plan_b.get("est_strip_ratio")
    sr_delta = round(float(sr_b) - float(sr_a), 2) if (sr_a is not None and sr_b is not None) else None

    if score_delta >= 5 and capex_delta <= 500_000:
        rec = f"Plan B improves Mentor score (+{score_delta} pts) with manageable CAPEX change (${capex_delta:+,.0f})."
    elif capex_delta < -100_000 and score_delta >= 0:
        rec = f"Plan B saves ${abs(capex_delta):,.0f} CAPEX while maintaining or improving Mentor score ({score_delta:+d} pts)."
    elif score_delta < -5:
        rec = f"Plan A scores higher with AI Mentor ({plan_a['mentor_score']} vs {plan_b['mentor_score']}); review findings before switching."
    elif capex_delta > 250_000 and score_delta <= 0:
        rec = f"Plan A is cheaper by ${capex_delta:,.0f} with equal or better Mentor grade ({plan_a['mentor_grade']})."
    else:
        rec = "Plan A and Plan B are closely matched — compare strip ratio, build hours, and haul distances."
    return {
        "ok": True,
        "has_plan_a": True,
        "plan_a": plan_a,
        "plan_b": plan_b,
        "deltas": {
            "capex_delta_usd": capex_delta,
            "hours_delta": hours_delta,
            "score_delta": score_delta,
            "strip_ratio_delta": sr_delta,
            "tasks_delta": int(plan_b["total_tasks"]) - int(plan_a["total_tasks"]),
        },
        "recommendation": rec,
        "message": f"Plan A vs Plan B: CAPEX {capex_delta:+,.0f}, Build {hours_delta:+.1f} h, Mentor {score_delta:+d} pts. {rec}",
    }


def set_dispatch_mode(world: World, mode: str) -> dict:
    """Phase 16b: Switch truck dispatch between 'fixed' assignment and 'queue_aware' dynamic dispatch."""
    m = str(mode or "").strip().lower()
    if m not in ("fixed", "queue_aware"):
        return {"ok": False, "message": "Dispatch mode must be 'fixed' or 'queue_aware'."}
    with world.lock:
        world.sim.dispatch_mode = m
        comp = world.sim.dispatch_comparison()
    return {
        "ok": True,
        "dispatch_mode": m,
        "comparison": comp,
        "message": comp["student_why"],
    }


def optimize_pit_and_cutoff(
    world: World,
    max_depth_m: float = 40.0,
    apply_cutoff: bool = False,
) -> dict:
    """Phase 16a: Compute 3D optimised pit shells (starter + ultimate) and Lane-style NPV cutoff grade curve."""
    from .optimize import optimize_cutoff_grade, optimize_pit_shell

    with world.lock:
        bm = world.sim.block_model
        terr = world.sim.terrain
        pit_res = optimize_pit_shell(
            bm, world.cfg, cutoff_gt=world.sim.cutoff_grade_gt, max_depth_m=float(max_depth_m), terrain=terr
        )
        ult = pit_res["ultimate_shell"]
        co_res = optimize_cutoff_grade(
            bm, world.cfg, pit_rect=tuple(ult["rect"]), depth_m=float(ult["depth_m"]), terrain=terr
        )
        world.sim.optimal_pit_shell = {
            "starter": pit_res["starter_shell"],
            "ultimate": ult,
            "optimal_cutoff": co_res["optimal_cutoff"],
            "optimal_npv_usd": co_res["optimal_npv_usd"],
            "unit": bm.unit,
        }
        applied_note = ""
        if apply_cutoff:
            world.sim.cutoff_grade_gt = float(co_res["optimal_cutoff"])
            applied_note = f" Applied optimal cutoff {co_res['optimal_cutoff']:.2f} {bm.unit}."
    return {
        "ok": True,
        "pit_optimization": pit_res,
        "cutoff_optimization": co_res,
        "message": f"{pit_res['student_why']} {co_res['student_why']}{applied_note}",
    }


def set_powder_factor(world: World, powder_factor_kg_t: float) -> dict:
    """Phase 16c: Adjust blasting powder factor (0.15-0.55 kg/t ANFO) to trade explosives cost for finer Kuz-Ram P80."""
    from .energy_blast import compute_kuz_ram
    pf = float(powder_factor_kg_t)
    if not (0.15 <= pf <= 0.55):
        return {"ok": False, "message": "Powder factor must be between 0.15 and 0.55 kg/t."}
    with world.lock:
        world.sim.powder_factor = pf
        kr = compute_kuz_ram(pf, density_t_m3=world.sim.density)
    return {
        "ok": True,
        **kr,
        "message": (
            f"Powder factor set to {pf:.2f} kg/t ANFO -> Kuz-Ram P80 = {kr['p80_mm']:.0f} mm "
            f"({kr['fragmentation_label']}, mill throughput {kr['mill_throughput_mult']:.2f}x, "
            f"energy {kr['mill_energy_mult']:.2f}x)."
        ),
    }


def closure_economics_summary(world: World) -> dict:
    """Phase 13C: Summarize progressive rehabilitation, closure bond liability, NPV (@8%), IRR & payback."""
    with world.lock:
        lc = world.sim.lifecycle_economics()
    irr_txt = f"{lc['irr_pct']:.1f}%" if lc["irr_pct"] is not None else "n/a"
    pb_txt = f"{lc['payback_days']:.0f} d" if lc["payback_days"] is not None else "n/a"
    return {
        "ok": True,
        "message": (
            f"Lifecycle Economics (r={lc['discount_rate_pct']:g}%): NPV ${lc['npv_usd']:,.0f} | IRR {irr_txt} | "
            f"Payback {pb_txt} | Rehab {lc['rehab_pct']:.1f}% ({lc['rehab_area_m2']:,.0f}/{lc['disturbed_area_m2']:,.0f} m2) | "
            f"Closure bond ${lc['closure_bond_usd']:,.0f}."
        ),
        **lc,
    }


def engineering_tutor(world: World, topic: str = "bottlenecks") -> dict:
    """Phase 11 Embedded AI Engineering Tutor: live telemetry diagnosis with Cause -> Effect -> Fix guidance."""
    t = str(topic or "bottlenecks").strip().lower()
    with world.lock:
        s = world.sim.stats()
        alerts = s.get("feedback_alerts") or []
        layout = world.layout
        lines: list[str] = []
        focus_target: str | None = None

        if t in ("bottlenecks", "why", "throttled", "status"):
            if alerts:
                top = alerts[0]
                lines.append(
                    f"Top active bottleneck [{top['severity'].upper()}]: {top['source']} -> {top['target']}."
                )
                lines.append(
                    f"Cause: {top.get('cause', top['message'])} -> Effect: {top.get('effect', 'reduced mine output')}."
                )
                lines.append(f"Engineering Fix: {top.get('fix', 'Inspect facility in Orbit mode to expand capacity.')}")
                if "Ore Stockpile" in top["source"]:
                    focus_target = "stockpile"
                elif "TSF" in top["source"]:
                    focus_target = "tsf:1"
                elif "Pit" in top["source"]:
                    focus_target = "pit:1"
                elif "Pond" in top["source"]:
                    focus_target = "pond"
            else:
                lines.append(
                    f"Mine is running cleanly with zero active halts/throttles (dug {s['tonnes_dug']:,.0f} t, "
                    f"productivity {s['productivity_tph']:,.0f} t/h, excavator util {s['excavator_utilisation']*100:.0f}%)."
                )
                lines.append(
                    f"Cash balance ${s['cash_balance_usd']:,.0f} | Operating CF ${s['net_cashflow_usd']:,.0f} | "
                    f"Mass & water balance errors: 0.0."
                )
        elif t in ("expansion", "expand", "pushback"):
            pit = next(iter(layout.pits.values()), None)
            sp = next((d for d in layout.dumps.values() if d.kind == "ore"), None)
            tsf = next(iter(layout.tsfs.values()), None)
            recs: list[str] = []
            if sp is not None and sp.fill_pct >= 0.75:
                recs.append(
                    f"Ore Stockpile is at {sp.fill_pct*100:.0f}% — click it to Expand Capacity (+1 lift) or expand the Processing Plant (+2k t/d)."
                )
                focus_target = "stockpile"
            if pit is not None:
                pct = (pit.removed_bank_m3 / pit.design_volume_m3 * 100.0) if pit.design_volume_m3 > EPS else 0.0
                recs.append(
                    f"Pit 1 is {pct:.0f}% mined ({pit.depth:g} m deep, {pit.n_benches} benches) — click Pit 1 to deepen target depth or flatten batter/berms for deeper ore benches."
                )
                if focus_target is None:
                    focus_target = "pit:1"
            if tsf is not None:
                recs.append(
                    f"TSF 1 freeboard is {tsf.freeboard_m:.1f} m — click TSF 1 to schedule a +3 m Dam Raise or set a target freeboard drawdown setpoint."
                )
            lines.append("Iterative Expansion Plan (Simulated Work — Zero Instant Teleports):")
            lines.extend(f"- {r}" for r in (recs or ["Build a Pit, Waste Dump, Ore Stockpile, Plant & TSF first, then click any built facility to modify it mid-run."]))
        elif t in ("water", "dewatering", "balance", "overflow", "pond", "storm", "tsf"):
            wb = world.sim.water_balance()
            eff_r, eff_e, storm_r = world.sim.effective_climate_rates()
            discharge = float(wb.get("river_discharge_m3", 0.0))
            rain_in = float(wb.get("rainfall_m3", 0.0))
            runoff_in = float(wb.get("runoff_in_m3", 0.0))
            gw_in = float(wb.get("groundwater_m3", 0.0))
            evap_out = float(wb.get("evaporation_m3", 0.0))
            reclaim_m3 = float(wb.get("reclaim_m3", 0.0))
            full_ponds = [
                (wpid, wp) for wpid, wp in sorted(layout.water_ponds.items())
                if wp.fill_pct >= 85.0 or wp.overflow_m3 > 1.0
            ]
            has_diversion = any(str(ch.get("kind", "")) == "diversion" for ch in layout.channels.values())

            if discharge > 0.1 or full_ponds:
                if full_ponds:
                    def _fmt_pond_diag(wpid, wp):
                        ov = (
                            f", overflowed {wp.overflow_m3:,.0f} m³ (+{wp.last_overflow_m3_day:,.0f} m³/d)"
                            if wp.overflow_m3 > 1.0 else ""
                        )
                        return (
                            f"{wp.label} {wpid} ({wp.fill_pct:.0f}% full, "
                            f"{wp.volume_m3:,.0f}/{wp.usable_capacity_m3:,.0f} m³, FB {wp.freeboard_m:.2f} m{ov})"
                        )
                    p_str = ", ".join(_fmt_pond_diag(wpid, wp) for wpid, wp in full_ponds)
                    lines.append(f"Pond Overflow / High-Level Diagnosis: {p_str}.")
                else:
                    lines.append(
                        f"Site Overflow / Discharge Diagnosis: {discharge:,.0f} m³ exceeded site pond/TSF storage."
                    )
                storm_note = f" (active storm +{storm_r:.0f} mm/d)" if storm_r > 0.1 else ""
                lines.append(
                    f"Why it happened: Rainfall ({rain_in:,.0f} m³) + contact runoff ({runoff_in:,.0f} m³) + "
                    f"pit groundwater ({gw_in:,.0f} m³) outpaced evaporation ({evap_out:,.0f} m³) and pond storage "
                    f"under {world.sim.climate_profile} climate ({eff_r:.1f} mm/d rain vs {eff_e:.1f} mm/d evap{storm_note})."
                )
                fix_bits = [
                    "add an Evaporation Pond (1.35x enhanced evap) connected by a Water Pipe + Pump",
                ]
                if not has_diversion:
                    fix_bits.append("draw a Diversion Channel uphill of disturbed pads (cuts contact runoff by 50%)")
                fix_bits.append("or click the pond to lower its target water-depth setpoint")
                lines.append("Engineering Fix: " + "; ".join(fix_bits) + ".")
            else:
                lines.append(
                    f"Zero-Discharge Water Balance ({'ON' if s['zero_discharge'] else 'OFF'}, {world.sim.climate_profile}): "
                    f"Pit sump {s['pit_water_m3']:,.0f} m³ ({s['pit_water_depth_m']:.2f} m), "
                    f"Water Ponds {s['water_ponds_m3']:,.0f} m³, TSF pond {s['tsf_pond_m3']:,.0f} m³ "
                    f"(freeboard {s['tsf_freeboard_m'] if s['tsf_freeboard_m'] is not None else 'n/a'} m)."
                )

            if float(s.get("pit_water_depth_m", 0.0)) >= 0.5:
                lines.append(
                    f"Pit Sump Watch: Sump depth is {s['pit_water_depth_m']:.2f} m (excavators flood-halt at 1.00 m); "
                    f"pit dewatering is {'ON' if s['dewatering_on'] else 'OFF — turn ON dewatering immediately'}."
                )
            low_tsfs = [
                (tid, tsf) for tid, tsf in sorted(layout.tsfs.items())
                if tsf.freeboard_m < tsf.min_freeboard_m + 1.0
            ]
            if low_tsfs:
                t_str = ", ".join(
                    f"TSF {tid} (FB {tsf.freeboard_m:.2f} m vs {tsf.min_freeboard_m:.1f} m min)"
                    for tid, tsf in low_tsfs
                )
                lines.append(
                    f"TSF Freeboard Watch: {t_str} — click TSF to draft a +3 m Dam Raise or pump excess decant water to an Evap Pond."
                )
            lines.append(
                f"Inflows {wb.get('inflows_m3', 0.0):,.0f} m³ | Outflows {wb.get('outflows_m3', 0.0):,.0f} m³ | "
                f"Reclaim {reclaim_m3:,.0f} m³ | Discharge {discharge:,.0f} m³ | "
                f"Water balance error: {s['water_balance_error_m3']:.3f} m³."
            )
            if full_ponds:
                focus_target = f"pond:{full_ponds[0][0]}"
            elif float(s.get("pit_water_depth_m", 0.0)) >= 0.5 and layout.pits:
                focus_target = "pit:1"
            elif low_tsfs:
                focus_target = f"tsf:{low_tsfs[0][0]}"
            else:
                focus_target = "pond" if layout.water_ponds else ("tsf:1" if layout.tsfs else "pit:1")
        else:  # geotech / safety
            fos = s.get("pit_wall_fos")
            slope = s.get("pit_overall_slope_deg")
            lines.append(
                f"Geotechnical Wall Stability: FoS {fos if fos is not None else 'n/a'} "
                f"({s.get('pit_wall_status', 'n/a')}), overall slope {slope if slope is not None else 'n/a'} deg, "
                f"pore pressure ru={s.get('pit_pore_pressure_ru', 0):.2f} (dewatering {'ON' if s['dewatering_on'] else 'OFF'})."
            )
            lines.append(
                "Tip: Keep Pit Dewatering ON to minimize pore pressure (ru), or click Pit 1 to flatten batter angle / widen catch berms on remaining benches."
            )
            focus_target = "pit:1" if layout.pits else None

    if focus_target:
        control_camera(world, target=focus_target, zoom="medium", inspect=True)
    return {"ok": True, "topic": t, "message": "\n".join(lines), "focus_target": focus_target}


def set_climate_profile(
    world: World,
    profile: str = "temperate_seasonal",
    monthly_rain_mm_day: list[float] | None = None,
    monthly_evap_mm_day: list[float] | None = None,
) -> dict:
    """Phase 13A: Set seasonal climate hydrology profile (steady, temperate_seasonal, monsoon_tropical, arid_desert, custom)."""
    with world.lock:
        try:
            res = world.sim.set_climate_profile(
                profile,
                monthly_rain_mm_day=monthly_rain_mm_day,
                monthly_evap_mm_day=monthly_evap_mm_day,
            )
        except ValueError as e:
            return {"ok": False, "message": str(e)}
    return {
        "ok": True,
        "message": (
            f"Climate regime set to {res['label']} "
            f"(effective today: {res['eff_rainfall_mm_day']:g} mm/d rain, {res['eff_evaporation_mm_day']:g} mm/d evap)."
        ),
        **res,
    }


def trigger_storm_event(
    world: World,
    depth_mm: float | None = None,
    duration_hours: float | None = None,
    label: str | None = None,
) -> dict:
    """Phase 13A: Trigger a 1-in-100-year design storm surge hydrograph across site pits, ponds, and TSF."""
    with world.lock:
        try:
            d_val = None if depth_mm is None else _to_float(depth_mm, "depth_mm")
            h_val = None if duration_hours is None else _to_float(duration_hours, "duration_hours")
            res = world.sim.trigger_storm_event(depth_mm=d_val, duration_hours=h_val, label=label)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
    return {
        "ok": True,
        "message": (
            f"Triggered {res['label']}: {res['depth_mm']:g} mm over {res['duration_hours']:g} h "
            f"(peak intensity {res['peak_mm_day']:g} mm/day). Monitor TSF freeboard and pond storage!"
        ),
        **res,
    }


def trigger_market_event(world: World, kind: str | None = None) -> dict:
    """Phase 18A: Trigger the next seeded (or specific) Living Mine News Ticker event."""
    with world.lock:
        try:
            ev = world.sim.trigger_market_event(kind=kind)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
        return {"ok": True, "event": ev, "message": f"Breaking News: {ev['headline']}"}


def respond_market_event(world: World, event_id: int | None = None, choice: str = "a") -> dict:
    """Phase 18A: Respond to a pending market or weather news event (Option A or B)."""
    with world.lock:
        try:
            ev = world.sim.respond_market_event(event_id=event_id, choice=choice)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
        return {"ok": True, "event": ev, "message": ev.get("resolution_note") or "Decision applied."}


def set_news_events(world: World, enabled: bool = True) -> dict:
    """Phase 18A: Enable or disable dynamic market & weather news events."""
    with world.lock:
        world.sim.events.enabled = bool(enabled)
        return {
            "ok": True,
            "enabled": world.sim.events.enabled,
            "message": f"Living Mine News Events {'ON' if world.sim.events.enabled else 'OFF'}.",
        }


# --- tool registry & JSON-schema specs for the Anthropic agent (Task 5) -----
TOOLS: dict[str, Callable] = {
    "restart_simulation": restart_simulation,
    "reset_mine": reset_mine,
    "propose_pit": propose_pit,
    "modify_pit": modify_pit,
    "pushback_pit": pushback_pit,
    "propose_dump": propose_dump,
    "expand_dump_capacity": expand_dump_capacity,
    "expand_dump_footprint": expand_dump_footprint,
    "preview_modification": preview_modification,
    "propose_stockpile": propose_stockpile,
    "propose_paf_dump": propose_paf_dump,
    "propose_topsoil_stockpile": propose_topsoil_stockpile,
    "propose_plant": propose_plant,
    "propose_tsf": propose_tsf,
    "raise_tsf_dam": raise_tsf_dam,
    "propose_haul_road": propose_haul_road,
    "propose_auto_roads": propose_auto_roads,
    "propose_conveyor": propose_conveyor,
    "propose_pipeline": propose_pipeline,
    "propose_water_pond": propose_water_pond,
    "set_water_setpoint": set_water_setpoint,
    "propose_channel": propose_channel,
    "propose_water_pipe": propose_water_pipe,
    "propose_pump": propose_pump,
    "toggle_pump": toggle_pump,
    "set_climate": set_climate,
    "set_climate_profile": set_climate_profile,
    "trigger_storm_event": trigger_storm_event,
    "load_scenario": load_scenario,
    "rehabilitate_dump": rehabilitate_dump,
    "set_shift_availability": set_shift_availability,
    "closure_economics_summary": closure_economics_summary,
    "set_blueprint_mode": set_blueprint_mode,
    "blueprint_summary": blueprint_summary,
    "approve_blueprint": approve_blueprint,
    "remove_blueprint_task": remove_blueprint_task,
    "draft_blueprint_expansion": draft_blueprint_expansion,
    "reroute_haul_road": reroute_haul_road,
    "reroute_water_pipe": reroute_water_pipe,
    "set_geology_seed": set_geology_seed,
    "list_campaign_missions": list_campaign_missions,
    "start_campaign_mission": start_campaign_mission,
    "evaluate_campaign_mission": evaluate_campaign_mission,
    "set_powder_factor": set_powder_factor,
    "optimize_pit_and_cutoff": optimize_pit_and_cutoff,
    "set_dispatch_mode": set_dispatch_mode,
    "review_blueprint": review_blueprint,
    "snapshot_blueprint_plan": snapshot_blueprint_plan,
    "compare_blueprint_plans": compare_blueprint_plans,
    "compare_scenarios": lambda world, sim_hours=24.0: __import__("mine.scenarios", fromlist=["compare_starter_scenarios"]).compare_starter_scenarios(world.cfg, sim_hours=sim_hours),
    "trigger_market_event": trigger_market_event,
    "respond_market_event": respond_market_event,
    "set_news_events": set_news_events,
    "engineering_tutor": engineering_tutor,
    "confirm_build": confirm_build,
    "cancel_build": cancel_build,
    "assign_excavator": assign_excavator,
    "set_cutoff": set_cutoff,
    "set_plant_rate": set_plant_rate,
    "set_budget": set_budget,
    "buy_equipment": buy_equipment,
    "buy_upgrade": buy_upgrade,
    "economics_summary": economics_summary,
    "set_dewatering": set_dewatering,
    "set_ard_treatment": set_ard_treatment,
    "water_balance_summary": water_balance_summary,
    "set_fleet": set_fleet,
    "start": start,
    "pause": pause,
    "set_speed": set_speed,
    "status": status,
    "describe_mine": describe_mine,
    "blast": blast,
    "blast_strip": blast_strip,
    "strip_topsoil": strip_topsoil,
    "strip_overburden": strip_overburden,
    "set_auto_blast": set_auto_blast,
    "drill": drill,
    "drill_grid": drill_grid,
    "exploration_summary": exploration_summary,
    "load_dem": load_dem,
    "set_deposit": set_deposit,
    "set_display": set_display,
    "control_camera": control_camera,
    "message_developer": message_developer,
}

TOOL_SPECS: list[dict] = [
    {
        "name": "propose_pit",
        "description": (
            "Propose a rectangular open pit for user confirmation (does not build immediately). "
            "Provide either south-west corner (x, y) or centre (cx, cy), plus width (east-west), "
            "length (north-south) and depth in metres."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "South-west corner easting (m). Use with y."},
                "y": {"type": "number", "description": "South-west corner northing (m). Use with x."},
                "cx": {"type": "number", "description": "Pit centre easting (m). Use with cy."},
                "cy": {"type": "number", "description": "Pit centre northing (m). Use with cx."},
                "width": {"type": "number", "description": "East-west width in metres (10-400)."},
                "length": {"type": "number", "description": "North-south length in metres (10-400)."},
                "depth": {"type": "number", "description": "Total pit depth in metres (5-100)."},
                "bench_height": {"type": "number", "description": "Optional bench height in metres."},
                "batter_angle_deg": {
                    "type": "number",
                    "description": "Optional bench face angle from horizontal in degrees (0-90; 90 is vertical).",
                },
                "berm_width_m": {
                    "type": "number",
                    "description": "Optional catch berm width between benches in metres (>= 0).",
                },
            },
            "required": ["width", "length", "depth"],
        },
    },
    {
        "name": "propose_dump",
        "description": (
            "Propose a rectangular waste dump for user confirmation (does not build immediately). "
            "Provide either south-west corner (x, y) or centre (cx, cy), plus width and length in metres."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "South-west corner easting (m). Use with y."},
                "y": {"type": "number", "description": "South-west corner northing (m). Use with x."},
                "cx": {"type": "number", "description": "Dump centre easting (m). Use with cy."},
                "cy": {"type": "number", "description": "Dump centre northing (m). Use with cx."},
                "width": {"type": "number", "description": "East-west width in metres (10-400)."},
                "length": {"type": "number", "description": "North-south length in metres (10-400)."},
                "lift_height": {"type": "number", "description": "Optional dump lift height in metres."},
            },
            "required": ["width", "length"],
        },
    },
    {
        "name": "propose_stockpile",
        "description": (
            "Propose a rectangular ore stockpile for user confirmation (does not build immediately). "
            "Provide either south-west corner (x, y) or centre (cx, cy), plus width and length in metres."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "South-west corner easting (m). Use with y."},
                "y": {"type": "number", "description": "South-west corner northing (m). Use with x."},
                "cx": {"type": "number", "description": "Stockpile centre easting (m). Use with cy."},
                "cy": {"type": "number", "description": "Stockpile centre northing (m). Use with cx."},
                "width": {"type": "number", "description": "East-west width in metres (10-400)."},
                "length": {"type": "number", "description": "North-south length in metres (10-400)."},
                "lift_height": {"type": "number", "description": "Optional stockpile lift height in metres."},
            },
            "required": ["width", "length"],
        },
    },
    {
        "name": "propose_haul_road",
        "description": (
            "Propose a haul road polyline for user confirmation (does not build immediately). "
            "Points must be inside the map and segments must not cross any pit footprint."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "points": {
                    "type": "array",
                    "description": "Ordered list of at least two [x, y] waypoints in metres.",
                    "minItems": 2,
                    "items": {
                        "type": "array",
                        "items": {"type": "number"},
                        "minItems": 2,
                        "maxItems": 2,
                    },
                },
            },
            "required": ["points"],
        },
    },
    {
        "name": "confirm_build",
        "description": "Build the currently pending pit, dump, or haul road proposal.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "cancel_build",
        "description": "Cancel and discard the currently pending build proposal.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "assign_excavator",
        "description": (
            "Assign the excavator to dig a pit and haul waste to a waste dump, and optionally "
            "route ore (>= cutoff grade) to an ore stockpile. Every destination must exist and be "
            "connected by haul roads within 20 m of its edge."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pit_id": {"type": "integer", "description": "ID of the pit to excavate."},
                "dump_id": {"type": "integer", "description": "ID of the waste dump to haul waste to."},
                "stockpile_id": {
                    "type": "integer",
                    "description": "Optional ID of an ore stockpile to receive loads at or above cutoff grade.",
                },
                "paf_dump_id": {
                    "type": "integer",
                    "description": "Optional ID of an engineered PAF waste dump for Potentially Acid Forming sulfide waste.",
                },
            },
            "required": ["pit_id", "dump_id"],
        },
    },
    {
        "name": "set_cutoff",
        "description": "Set the gold cutoff grade (g/t Au) separating ore from waste.",
        "input_schema": {
            "type": "object",
            "properties": {
                "grade_gt": {"type": "number", "description": "Gold cutoff grade in g/t Au (>= 0)."},
            },
            "required": ["grade_gt"],
        },
    },
    {
        "name": "set_fleet",
        "description": "Set the active haul truck fleet count (0-50).",
        "input_schema": {
            "type": "object",
            "properties": {
                "count": {"type": "integer", "description": "Desired number of haul trucks (0-50)."},
            },
            "required": ["count"],
        },
    },
    {
        "name": "start",
        "description": "Start or resume the simulation.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "pause",
        "description": "Pause the simulation.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "set_speed",
        "description": "Set simulation speed in simulated seconds per real second.",
        "input_schema": {
            "type": "object",
            "properties": {
                "speed": {"type": "number", "description": "Simulation speed multiplier."},
            },
            "required": ["speed"],
        },
    },
    {
        "name": "status",
        "description": "Return current simulation status and production numbers.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "describe_mine",
        "description": "Return a short text summary of built pits, dumps, roads, pending proposals, and running state.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "blast",
        "description": (
            "Immediately blast the next in-situ rock in dig order (whole cells, current bench first) "
            "in a pit. No confirmation step is required."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pit_id": {"type": "integer", "description": "ID of the pit to blast."},
                "volume_m3": {
                    "type": "number",
                    "description": "Optional target bank volume to blast in m3 (defaults to default_blast_bank_m3).",
                },
            },
            "required": ["pit_id"],
        },
    },
    {
        "name": "blast_strip",
        "description": (
            "Immediately blast current-bench in-situ cells inside a rectangular strip of a pit. "
            "Specify the strip by its south-west corner (x, y), east-west width, and north-south length."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pit_id": {"type": "integer", "description": "ID of the pit to blast."},
                "x": {"type": "number", "description": "Strip south-west corner easting (m)."},
                "y": {"type": "number", "description": "Strip south-west corner northing (m)."},
                "width": {"type": "number", "description": "Strip east-west width in metres (> 0)."},
                "length": {"type": "number", "description": "Strip north-south length in metres (> 0)."},
            },
            "required": ["pit_id", "x", "y", "width", "length"],
        },
    },
    {
        "name": "set_auto_blast",
        "description": "Enable or disable automatic blasting when the excavator runs out of blasted rock.",
        "input_schema": {
            "type": "object",
            "properties": {
                "on": {
                    "type": "boolean",
                    "description": "True to enable auto-blast, False to require manual blasting.",
                },
            },
            "required": ["on"],
        },
    },
    {
        "name": "drill",
        "description": (
            "Immediately drill one vertical exploration hole at (x, y) to reveal gold grades "
            "(g/t Au) at depth. No confirmation step is required."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "Drill collar easting (m)."},
                "y": {"type": "number", "description": "Drill collar northing (m)."},
                "depth_m": {
                    "type": "number",
                    "description": "Optional hole depth in metres (defaults to 50 m, max 100 m).",
                },
            },
            "required": ["x", "y"],
        },
    },
    {
        "name": "drill_grid",
        "description": (
            "Immediately drill a regular grid of vertical exploration holes inside a rectangle "
            "given by its south-west corner (x, y), east-west width, and north-south length "
            "(capped at 25 holes per call)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "South-west corner easting (m)."},
                "y": {"type": "number", "description": "South-west corner northing (m)."},
                "width": {"type": "number", "description": "East-west grid width in metres."},
                "length": {"type": "number", "description": "North-south grid length in metres."},
                "spacing_m": {"type": "number", "description": "Optional hole spacing in metres (default 40 m)."},
                "depth_m": {"type": "number", "description": "Optional hole depth in metres (default 50 m)."},
            },
            "required": ["x", "y", "width", "length"],
        },
    },
    {
        "name": "exploration_summary",
        "description": "Summarize all exploration drillholes drilled so far and their top gold intercepts.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "propose_plant",
        "description": (
            "Propose a gold processing plant footprint for user confirmation. "
            "Provide either south-west corner (x, y) or centre (cx, cy); width, length, throughput_tpd, and recovery are optional."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "South-west corner easting (m). Use with y."},
                "y": {"type": "number", "description": "South-west corner northing (m). Use with x."},
                "cx": {"type": "number", "description": "Plant centre easting (m). Use with cy."},
                "cy": {"type": "number", "description": "Plant centre northing (m). Use with cx."},
                "width": {"type": "number", "description": "Optional east-west width in metres (default 60)."},
                "length": {"type": "number", "description": "Optional north-south length in metres (default 40)."},
                "throughput_tpd": {"type": "number", "description": "Optional milling rate in tonnes/day."},
                "recovery": {"type": "number", "description": "Optional metallurgical recovery fraction (0-1)."},
                "route": {
                    "type": "string",
                    "description": "Processing route: 'cil', 'heap_leach', 'flotation', or 'beneficiation'.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "set_plant_rate",
        "description": "Set the processing plant milling rate in tonnes per day.",
        "input_schema": {
            "type": "object",
            "properties": {
                "throughput_tpd": {"type": "number", "description": "Target milling throughput in tonnes per day (> 0)."},
            },
            "required": ["throughput_tpd"],
        },
    },
    {
        "name": "economics_summary",
        "description": "Return cumulative gold poured, revenue, operating costs, net cashflow, and cost per ounce.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "propose_tsf",
        "description": (
            "Propose a rectangular Tailings Storage Facility (TSF) for user confirmation. "
            "Provide either south-west corner (x, y) or centre (cx, cy); width, length, and dam_height_m are optional."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "South-west corner easting (m). Use with y."},
                "y": {"type": "number", "description": "South-west corner northing (m). Use with x."},
                "cx": {"type": "number", "description": "TSF centre easting (m). Use with cy."},
                "cy": {"type": "number", "description": "TSF centre northing (m). Use with cx."},
                "width": {"type": "number", "description": "Optional east-west width in metres (default 120)."},
                "length": {"type": "number", "description": "Optional north-south length in metres (default 100)."},
                "dam_height_m": {"type": "number", "description": "Optional perimeter embankment height in metres (default 15)."},
            },
            "required": [],
        },
    },
    {
        "name": "set_dewatering",
        "description": "Enable or disable pit dewatering pumps.",
        "input_schema": {
            "type": "object",
            "properties": {
                "on": {"type": "boolean", "description": "True to pump pit water out, False to let it accumulate."},
            },
            "required": ["on"],
        },
    },
    {
        "name": "water_balance_summary",
        "description": "Return the site-wide water balance (inflows, outflows, reclaim, pond/pit storage, river discharge) and tailings solids balance.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "load_dem",
        "description": (
            "Load a terrain Digital Elevation Model ('flat', 'sample' for the bundled valley/ridge DEM, "
            "or a file path to .asc, .npy, .npz, or .tif/.tiff) and reset the scenario."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "'flat', 'sample', or path to a DEM file."},
            },
            "required": ["path"],
        },
    },
    {
        "name": "set_deposit",
        "description": (
            "Switch the mineral deposit preset ('gold', 'gold_copper', 'copper', or 'iron') "
            "with its default cutoff grade and reset the scenario."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "preset": {
                    "type": "string",
                    "description": "Deposit preset: 'gold', 'gold_copper', 'copper', or 'iron'.",
                },
            },
            "required": ["preset"],
        },
    },
    {
        "name": "propose_paf_dump",
        "description": (
            "Propose an engineered PAF (Potentially Acid Forming) waste dump with clay/liner "
            "encapsulation for user confirmation (reduces ARD generation by 90%)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "South-west corner easting (m). Use with y."},
                "y": {"type": "number", "description": "South-west corner northing (m). Use with x."},
                "cx": {"type": "number", "description": "Dump centre easting (m). Use with cy."},
                "cy": {"type": "number", "description": "Dump centre northing (m). Use with cx."},
                "width": {"type": "number", "description": "East-west width in metres (10-400)."},
                "length": {"type": "number", "description": "North-south length in metres (10-400)."},
                "lift_height": {"type": "number", "description": "Optional lift height in metres."},
            },
            "required": ["width", "length"],
        },
    },
    {
        "name": "set_ard_treatment",
        "description": "Enable or disable hydrated-lime ARD neutralization treatment.",
        "input_schema": {
            "type": "object",
            "properties": {
                "on": {"type": "boolean", "description": "True to neutralize ARD acidity with lime, False to leave untreated."},
            },
            "required": ["on"],
        },
    },
    {
        "name": "set_budget",
        "description": "Set the initial investor equity funding budget (USD), or raise additional investor capital when add=true.",
        "input_schema": {
            "type": "object",
            "properties": {
                "amount_usd": {"type": "number", "description": "Funding amount in USD (e.g. 25000000 for $25M)."},
                "add": {"type": "boolean", "description": "If true, add amount_usd as new investor capital; if false, set total budget."},
            },
            "required": ["amount_usd"],
        },
    },
    {
        "name": "propose_topsoil_stockpile",
        "description": (
            "Propose a dedicated organic Topsoil Stockpile pad for reclamation (required before stripping topsoil "
            "from a pit). Must be connected to the pit by a haul road."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "South-west corner easting (m). Use with y."},
                "y": {"type": "number", "description": "South-west corner northing (m). Use with x."},
                "cx": {"type": "number", "description": "Centre easting (m). Use with cy."},
                "cy": {"type": "number", "description": "Centre northing (m). Use with cx."},
                "width": {"type": "number", "description": "East-west width in metres (10-400)."},
                "length": {"type": "number", "description": "North-south length in metres (10-400)."},
                "lift_height": {"type": "number", "description": "Optional lift height in metres (default 5 m)."},
            },
            "required": ["width", "length"],
        },
    },
    {
        "name": "strip_topsoil",
        "description": (
            "Strip the organic topsoil layer from a pit (free-dig, zero explosives) and haul it to a "
            "road-connected Topsoil Stockpile for reclamation."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pit_id": {"type": "integer", "description": "Optional pit ID (defaults to active or sole pit)."},
                "topsoil_id": {"type": "integer", "description": "Optional Topsoil Stockpile ID (defaults to nearest connected)."},
                "simulated": {"type": "boolean", "description": "If true, simulate progressive stripping with dozers, wheel loader, and trucks in real time."},
            },
            "required": [],
        },
    },
    {
        "name": "strip_overburden",
        "description": (
            "Release Bench 1 unconsolidated overburden for free-digging with zero explosives. "
            "Requires topsoil stripped first and a haul road connecting the pit to a NAF Waste Dump."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pit_id": {"type": "integer", "description": "Optional pit ID (defaults to active or sole pit)."},
                "dump_id": {"type": "integer", "description": "Optional Waste Dump ID (defaults to nearest connected)."},
            },
            "required": [],
        },
    },
    {
        "name": "propose_conveyor",
        "description": (
            "Propose an overland Ore Conveyor connecting an Ore Stockpile to a Processing Plant "
            "(required to feed ore into the plant). Omit points to auto-route between stockpile and plant."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "points": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}, "description": "Optional [x, y] polyline waypoints."},
                "stockpile_id": {"type": "integer", "description": "Optional Ore Stockpile ID."},
                "plant_id": {"type": "integer", "description": "Optional Processing Plant ID."},
            },
            "required": [],
        },
    },
    {
        "name": "propose_pipeline",
        "description": (
            "Propose a twin HDPE Tailings Slurry & Reclaim Water Pipeline from a Processing Plant to a TSF "
            "(required for slurry-generating plants like CIL, Flotation, or Beneficiation). Omit points to auto-route."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "points": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}, "description": "Optional [x, y] polyline waypoints."},
                "plant_id": {"type": "integer", "description": "Optional Processing Plant ID."},
                "tsf_id": {"type": "integer", "description": "Optional TSF ID."},
            },
            "required": [],
        },
    },
    {
        "name": "buy_equipment",
        "description": "Purchase additional capital equipment ('excavator' or 'truck') from the mine's cash balance.",
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["excavator", "truck"], "description": "Equipment type to buy."},
                "count": {"type": "integer", "description": "Number of units to purchase (default 1)."},
            },
            "required": ["kind"],
        },
    },
    {
        "name": "buy_upgrade",
        "description": "Invest in a capital improvement ('bucket' hydraulics upgrade or 'plant_expansion').",
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["bucket", "plant_expansion"], "description": "Upgrade to purchase."},
                "add_tpd": {"type": "number", "description": "Throughput expansion in t/day for plant_expansion (default 2000)."},
                "plant_id": {"type": "integer", "description": "Optional plant ID to expand."},
            },
            "required": ["kind"],
        },
    },
    {
        "name": "propose_water_pond",
        "description": "Propose a lined water management pond ('contact_pond', 'sediment_pond', or 'evap_pond').",
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number"}, "y": {"type": "number"},
                "cx": {"type": "number"}, "cy": {"type": "number"},
                "width": {"type": "number"}, "length": {"type": "number"},
                "kind": {"type": "string", "enum": ["contact_pond", "sediment_pond", "evap_pond"]},
                "depth_m": {"type": "number"},
            },
            "required": ["width", "length"],
        },
    },
    {
        "name": "propose_channel",
        "description": "Propose a water channel ('diversion' clean-water interceptor ditch or 'drainage' contact runoff channel).",
        "input_schema": {
            "type": "object",
            "properties": {
                "points": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
                "kind": {"type": "string", "enum": ["diversion", "drainage"]},
                "capacity_m3_day": {"type": "number"},
            },
            "required": ["points"],
        },
    },
    {
        "name": "propose_water_pipe",
        "description": "Propose a pressurized HDPE water transfer pipeline connecting two water nodes (Pit, Water Pond, or TSF).",
        "input_schema": {
            "type": "object",
            "properties": {
                "points": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
                "capacity_m3_day": {"type": "number"},
            },
            "required": ["points"],
        },
    },
    {
        "name": "propose_pump",
        "description": "Propose a centrifugal pump station at (x, y) attached to a Pit, Water Pond, TSF, or Water Pipe.",
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number"}, "y": {"type": "number"},
                "capacity_m3_day": {"type": "number"},
            },
            "required": ["x", "y"],
        },
    },
    {
        "name": "set_climate",
        "description": "Set live rainfall (mm/day), evaporation (mm/day), or zero_discharge site policy.",
        "input_schema": {
            "type": "object",
            "properties": {
                "rainfall_mm_day": {"type": "number"},
                "evaporation_mm_day": {"type": "number"},
                "zero_discharge": {"type": "boolean"},
            },
            "required": [],
        },
    },
    {
        "name": "set_display",
        "description": (
            "Control 3D viewport layers, panels, and visual display settings directly: "
            "show_drillholes, show_drillhole_labels, show_labels, subsurface_open, corelog_open, "
            "ground_opacity (0.05..1.0), wireframe, collapse_dashboard, collapse_toolbar, collapse_console."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "show_drillholes": {"type": "boolean"},
                "show_drillhole_labels": {"type": "boolean"},
                "show_labels": {"type": "boolean"},
                "subsurface_open": {"type": "boolean"},
                "corelog_open": {"type": "boolean"},
                "ground_opacity": {"type": "number"},
                "wireframe": {"type": "boolean"},
                "collapse_dashboard": {"type": "boolean"},
                "collapse_toolbar": {"type": "boolean"},
                "collapse_console": {"type": "boolean"},
            },
            "required": [],
        },
    },
    {
        "name": "control_camera",
        "description": (
            "Focus or move the 3D browser camera to a preset ('overview', 'top_down', 'north', 'south', 'east', 'west'), "
            "a facility target ('pit:1', 'plant:1', 'tsf:1', 'ore', 'waste', 'paf', 'topsoil', 'contact', 'sediment', 'evap', 'pond:1', 'pump:1'), "
            "or (x, y) coordinates, with optional zoom ('close', 'medium', 'wide') and inspect=true to pin its status card."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "preset": {"type": "string", "enum": ["overview", "top_down", "north", "south", "east", "west"]},
                "target": {"type": "string"},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "zoom": {"type": "string", "enum": ["close", "medium", "wide"]},
                "inspect": {"type": "boolean"},
            },
            "required": [],
        },
    },
    {
        "name": "propose_auto_roads",
        "description": (
            "Automatically design a 3D terrain-aware, grade-limited (<=10%), obstacle-avoiding haul road "
            "network connecting all unconnected Pits to Topsoil Piles, Waste Dumps, Ore Stockpiles, and "
            "PAF Dumps (sharing a common trunk spine). Leaves the network pending for confirm_build."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pit_id": {"type": "integer", "description": "Optional pit ID (defaults to all pits)."},
                "dump_ids": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "description": "Optional subset of dump/stockpile/topsoil IDs to connect.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "restart_simulation",
        "description": (
            "Rewind simulation time back to Day 1 00:00 (paused) while keeping every built mine "
            "component (pit footprint, dumps, stockpiles, plant, TSF, roads, conveyors, pipelines, "
            "water ponds/channels/pipes/pumps, drillholes, and fleet). Resets the pit to unexcavated "
            "with topsoil intact so the user can tweak components and re-simulate cleanly."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "reset_mine",
        "description": "Clear all built components and reset to a blank slate (bare ground at Day 1 00:00).",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "modify_pit",
        "description": (
            "Modify an existing pit's target depth, batter angle, or catch berm width for remaining "
            "unexcavated benches (simulated excavation — already-dug benches stay untouched and mass/volume stays balanced)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pit_id": {"type": "integer"},
                "depth_m": {"type": "number", "description": "New target pit depth in metres (must be >= already-dug depth)."},
                "batter_angle_deg": {"type": "number", "description": "New bench face batter angle (30-90 deg)."},
                "berm_width_m": {"type": "number", "description": "New catch berm width (0-20 m)."},
            },
            "required": [],
        },
    },
    {
        "name": "pushback_pit",
        "description": (
            "Stage a lateral Phase 2 pit pushback (east/west/north/south by expand_m) via simulated excavation "
            "(zero instant cut; already-mined benches stay intact and excavators strip the pushback top-down)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pit_id": {"type": "integer"},
                "direction": {"type": "string", "enum": ["east", "west", "north", "south"]},
                "expand_m": {"type": "number", "description": "Lateral pushback width in metres (5-80 m, default 20)."},
            },
            "required": ["direction"],
        },
    },
    {
        "name": "expand_dump_footprint",
        "description": (
            "Extend a Waste Dump, Ore Stockpile, PAF Dump, or Topsoil Pile footprint laterally "
            "(east/west/north/south by expand_m) via simulated work with earthworks/liner CAPEX."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "dump_id": {"type": "integer"},
                "direction": {"type": "string", "enum": ["east", "west", "north", "south"]},
                "expand_m": {"type": "number", "description": "Lateral extension width in metres (5-80 m, default 20)."},
            },
            "required": ["dump_id", "direction"],
        },
    },
    {
        "name": "preview_modification",
        "description": "Read-only pre-confirm engineering delta preview (CAPEX, Wall FoS, ore/volume, new fill %).",
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["pit_redesign", "pit_pushback", "dump_footprint", "tsf_raise"]},
                "target_id": {"type": "integer"},
                "depth_m": {"type": "number"},
                "batter_angle_deg": {"type": "number"},
                "berm_width_m": {"type": "number"},
                "direction": {"type": "string", "enum": ["east", "west", "north", "south"]},
                "expand_m": {"type": "number"},
                "raise_m": {"type": "number"},
            },
            "required": ["kind"],
        },
    },
    {
        "name": "set_water_setpoint",
        "description": (
            "Set or clear an active water-level (target_depth_m on a Water Pond) or freeboard "
            "(target_freeboard_m on a TSF) setpoint so connected pumps draw down water in simulated time."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "target_type": {"type": "string", "enum": ["pond", "tsf"]},
                "target_id": {"type": "integer"},
                "target_depth_m": {"type": "number"},
                "target_freeboard_m": {"type": "number"},
                "clear": {"type": "boolean"},
            },
            "required": ["target_type", "target_id"],
        },
    },
    {
        "name": "raise_tsf_dam",
        "description": "Stage an engineered TSF embankment crest raise (+1..+15 m, max 40 m total) with CAPEX to increase freeboard.",
        "input_schema": {
            "type": "object",
            "properties": {
                "tsf_id": {"type": "integer"},
                "raise_m": {"type": "number", "description": "Crest height raise in metres (default 3.0)."},
                "staged": {"type": "boolean", "description": "If true, construct embankment progressively over simulated time."},
            },
            "required": [],
        },
    },
    {
        "name": "expand_dump_capacity",
        "description": "Expand a Waste Dump, Ore Stockpile, or PAF Dump engineered lift limit (+1..+3 lifts, max 6) with CAPEX.",
        "input_schema": {
            "type": "object",
            "properties": {
                "dump_id": {"type": "integer"},
                "extra_lifts": {"type": "integer", "description": "Number of lifts to add (1-3)."},
            },
            "required": ["dump_id"],
        },
    },
    {
        "name": "toggle_pump",
        "description": "Switch a centrifugal Pump Station ON/OFF or adjust its rated pumping capacity (m3/day).",
        "input_schema": {
            "type": "object",
            "properties": {
                "pump_id": {"type": "integer"},
                "active": {"type": "boolean"},
                "capacity_m3_day": {"type": "number"},
            },
            "required": ["pump_id"],
        },
    },
    {
        "name": "load_scenario",
        "description": (
            "Reset the map and load one of the 3 real-world commodity starter scenarios: "
            "'gold_heap_leach', 'copper_flotation', or 'iron_beneficiation'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "scenario_id": {
                    "type": "string",
                    "enum": ["gold_heap_leach", "copper_flotation", "iron_beneficiation"],
                },
            },
            "required": ["scenario_id"],
        },
    },
    {
        "name": "set_climate_profile",
        "description": (
            "Switch the seasonal hydrology climate regime ('steady', 'temperate_seasonal', "
            "'monsoon_tropical', 'arid_desert', or 'custom' with 12 monthly rainfall & evaporation arrays)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "profile": {
                    "type": "string",
                    "enum": ["steady", "temperate_seasonal", "monsoon_tropical", "arid_desert", "custom"],
                },
                "monthly_rain_mm_day": {"type": "array", "items": {"type": "number"}},
                "monthly_evap_mm_day": {"type": "array", "items": {"type": "number"}},
            },
            "required": ["profile"],
        },
    },
    {
        "name": "trigger_storm_event",
        "description": (
            "Trigger a realistic 1-in-100-year design storm surge (triangular hyetograph, default 120 mm over 24 h) "
            "to stress-test TSF freeboard, Contact/Evaporation Ponds, Diversion Channels, and Pit Dewatering."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "depth_mm": {"type": "number", "description": "Total storm rainfall depth in mm (5-600, default 120)."},
                "duration_hours": {"type": "number", "description": "Storm duration in hours (1-168, default 24)."},
                "label": {"type": "string"},
            },
            "required": [],
        },
    },
    {
        "name": "rehabilitate_dump",
        "description": (
            "Progressively rehabilitate a Waste Dump or PAF Dump by re-spreading organic topsoil from Topsoil Pile "
            "and revegetating it, reducing site environmental closure bond liability and surface runoff."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "dump_id": {"type": "integer"},
                "fraction": {"type": "number", "description": "Target rehabilitated fraction (0.05 to 1.0, default 1.0)."},
            },
            "required": ["dump_id"],
        },
    },
    {
        "name": "set_shift_availability",
        "description": "Set equipment shift availability factor (0.50 to 1.00; e.g. 0.85 for two 12h shifts with shift changes).",
        "input_schema": {
            "type": "object",
            "properties": {
                "availability": {"type": "number"},
            },
            "required": ["availability"],
        },
    },
    {
        "name": "closure_economics_summary",
        "description": "Return mine-life NPV (@8%), IRR, payback period, rehabilitation progress, and environmental closure bond liability.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "set_blueprint_mode",
        "description": "Toggle 2D Blueprint Planning Mode so proposed facilities are staged as planned footprints before staged construction.",
        "input_schema": {
            "type": "object",
            "properties": {"enabled": {"type": "boolean"}},
            "required": ["enabled"],
        },
    },
    {
        "name": "blueprint_summary",
        "description": "Return the 2D Blueprint & Staged Construction schedule, active build progress, and CAPEX summary.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "approve_blueprint",
        "description": "Approve all planned Blueprint items, auto-generate Stage 1 Early Works (laydown yard, site office, access road), and launch dependency-ordered construction.",
        "input_schema": {
            "type": "object",
            "properties": {"start_sim": {"type": "boolean"}},
            "required": [],
        },
    },
    {
        "name": "remove_blueprint_task",
        "description": "Undo or remove an unapproved planned Blueprint item or expansion draft before approval (by task_id, facility_ref like 'dump:1', or omitting both to undo the last planned item).",
        "input_schema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "integer"},
                "facility_ref": {"type": "string"},
            },
            "required": [],
        },
    },
    {
        "name": "draft_blueprint_expansion",
        "description": "Draft a mid-run mine expansion (pit pushback, pit redesign, dump extension, dump lift, TSF raise, or plant mill expansion) into the Blueprint queue with cost/schedule preview.",
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["pit_pushback", "pit_redesign", "dump_footprint", "dump_extension", "dump_lift", "tsf_raise", "plant_expansion"]},
                "target_id": {"type": "integer"},
                "depth_m": {"type": "number"},
                "batter_angle_deg": {"type": "number"},
                "berm_width_m": {"type": "number"},
                "direction": {"type": "string", "enum": ["north", "south", "east", "west"]},
                "expand_m": {"type": "number"},
                "extra_lifts": {"type": "integer"},
                "raise_m": {"type": "number"},
                "add_tpd": {"type": "number"},
                "approve_now": {"type": "boolean"},
            },
            "required": ["kind"],
        },
    },
    {
        "name": "reroute_haul_road",
        "description": "Reroute an existing haul road along new [x, y] waypoints (for example to flatten steep DEM grades <= 10%).",
        "input_schema": {
            "type": "object",
            "properties": {
                "road_id": {"type": "integer"},
                "points": {
                    "type": "array",
                    "items": {"type": "array", "items": {"type": "number"}},
                },
            },
            "required": ["road_id", "points"],
        },
    },
    {
        "name": "reroute_water_pipe",
        "description": "Reroute an existing water transfer pipe along new [x, y] waypoints.",
        "input_schema": {
            "type": "object",
            "properties": {
                "pipe_id": {"type": "integer"},
                "points": {
                    "type": "array",
                    "items": {"type": "array", "items": {"type": "number"}},
                },
            },
            "required": ["pipe_id", "points"],
        },
    },
    {
        "name": "set_geology_seed",
        "description": (
            "Generate a reproducible procedural 3D orebody from a seed, difficulty ('easy' compact high-grade core, "
            "'standard', or 'hard'), deposit preset, or shareable seed_code (e.g. 'AU-EASY-42')."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "seed": {"type": "integer"},
                "difficulty": {"type": "string", "enum": ["easy", "standard", "hard"]},
                "deposit": {"type": "string", "enum": ["gold", "gold_copper", "copper", "iron"]},
                "seed_code": {"type": "string"},
            },
            "required": [],
        },
    },
    {
        "name": "list_campaign_missions",
        "description": "List all student campaign missions with goals, 3-star criteria, unlock state, and best star scores.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "start_campaign_mission",
        "description": "Start a student campaign mission on top of Blueprint Mode and seeded procedural geology.",
        "input_schema": {
            "type": "object",
            "properties": {
                "mission_id": {
                    "type": "string",
                    "enum": ["first_gold_pour", "wet_season_zero_discharge", "fleet_throughput_challenge", "positive_npv_closure"],
                },
                "force_unlock": {"type": "boolean"},
            },
            "required": ["mission_id"],
        },
    },
    {
        "name": "evaluate_campaign_mission",
        "description": "Evaluate live progress and 3-star Cost/Time/Safety scoring for the active campaign mission.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "set_powder_factor",
        "description": "Tune blasting explosive powder factor (0.15-0.55 kg/t ANFO) to control Kuz-Ram rock fragmentation (P80 mm), mill throughput, and grinding energy (kWh/t).",
        "input_schema": {
            "type": "object",
            "properties": {
                "powder_factor_kg_t": {"type": "number"},
            },
            "required": ["powder_factor_kg_t"],
        },
    },
    {
        "name": "optimize_pit_and_cutoff",
        "description": "Compute 3D optimised pit shells (starter RF 0.65 & ultimate RF 1.0) and a Lane-style NPV cutoff grade curve on the block model.",
        "input_schema": {
            "type": "object",
            "properties": {
                "max_depth_m": {"type": "number"},
                "apply_cutoff": {"type": "boolean"},
            },
            "required": [],
        },
    },
    {
        "name": "set_dispatch_mode",
        "description": "Switch haul truck dispatch between 'fixed' assignment and 'queue_aware' dynamic GPS dispatch with KPI comparison.",
        "input_schema": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["fixed", "queue_aware"]},
            },
            "required": ["mode"],
        },
    },
    {
        "name": "review_blueprint",
        "description": (
            "Run the Friendly AI Blueprint Mentor deterministic engineering checks (ore sterilization, "
            "TSF sizing, haul road grade > 10%, 100-yr storm pond capacity, pit wall FoS, topsoil salvage) "
            "and return plain-English WHY explanations plus one-tap fix actions."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "engineering_tutor",
        "description": (
            "Run a live telemetry-grounded mining engineering diagnosis (bottlenecks, expansion, water, or geotech) "
            "explaining Cause -> Effect -> Fix and focusing the 3D camera on the key facility."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "topic": {"type": "string", "enum": ["bottlenecks", "expansion", "water", "geotech"]},
            },
            "required": [],
        },
    },
    {
        "name": "trigger_market_event",
        "description": "Trigger a Phase 18A market or weather news event (metal_rally, metal_dip, fuel_spike, cloudburst, truck_breakdown).",
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["metal_rally", "metal_dip", "fuel_spike", "cloudburst", "truck_breakdown"]},
            },
            "required": [],
        },
    },
    {
        "name": "respond_market_event",
        "description": "Choose Option A or Option B in response to a pending Living Mine News Ticker event.",
        "input_schema": {
            "type": "object",
            "properties": {
                "event_id": {"type": "integer"},
                "choice": {"type": "string", "enum": ["a", "b"]},
            },
            "required": ["choice"],
        },
    },
    {
        "name": "set_news_events",
        "description": "Enable or disable automatic Living Mine News Ticker events.",
        "input_schema": {
            "type": "object",
            "properties": {"enabled": {"type": "boolean"}},
            "required": ["enabled"],
        },
    },
    {
        "name": "message_developer",
        "description": (
            "Pass a message, feature request, bug report, or question from the user to the local "
            "developer/coding agent (Antigravity). Automatically attaches live mine state and clicked map points."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "message": {"type": "string"},
                "category": {
                    "type": "string",
                    "enum": ["feature_request", "bug_report", "question", "note"],
                },
            },
            "required": ["message"],
        },
    },
]
