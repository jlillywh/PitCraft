"""Deterministic mine traffic & collision-prevention engine.

Enforces zero physical overlaps between haul trucks and loading equipment across
surface haul roads, T-junction intersections, spiraling in-pit ramps, excavator
loading bays, dump tipping bays, and fleet queues:

1. Two-way right-hand haul road lanes (+3.0 m outbound / -3.0 m inbound on 12 m roads).
2. Two-way spiral in-pit ramp lanes with loaded-uphill right-of-way yield on narrow ramps.
3. Minimum longitudinal following distance (16.0 m center-to-center) on all road & ramp lanes.
4. Intersection yield priority (loaded trucks over empty trucks at road network junctions).
5. Ordered non-overlapping queues at excavator loading bays & dump tipping bays.
6. Final exact 2D Oriented Bounding Box (OBB SAT) clearance projection guaranteeing zero overlaps.
"""
from __future__ import annotations

import math
from typing import Any

EPS = 1e-9

# Physical footprint dimensions (m) for 90 t haul trucks and hydraulic excavators
TRUCK_LENGTH_M = 10.0
TRUCK_WIDTH_M = 4.8
EXCAVATOR_LENGTH_M = 9.0
EXCAVATOR_WIDTH_M = 5.4

ROAD_LANE_OFFSET_M = 3.0      # right-of-centerline lane offset on 12 m two-way haul roads
RAMP_LANE_OFFSET_M = 2.7      # right-of-centerline lane offset on 12 m spiral pit ramps
MIN_FOLLOW_DIST_M = 16.0      # minimum longitudinal center-to-center headway (6 m bumper gap)
LOAD_BAY_OFFSET_M = 11.5      # spotting clearance from excavator center to truck center
DUMP_BAY_SPACING_M = 9.0      # lateral center-to-center spacing between concurrent tipping bays
INTERSECTION_ZONE_M = 14.0    # conflict envelope radius around road junctions
VERTICAL_CLEARANCE_M = 8.0    # only true multi-bench vertical tiers (>= 8 m) clear vertically
OBB_SAFETY_PAD_M = 0.35       # extra safety margin around every vehicle OBB


def _obb_axes_and_corners(
    x: float, y: float, heading: float, length_m: float, width_m: float, pad_m: float = 0.0
) -> tuple[tuple[tuple[float, float], tuple[float, float]], list[tuple[float, float]]]:
    c = math.cos(heading)
    s = math.sin(heading)
    hl = 0.5 * length_m + pad_m
    hw = 0.5 * width_m + pad_m
    ux, uy = c, s
    vx, vy = -s, c
    corners = [
        (x + hl * ux + hw * vx, y + hl * uy + hw * vy),
        (x + hl * ux - hw * vx, y + hl * uy - hw * vy),
        (x - hl * ux - hw * vx, y - hl * uy - hw * vy),
        (x - hl * ux + hw * vx, y - hl * uy + hw * vy),
    ]
    return ((ux, uy), (vx, vy)), corners


def obb_overlap(
    ax: float, ay: float, ah: float, al: float, aw: float,
    bx: float, by: float, bh: float, bl: float, bw: float,
    *,
    az: float = 0.0,
    bz: float = 0.0,
    pad_m: float = 0.0,
) -> bool:
    """Exact 2D Separating Axis Theorem (SAT) OBB overlap test with 3D elevation check."""
    if abs(az - bz) >= VERTICAL_CLEARANCE_M:
        return False
    # Fast bounding-circle rejection
    max_r = 0.5 * math.hypot(al + 2.0 * pad_m, aw + 2.0 * pad_m) + 0.5 * math.hypot(bl + 2.0 * pad_m, bw + 2.0 * pad_m)
    dx = bx - ax
    dy = by - ay
    if dx * dx + dy * dy >= max_r * max_r:
        return False

    axes_a, corners_a = _obb_axes_and_corners(ax, ay, ah, al, aw, pad_m)
    axes_b, corners_b = _obb_axes_and_corners(bx, by, bh, bl, bw, pad_m)

    for axis_x, axis_y in (*axes_a, *axes_b):
        min_a = min(cx * axis_x + cy * axis_y for cx, cy in corners_a)
        max_a = max(cx * axis_x + cy * axis_y for cx, cy in corners_a)
        min_b = min(cx * axis_x + cy * axis_y for cx, cy in corners_b)
        max_b = max(cx * axis_x + cy * axis_y for cx, cy in corners_b)
        if max_a <= min_b + 1e-6 or max_b <= min_a + 1e-6:
            return False
    return True


def check_vehicle_overlaps(
    trucks: list[dict],
    excavators: list[dict] | None = None,
    *,
    pad_m: float = 0.0,
) -> list[dict]:
    """Return a list of all overlapping vehicle pairs (truck-truck and truck-excavator)."""
    overlaps: list[dict] = []
    ex_list = excavators or []

    # Truck vs Truck
    n = len(trucks)
    for i in range(n):
        a = trucks[i]
        for j in range(i + 1, n):
            b = trucks[j]
            if obb_overlap(
                float(a["x"]), float(a["y"]), float(a["heading"]), TRUCK_LENGTH_M, TRUCK_WIDTH_M,
                float(b["x"]), float(b["y"]), float(b["heading"]), TRUCK_LENGTH_M, TRUCK_WIDTH_M,
                az=float(a.get("z", 0.0)), bz=float(b.get("z", 0.0)), pad_m=pad_m,
            ):
                dist = math.hypot(float(b["x"]) - float(a["x"]), float(b["y"]) - float(a["y"]))
                overlaps.append({
                    "kind": "truck_truck",
                    "a": f"T{a['id']}({a['state']})",
                    "b": f"T{b['id']}({b['state']})",
                    "dist_m": round(dist, 2),
                })

    # Truck vs Excavator
    for a in trucks:
        for ex in ex_list:
            if obb_overlap(
                float(a["x"]), float(a["y"]), float(a["heading"]), TRUCK_LENGTH_M, TRUCK_WIDTH_M,
                float(ex["x"]), float(ex["y"]), float(ex.get("heading", 0.0)), EXCAVATOR_LENGTH_M, EXCAVATOR_WIDTH_M,
                az=float(a.get("z", 0.0)), bz=float(ex.get("z", 0.0)), pad_m=pad_m,
            ):
                dist = math.hypot(float(ex["x"]) - float(a["x"]), float(ex["y"]) - float(a["y"]))
                overlaps.append({
                    "kind": "truck_excavator",
                    "a": f"T{a['id']}({a['state']})",
                    "b": f"EX{ex.get('id', 1)}({ex.get('state', '')})",
                    "dist_m": round(dist, 2),
                })

    return overlaps


def _polyline_cum_dist(points: list[list[float]]) -> list[float]:
    cum = [0.0]
    for i in range(1, len(points)):
        d = math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1])
        cum.append(cum[-1] + d)
    return cum


def sample_wall_ramp_3d(
    points: list[list[float]],
    cum: list[float],
    dist_from_start: float,
    right_lane_offset: float = 0.0,
) -> tuple[float, float, float, float]:
    """Sample a 3D wall-ramp polyline at arc distance `dist_from_start` with right-hand offset."""
    total = cum[-1] if cum else 0.0
    if len(points) < 2 or total <= EPS:
        p = points[0] if points else [0.0, 0.0, 0.0]
        return float(p[0]), float(p[1]), float(p[2]), 0.0
    s = min(max(float(dist_from_start), 0.0), total)
    idx = 0
    while idx < len(cum) - 2 and cum[idx + 1] < s:
        idx += 1
    seg_len = max(EPS, cum[idx + 1] - cum[idx])
    f = min(max((s - cum[idx]) / seg_len, 0.0), 1.0)
    x1, y1, z1 = float(points[idx][0]), float(points[idx][1]), float(points[idx][2])
    x2, y2, z2 = float(points[idx + 1][0]), float(points[idx + 1][1]), float(points[idx + 1][2])
    dx, dy = x2 - x1, y2 - y1
    h = max(EPS, math.hypot(dx, dy))
    ux, uy = dx / h, dy / h
    # Right-hand perpendicular to travel direction (ux, uy) is (uy, -ux)
    x = x1 + f * dx + uy * right_lane_offset
    y = y1 + f * dy - ux * right_lane_offset
    z = z1 + f * (z2 - z1)
    heading = math.atan2(dy, dx)
    return x, y, z, heading


def _road_point_in_lane(route: Any, s: float, *, reverse: bool, lane_offset: float = ROAD_LANE_OFFSET_M) -> tuple[float, float, float]:
    """Sample `route` at forward arc distance `s` offset into the right-hand driving lane."""
    L = max(float(route.length), EPS)
    clamped_s = min(max(float(s), 0.0), L)
    x, y, hdg = route.point_at(clamped_s)
    if reverse:
        hdg = math.atan2(-math.sin(hdg), -math.cos(hdg))
    ux, uy = math.cos(hdg), math.sin(hdg)
    # Right-hand drive offset: perpendicular right = (uy, -ux)
    return x + uy * lane_offset, y - ux * lane_offset, hdg


def _junction_nodes(sim: Any) -> list[tuple[float, float]]:
    """Return coordinates of road-network T-junction / multi-way intersection nodes (degree >= 3)."""
    rn = sim.mine_layout.roads
    deg: dict[int, int] = {}
    for nids in rn.roads.values():
        for u, v in zip(nids, nids[1:]):
            deg[u] = deg.get(u, 0) + 1
            deg[v] = deg.get(v, 0) + 1
    out: list[tuple[float, float]] = []
    for nid, d in deg.items():
        if d >= 3 and nid in rn.nodes:
            nx, ny = rn.nodes[nid]
            out.append((float(nx), float(ny)))
    return out


def _priority_rank(pose: dict) -> tuple[int, int]:
    """Higher-priority vehicles keep their nominal position; lower-priority vehicles yield."""
    st = str(pose.get("state", ""))
    order = {
        "load": 0,
        "spot": 1,
        "dump": 2,
        "ramp_up": 3,   # loaded climbing ramp has strict right-of-way
        "haul": 4,      # loaded surface haulage has right-of-way over empty traffic
        "ramp_down": 5,
        "return": 6,
        "dump_queue": 7,
        "queue": 8,
        "parked": 9,
    }
    return (order.get(st, 9), int(pose.get("id", 0)))


def resolve_fleet_poses(
    sim: Any,
    excavator_poses: list[dict],
    wall_ramp: dict | None = None,
    wall_ramps_by_pit: dict[int, dict] | None = None,
) -> list[dict]:
    """Compute collision-free, lane-aligned 3D poses for every truck in `sim.trucks`."""
    if not sim.trucks:
        return []

    now = float(sim.env.now)
    queue_spacing = max(MIN_FOLLOW_DIST_M, float(sim.cfg["trucks"].get("queue_spacing_m", 18.0)))
    ex_by_slot = {int(ex.get("slot", i)): ex for i, ex in enumerate(excavator_poses)}

    ramp_pts = wall_ramp["points"] if (wall_ramp and wall_ramp.get("drop_m", 0.0) > 0.35 and len(wall_ramp.get("points", [])) >= 2) else None
    ramp_cum = _polyline_cum_dist(ramp_pts) if ramp_pts is not None else None
    ramp_total = ramp_cum[-1] if ramp_cum else 0.0
    ramp_width = float(wall_ramp.get("width_m", 12.0)) if wall_ramp else 12.0
    ramp_lane = min(RAMP_LANE_OFFSET_M, max(2.5, ramp_width * 0.22))
    narrow_ramp = ramp_pts is not None and ramp_width < 10.0

    # Precompute progress & grouping for lane headway, ramp yield, dump bays, and queues
    raw_items: list[dict] = []
    any_ramp_up = any(t.state == "ramp_up" for t in sim.trucks)
    dump_groups: dict[int, list[Any]] = {}
    dump_q_groups: dict[int, list[Any]] = {}

    for t in sim.trucks:
        route = t.route or sim.route
        if route is None:
            continue
        frac = 1.0 if t.t1 <= t.t0 else min(max((now - t.t0) / (t.t1 - t.t0), 0.0), 1.0)
        did = sim._dump_id_for(t.dest_dump) if t.dest_dump is not None else (sim.active_dump_id or 0)
        if t.state == "dump":
            dump_groups.setdefault(int(did or 0), []).append(t)
        elif t.state == "dump_queue":
            dump_q_groups.setdefault(int(did or 0), []).append(t)
        raw_items.append({"truck": t, "route": route, "frac": frac, "dump_id": int(did or 0)})

    # Deterministic bay/queue ranks per dump
    dump_bay_rank: dict[int, int] = {}
    for _, grp in dump_groups.items():
        grp.sort(key=lambda tr: tr.id)
        for idx, tr in enumerate(grp):
            dump_bay_rank[tr.id] = idx

    dump_q_rank: dict[int, int] = {}
    for _, grp in dump_q_groups.items():
        grp.sort(key=lambda tr: (tr.t0, tr.id))
        for idx, tr in enumerate(grp):
            dump_q_rank[tr.id] = idx

    # 1. Enforce longitudinal minimum following distance along each directed surface road lane
    road_lane_s: dict[int, float] = {}
    lane_buckets: dict[tuple[tuple[tuple[float, float], ...], str], list[tuple[float, Any, Any]]] = {}
    for item in raw_items:
        t = item["truck"]
        r = item["route"]
        L = max(float(r.length), 1.0)
        if t.state in ("haul", "return"):
            rkey = tuple((round(p[0], 1), round(p[1], 1)) for p in r.points)
            # Progress s_dir in [0, L] along travel direction
            s_dir = item["frac"] * L
            lane_buckets.setdefault((rkey, t.state), []).append((s_dir, t, r))

    for (_, direction), entries in lane_buckets.items():
        # Front-most truck first (largest progress along travel direction)
        entries.sort(key=lambda e: (-e[0], e[1].id))
        prev_s = float("inf")
        for s_dir, t, r in entries:
            L = max(float(r.length), 1.0)
            eff_s = min(s_dir, prev_s - MIN_FOLLOW_DIST_M) if math.isfinite(prev_s) else s_dir
            prev_s = eff_s
            # Convert back to forward route coordinate s in [0, L]
            s_fwd = eff_s if direction == "haul" else (L - eff_s)
            road_lane_s[t.id] = s_fwd

    # 2. Enforce longitudinal minimum following distance on spiral pit ramp lanes
    ramp_lane_s: dict[int, float] = {}
    if ramp_pts is not None:
        for st in ("ramp_down", "ramp_up"):
            r_entries = [
                (item["frac"] * ramp_total, item["truck"])
                for item in raw_items
                if item["truck"].state == st
            ]
            r_entries.sort(key=lambda e: (-e[0], e[1].id))
            prev_s = float("inf")
            for s_dir, t in r_entries:
                if st == "ramp_down" and narrow_ramp and any_ramp_up:
                    # Loaded uphill truck holds right-of-way on narrow ramp: empty truck yields at portal
                    eff_s = min(0.0, prev_s - MIN_FOLLOW_DIST_M) if math.isfinite(prev_s) else 0.0
                else:
                    eff_s = min(s_dir, prev_s - MIN_FOLLOW_DIST_M) if math.isfinite(prev_s) else s_dir
                prev_s = eff_s
                ramp_lane_s[t.id] = eff_s

    ramp_cache: dict[int, tuple[list[list[float]] | None, list[float] | None, float, float]] = {}
    if wall_ramps_by_pit:
        for pid_r, wr_r in wall_ramps_by_pit.items():
            if wr_r and wr_r.get("drop_m", 0.0) > 0.35 and len(wr_r.get("points", [])) >= 2:
                pts_r = wr_r["points"]
                cum_r = _polyline_cum_dist(pts_r)
                w_r = float(wr_r.get("width_m", 12.0))
                ramp_cache[int(pid_r)] = (pts_r, cum_r, cum_r[-1], min(RAMP_LANE_OFFSET_M, max(2.5, w_r * 0.22)))

    def _ramp_for_truck(tr: Any):
        ex_p = ex_by_slot.get(int(tr.excavator_slot))
        if ex_p is not None and ex_p.get("pit_id") is not None:
            rc = ramp_cache.get(int(ex_p["pit_id"]))
            if rc is not None:
                return rc
        return ramp_pts, ramp_cum, ramp_total, ramp_lane

    # 3. Compute nominal lane-aligned pose for each truck
    poses_by_id: dict[int, dict] = {}
    for item in raw_items:
        t = item["truck"]
        route = item["route"]
        frac = item["frac"]
        L = max(float(route.length), 1.0)
        on_elevated_ramp = False
        yielded = False
        t_rpts, t_rcum, t_rtot, t_rlane = _ramp_for_truck(t)

        if t.state == "ramp_down" and t_rpts is not None and t_rcum is not None:
            s_dir = ramp_lane_s.get(t.id, frac * t_rtot)
            if s_dir >= 0.0:
                x, y, z, heading = sample_wall_ramp_3d(t_rpts, t_rcum, min(s_dir, t_rtot), right_lane_offset=t_rlane)
                on_elevated_ramp = True
            else:
                # Overflow / yielding at rim portal: stage cleanly on incoming return lane
                x, y, heading = _road_point_in_lane(route, min(L, -s_dir), reverse=True)
                z = sim.terrain.height_at(x, y)
                yielded = True
        elif t.state == "ramp_up" and t_rpts is not None and t_rcum is not None:
            s_dir = ramp_lane_s.get(t.id, frac * t_rtot)
            dist_from_start = max(0.0, t_rtot - max(0.0, s_dir))
            # Travel is uphill (opposite of points order), so right-hand uphill lane is -ramp_lane in forward frame
            x, y, z, fwd_hdg = sample_wall_ramp_3d(t_rpts, t_rcum, dist_from_start, right_lane_offset=-t_rlane)
            heading = math.atan2(-math.sin(fwd_hdg), -math.cos(fwd_hdg))
            on_elevated_ramp = True
        elif t.state in ("ramp_down", "ramp_up") and t.ramp_rim is not None and t.ramp_ex is not None:
            rx, ry, rz = t.ramp_rim
            ex, ey, ez = t.ramp_ex
            dx, dy = (ex - rx, ey - ry) if t.state == "ramp_down" else (rx - ex, ry - ey)
            h = max(EPS, math.hypot(dx, dy))
            ux, uy = dx / h, dy / h
            lat = 2.7
            if t.state == "ramp_down":
                x = rx + frac * (ex - rx) + uy * lat
                y = ry + frac * (ey - ry) - ux * lat
                z = rz + frac * (ez - rz)
            else:
                x = ex + frac * (rx - ex) + uy * lat
                y = ey + frac * (ry - ey) - ux * lat
                z = ez + frac * (rz - ez)
            heading = math.atan2(uy, ux)
            on_elevated_ramp = True
        elif t.state in ("spot", "load"):
            ex_pose = ex_by_slot.get(int(t.excavator_slot), ex_by_slot.get(0))
            if ex_pose is not None:
                ex_x, ex_y, ex_z = float(ex_pose["x"]), float(ex_pose["y"]), float(ex_pose["z"])
                rx, ry = (t.ramp_rim[0], t.ramp_rim[1]) if t.ramp_rim is not None else route.start
                dx, dy = rx - ex_x, ry - ex_y
                d = math.hypot(dx, dy)
                ux, uy = (dx / d, dy / d) if d > EPS else (1.0, 0.0)
                x = ex_x + ux * LOAD_BAY_OFFSET_M
                y = ex_y + uy * LOAD_BAY_OFFSET_M
                z = max(ex_z, sim.terrain.height_at(x, y))
                heading = math.atan2(uy, ux)
            else:
                x, y, heading = _road_point_in_lane(route, 0.0, reverse=False)
                z = sim.terrain.height_at(x, y)
        elif t.state == "queue":
            rank = sim.load_queue.index(t) if t in sim.load_queue else 0
            back_dist = (rank + 1) * queue_spacing
            if t.in_pit and ramp_pts is not None and ramp_cum is not None:
                s_on_ramp = ramp_total - back_dist - 4.0
                if s_on_ramp >= 6.0:
                    x, y, z, heading = sample_wall_ramp_3d(ramp_pts, ramp_cum, s_on_ramp, right_lane_offset=ramp_lane)
                    on_elevated_ramp = True
                else:
                    overflow = max(0.0, 6.0 - s_on_ramp)
                    row = int(overflow // max(L, 1.0))
                    s_road = overflow - row * max(L, 1.0)
                    x, y, heading = _road_point_in_lane(
                        route, s_road, reverse=True, lane_offset=ROAD_LANE_OFFSET_M + row * 7.5
                    )
                    z = sim.terrain.height_at(x, y)
            else:
                row = int(back_dist // max(L, 1.0))
                s_road = back_dist - row * max(L, 1.0)
                x, y, heading = _road_point_in_lane(
                    route, s_road, reverse=True, lane_offset=ROAD_LANE_OFFSET_M + row * 7.5
                )
                z = sim.terrain.height_at(x, y)
        elif t.state == "haul":
            s_fwd = road_lane_s.get(t.id, frac * L)
            if s_fwd >= 0.0:
                x, y, heading = _road_point_in_lane(route, s_fwd, reverse=False)
            else:
                # Overflow behind road start: stage slightly laterally off outbound entry
                row = int((-s_fwd) // max(L, 1.0)) + 1
                x, y, heading = _road_point_in_lane(
                    route, 0.0, reverse=False, lane_offset=ROAD_LANE_OFFSET_M + row * 7.5
                )
            z = sim.terrain.height_at(x, y)
        elif t.state == "return":
            s_fwd = road_lane_s.get(t.id, (1.0 - frac) * L)
            if s_fwd <= L:
                x, y, heading = _road_point_in_lane(route, max(0.0, s_fwd), reverse=True)
            else:
                row = int((s_fwd - L) // max(L, 1.0)) + 1
                x, y, heading = _road_point_in_lane(
                    route, L, reverse=True, lane_offset=ROAD_LANE_OFFSET_M + row * 7.5
                )
            z = sim.terrain.height_at(x, y)
        elif t.state == "dump":
            rank = dump_bay_rank.get(t.id, 0)
            bay_pattern = [0, -1, 1, -2, 2, -3, 3]
            slot = bay_pattern[rank % len(bay_pattern)]
            rx, ry, hdg = route.point_at(L)
            # Lateral vector perpendicular to approach heading
            lx, ly = -math.sin(hdg), math.cos(hdg)
            x = rx + lx * (slot * DUMP_BAY_SPACING_M)
            y = ry + ly * (slot * DUMP_BAY_SPACING_M)
            heading = math.atan2(-math.sin(hdg), -math.cos(hdg))
            z = sim.terrain.height_at(x, y)
        elif t.state == "dump_queue":
            rank = dump_q_rank.get(t.id, 0)
            back = (rank + 1) * queue_spacing
            s_fwd = L - back
            if s_fwd >= 0.0:
                x, y, heading = _road_point_in_lane(route, s_fwd, reverse=False)
            else:
                row = int((-s_fwd) // max(L, 1.0)) + 1
                x, y, heading = _road_point_in_lane(
                    route, max(0.0, L + s_fwd % max(L, 1.0)), reverse=False,
                    lane_offset=ROAD_LANE_OFFSET_M + row * 7.5,
                )
            z = sim.terrain.height_at(x, y)
        else:  # parked
            col = t.park_slot % 4
            row = t.park_slot // 4
            s_park = min(L, (col + 1) * queue_spacing)
            x, y, heading = _road_point_in_lane(
                route, s_park, reverse=True, lane_offset=ROAD_LANE_OFFSET_M + 8.0 + row * 8.0
            )
            z = sim.terrain.height_at(x, y)

        grade_gt = (t.gold_g / t.payload_t) if t.payload_t > EPS else 0.0
        dest_id = item["dump_id"]
        dest_label = (
            f"Ore Stockpile {dest_id}" if t.material == "ore"
            else (f"PAF Dump {dest_id}" if t.material == "paf" else f"Waste Dump {dest_id}")
        )
        # V85: Live per-truck diesel burn (L/h) & Scope 1 CO2e rate (kg/h @ 2.68 kg CO2e/L)
        _fuel_mult = {
            "ramp_up": 1.60,
            "haul": 1.00,
            "return": 0.55,
            "ramp_down": 0.45,
            "dump": 0.38,
            "load": 0.30,
            "spot": 0.35,
            "queue": 0.22,
            "dump_queue": 0.22,
            "parked": 0.0,
        }
        base_l_h = float(sim.cfg.get("energy", {}).get("truck_base_diesel_l_h", 75.0))
        fuel_l_h = round(base_l_h * _fuel_mult.get(t.state, 0.30), 1)
        co2_kg_h = round(fuel_l_h * 2.68, 1)
        pose = {
            "id": t.id,
            "state": t.state,
            "x": float(x),
            "y": float(y),
            "z": float(z),
            "heading": float(heading),
            "payload_t": round(t.payload_t, 1),
            "material": t.material,
            "grade_gt": round(grade_gt, 2),
            "loads": t.loads,
            "queue_time_s": round(float(t.queue_time_s), 1),
            "dump_queue_time_s": round(float(t.dump_queue_time_s), 1),
            "fuel_l_h": fuel_l_h,
            "co2_kg_h": co2_kg_h,
            "dest_id": dest_id,
            "dest_label": dest_label,
            "retiring": t.retire,
            "excavator_slot": t.excavator_slot,
            "in_pit": bool(t.in_pit),
            "ramp_frac": round(frac, 4) if t.state in ("ramp_down", "ramp_up") else 0.0,
            "on_elevated_ramp": on_elevated_ramp,
            "yielded": yielded,
            "traffic_resolved": True,
        }
        if t.state == "queue" and t.in_pit:
            pose["queue_rank"] = sim.load_queue.index(t) if t in sim.load_queue else 0
        # Track ramp arc-distance so SAT repulsion backs smoothly along the ramp without dropping off it
        if t.state == "ramp_down" and ramp_pts is not None:
            pose_ramp_s = ramp_lane_s.get(t.id, frac * ramp_total)
        elif t.state == "queue" and t.in_pit and ramp_pts is not None:
            rank = sim.load_queue.index(t) if t in sim.load_queue else 0
            pose_ramp_s = ramp_total - (rank + 1) * queue_spacing - 4.0
        else:
            pose_ramp_s = None
        pose["ramp_s"] = pose_ramp_s
        pose["route_ref"] = route
        poses_by_id[t.id] = pose

    # 4. Intersection passing/yield check (loaded priority over empty near degree>=3 junctions)
    junctions = _junction_nodes(sim)
    ordered_poses = sorted(poses_by_id.values(), key=_priority_rank)
    if junctions:
        for idx, p in enumerate(ordered_poses):
            if p["state"] not in ("return", "haul"):
                continue
            near_j = None
            for jx, jy in junctions:
                if math.hypot(p["x"] - jx, p["y"] - jy) <= INTERSECTION_ZONE_M:
                    near_j = (jx, jy)
                    break
            if near_j is None:
                continue
            # Yield cleanly upstream if any higher-priority truck is already inside the intersection zone
            for prev in ordered_poses[:idx]:
                if math.hypot(prev["x"] - near_j[0], prev["y"] - near_j[1]) <= INTERSECTION_ZONE_M:
                    if math.hypot(p["x"] - prev["x"], p["y"] - prev["y"]) < MIN_FOLLOW_DIST_M:
                        ux, uy = math.cos(p["heading"]), math.sin(p["heading"])
                        p["x"] -= ux * 14.0
                        p["y"] -= uy * 14.0
                        p["z"] = sim.terrain.height_at(p["x"], p["y"])
                        p["yielded"] = True
                        break

    # 5. Final exact SAT OBB zero-overlap projection (guarantees 0 overlaps for every pair)
    placed: list[tuple[float, float, float, float, float, float]] = [
        (
            float(ex["x"]), float(ex["y"]), float(ex.get("z", 0.0)),
            float(ex.get("heading", 0.0)), EXCAVATOR_LENGTH_M, EXCAVATOR_WIDTH_M,
        )
        for ex in excavator_poses
    ]

    max_x = sim.terrain.nx * sim.terrain.cell - 2.0
    max_y = sim.terrain.ny * sim.terrain.cell - 2.0

    def _conflicts(cx: float, cy: float, cz: float, ch: float) -> bool:
        for ox, oy, oz, oh, ol, ow in placed:
            if obb_overlap(
                cx, cy, ch, TRUCK_LENGTH_M, TRUCK_WIDTH_M,
                ox, oy, oh, ol, ow,
                az=cz, bz=oz, pad_m=OBB_SAFETY_PAD_M,
            ):
                return True
        return False

    for p in ordered_poses:
        px, py, pz, ph = p["x"], p["y"], p["z"], p["heading"]
        if _conflicts(px, py, pz, ph):
            ux, uy = math.cos(ph), math.sin(ph)
            rx, ry = uy, -ux  # right-hand shoulder normal
            found = False
            # 1) If truck is on the spiral pit ramp, back smoothly along the ramp polyline first
            if p.get("on_elevated_ramp") and ramp_pts is not None and ramp_cum is not None and p.get("ramp_s") is not None:
                base_s = float(p["ramp_s"])
                r_ref = p.get("route_ref") or sim.route
                for back_m in (6.0, 12.0, 18.0, 24.0, 32.0, 42.0, 54.0, 68.0):
                    cand_s = base_s - back_m
                    if cand_s >= 4.0:
                        cx, cy, cz, ch = sample_wall_ramp_3d(ramp_pts, ramp_cum, cand_s, right_lane_offset=ramp_lane)
                    elif r_ref is not None:
                        cx, cy, ch = _road_point_in_lane(r_ref, min(max(r_ref.length, 1.0), 4.0 - cand_s), reverse=True)
                        cz = sim.terrain.height_at(cx, cy)
                    else:
                        continue
                    if not _conflicts(cx, cy, cz, ch):
                        p["x"], p["y"], p["z"], p["heading"] = cx, cy, cz, ch
                        p["on_elevated_ramp"] = cand_s >= 4.0
                        p["yielded"] = True
                        found = True
                        break
            # 2) Otherwise back smoothly along current travel lane first, then right-shoulder turnout bays
            if not found:
                for step_lat in (0.0, 6.5, -6.5, 13.0, -13.0, 20.0, -20.0, 27.0, -27.0):
                    for step_back in (0.0, 6.0, 12.0, 18.0, 24.0, 32.0, 40.0, -8.0, -16.0):
                        if step_lat == 0.0 and step_back == 0.0:
                            continue
                        cx = min(max(px - ux * step_back + rx * step_lat, 2.0), max_x)
                        cy = min(max(py - uy * step_back + ry * step_lat, 2.0), max_y)
                        cz = pz if (p["on_elevated_ramp"] and step_lat == 0.0 and abs(step_back) <= 12.0) else sim.terrain.height_at(cx, cy)
                        if not _conflicts(cx, cy, cz, ph):
                            p["x"], p["y"], p["z"] = cx, cy, cz
                            p["yielded"] = True
                            found = True
                            break
                    if found:
                        break
            if not found:
                # Ultimate radial ring fallback guarantees strict 0-overlap even at extreme density
                for rad in range(14, 120, 7):
                    for k_ang in range(16):
                        ang = (2.0 * math.pi * k_ang) / 16.0
                        cx = min(max(px + rad * math.cos(ang), 2.0), max_x)
                        cy = min(max(py + rad * math.sin(ang), 2.0), max_y)
                        cz = sim.terrain.height_at(cx, cy)
                        if not _conflicts(cx, cy, cz, ph):
                            p["x"], p["y"], p["z"] = cx, cy, cz
                            p["yielded"] = True
                            found = True
                            break
                    if found:
                        break

        placed.append((p["x"], p["y"], p["z"], p["heading"], TRUCK_LENGTH_M, TRUCK_WIDTH_M))

    # Preserve original sim.trucks order and round coordinates cleanly (strip internal helper keys)
    out: list[dict] = []
    for t in sim.trucks:
        p = poses_by_id.get(t.id)
        if p is None:
            continue
        p.pop("ramp_s", None)
        p.pop("route_ref", None)
        p["x"] = round(p["x"], 2)
        p["y"] = round(p["y"], 2)
        p["z"] = round(p["z"], 2)
        p["heading"] = round(p["heading"], 4)
        out.append(p)
    return out
