"""3D terrain-aware, grade-limited, obstacle-avoiding haul road auto-router.

Automatically designs an engineered mine haul road network connecting Pits to every
Topsoil Pile, Waste Dump, Ore Stockpile, and PAF Dump:
- Uses 16-connected A* on a 5 m terrain grid over ``Terrain.heights``
- Penalizes grades steeper than ``max_grade`` (default 10%) so routes naturally
  contour and switchback across valley slopes instead of climbing straight up cliffs
- Strictly avoids crossing facility footprints (Pits, Dumps, Plants, TSFs, Water Ponds)
- Shares a common trunk spine via road-corridor cost discounts so multiple destinations
  merge into clean T-junctions instead of parallel spaghetti roads
"""
from __future__ import annotations

import heapq
import math
from typing import Sequence

import numpy as np

from .layout import MineLayout
from .terrain import EPS, Terrain

# 16-connected grid offsets (cardinal, diagonal, and knight moves for smooth natural road curves)
_NEIGHBORS_16: tuple[tuple[int, int, float], ...] = (
    (1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
    (1, 1, math.sqrt(2.0)), (1, -1, math.sqrt(2.0)),
    (-1, 1, math.sqrt(2.0)), (-1, -1, math.sqrt(2.0)),
    (2, 1, math.sqrt(5.0)), (2, -1, math.sqrt(5.0)),
    (-2, 1, math.sqrt(5.0)), (-2, -1, math.sqrt(5.0)),
    (1, 2, math.sqrt(5.0)), (-1, 2, math.sqrt(5.0)),
    (1, -2, math.sqrt(5.0)), (-1, -2, math.sqrt(5.0)),
)


def _point_in_rect(x: float, y: float, rect: tuple[float, float, float, float], margin: float = 0.0) -> bool:
    x0, y0, w, l = rect
    return (x0 - margin) <= x <= (x0 + w + margin) and (y0 - margin) <= y <= (y0 + l + margin)


def _segment_point_dist(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    vx, vy = bx - ax, by - ay
    l2 = vx * vx + vy * vy
    if l2 <= EPS:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / l2))
    return math.hypot(px - (ax + t * vx), py - (ay + t * vy))


def _douglas_peucker(pts: list[tuple[float, float]], tol: float) -> list[tuple[float, float]]:
    if len(pts) <= 2:
        return list(pts)
    ax, ay = pts[0]
    bx, by = pts[-1]
    best_d = -1.0
    best_i = 0
    for i in range(1, len(pts) - 1):
        d = _segment_point_dist(pts[i][0], pts[i][1], ax, ay, bx, by)
        if d > best_d:
            best_d = d
            best_i = i
    if best_d > tol:
        left = _douglas_peucker(pts[: best_i + 1], tol)
        right = _douglas_peucker(pts[best_i:], tol)
        return left[:-1] + right
    return [pts[0], pts[-1]]


def _rect_portals(
    rect: tuple[float, float, float, float],
    offset_m: float,
    max_x: float,
    max_y: float,
) -> list[tuple[float, float]]:
    x0, y0, w, l = rect
    cx, cy = x0 + 0.5 * w, y0 + 0.5 * l
    cands = [
        (x0 + w + offset_m, cy),  # East
        (x0 - offset_m, cy),      # West
        (cx, y0 + l + offset_m),  # North
        (cx, y0 - offset_m),      # South
    ]
    return [
        (px, py)
        for px, py in cands
        if 3.0 <= px <= max_x - 3.0 and 3.0 <= py <= max_y - 3.0
    ]


def evaluate_road_profile(
    terrain: Terrain,
    points: Sequence[Sequence[float]],
) -> dict:
    """Measure total 2D length, max grade %, and avg grade % along a haul road polyline."""
    if len(points) < 2:
        return {"length_m": 0.0, "max_grade_pct": 0.0, "avg_grade_pct": 0.0}
    total_len = 0.0
    total_abs_dz = 0.0
    max_grade = 0.0
    for a, b in zip(points[:-1], points[1:]):
        ax, ay = float(a[0]), float(a[1])
        bx, by = float(b[0]), float(b[1])
        seg = math.hypot(bx - ax, by - ay)
        if seg <= EPS:
            continue
        total_len += seg
        n_sub = max(1, int(math.ceil(seg / 5.0)))
        for s in range(n_sub):
            u0, u1 = s / n_sub, (s + 1) / n_sub
            z0 = terrain.height_at(ax + u0 * (bx - ax), ay + u0 * (by - ay))
            z1 = terrain.height_at(ax + u1 * (bx - ax), ay + u1 * (by - ay))
            sub_len = seg / n_sub
            dz = abs(z1 - z0)
            total_abs_dz += dz
            g = dz / max(sub_len, EPS)
            if g > max_grade:
                max_grade = g
    avg_grade = (total_abs_dz / total_len) if total_len > EPS else 0.0
    return {
        "length_m": round(total_len, 1),
        "max_grade_pct": round(max_grade * 100.0, 1),
        "avg_grade_pct": round(avg_grade * 100.0, 1),
    }


def _collect_obstacle_rects(layout: MineLayout) -> list[tuple[float, float, float, float]]:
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


def _rasterize_roads(
    gx: int,
    gy: int,
    step_m: float,
    segments: list[tuple[tuple[float, float], tuple[float, float]]],
    radius_m: float = 7.5,
) -> np.ndarray:
    mask = np.zeros((gy, gx), dtype=bool)
    if not segments:
        return mask
    xs = (np.arange(gx) + 0.5) * step_m
    ys = (np.arange(gy) + 0.5) * step_m
    r2 = radius_m * radius_m
    for (ax, ay), (bx, by) in segments:
        min_i = max(0, int((min(ax, bx) - radius_m) / step_m))
        max_i = min(gx - 1, int((max(ax, bx) + radius_m) / step_m) + 1)
        min_j = max(0, int((min(ay, by) - radius_m) / step_m))
        max_j = min(gy - 1, int((max(ay, by) + radius_m) / step_m) + 1)
        vx, vy = bx - ax, by - ay
        l2 = vx * vx + vy * vy
        for j in range(min_j, max_j + 1):
            py = float(ys[j])
            for i in range(min_i, max_i + 1):
                if mask[j, i]:
                    continue
                px = float(xs[i])
                if l2 <= EPS:
                    d2 = (px - ax) ** 2 + (py - ay) ** 2
                else:
                    t = max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / l2))
                    d2 = (px - (ax + t * vx)) ** 2 + (py - (ay + t * vy)) ** 2
                if d2 <= r2:
                    mask[j, i] = True
    return mask


def route_between_portals(
    terrain: Terrain,
    start_xy: tuple[float, float],
    end_xy: tuple[float, float],
    obstacle_rects: list[tuple[float, float, float, float]],
    existing_road_segments: list[tuple[tuple[float, float], tuple[float, float]]] | None = None,
    max_grade: float = 0.10,
    step_m: float = 5.0,
    margin_m: float = 3.0,
) -> list[list[float]] | None:
    """Compute a smooth, grade-limited, obstacle-avoiding road polyline between two map points."""
    max_x = terrain.nx * terrain.cell
    max_y = terrain.ny * terrain.cell
    gx = max(4, int(round(max_x / step_m)))
    gy = max(4, int(round(max_y / step_m)))

    def to_grid(x: float, y: float) -> tuple[int, int]:
        return (
            min(max(int(x / step_m), 0), gx - 1),
            min(max(int(y / step_m), 0), gy - 1),
        )

    def to_world(i: int, j: int) -> tuple[float, float]:
        return ((i + 0.5) * step_m, (j + 0.5) * step_m)

    si, sj = to_grid(*start_xy)
    ei, ej = to_grid(*end_xy)

    # Sample coarse terrain elevations
    xs = (np.arange(gx) + 0.5) * step_m
    ys = (np.arange(gy) + 0.5) * step_m
    ii_src = np.clip((xs / terrain.cell).astype(np.int64), 0, terrain.nx - 1)
    jj_src = np.clip((ys / terrain.cell).astype(np.int64), 0, terrain.ny - 1)
    z_grid = terrain.heights[np.ix_(jj_src, ii_src)]

    # Build obstacle mask (clearing immediate start/end portal cells)
    blocked = np.zeros((gy, gx), dtype=bool)
    for rx, ry, rw, rl in obstacle_rects:
        i0 = max(0, int((rx - margin_m) / step_m))
        i1 = min(gx, int(math.ceil((rx + rw + margin_m) / step_m)))
        j0 = max(0, int((ry - margin_m) / step_m))
        j1 = min(gy, int(math.ceil((ry + rl + margin_m) / step_m)))
        if i1 > i0 and j1 > j0:
            blocked[j0:j1, i0:i1] = True
    blocked[sj, si] = False
    blocked[ej, ei] = False

    # Existing road spine bonus (0.38x cost strictly along existing road cells encourages clean T-junctions
    # instead of parallel roads offset by 5-7 m that overwrite each other's graded benches)
    road_bonus = _rasterize_roads(gx, gy, step_m, existing_road_segments or [], radius_m=3.2)

    # 16-connected A* search
    mg = max(0.03, float(max_grade))
    start_node = sj * gx + si
    end_node = ej * gx + ei
    g_score = np.full(gx * gy, np.inf, dtype=np.float64)
    g_score[start_node] = 0.0
    came_from = np.full(gx * gy, -1, dtype=np.int64)
    closed = np.zeros(gx * gy, dtype=bool)

    h0 = math.hypot(ei - si, ej - sj) * step_m * 0.35
    heap: list[tuple[float, int]] = [(h0, start_node)]

    found = False
    while heap:
        _, cur = heapq.heappop(heap)
        if cur == end_node:
            found = True
            break
        if closed[cur]:
            continue
        closed[cur] = True
        cj, ci = divmod(cur, gx)
        cz = float(z_grid[cj, ci])
        cg = float(g_score[cur])
        prev = int(came_from[cur])
        if prev != -1:
            pj, pi = divmod(prev, gx)
            pdx, pdy = ci - pi, cj - pj
            plen = math.hypot(pdx, pdy)
        else:
            pdx = pdy = 0
            plen = 0.0

        for di, dj, d_cells in _NEIGHBORS_16:
            ni, nj = ci + di, cj + dj
            if ni < 0 or ni >= gx or nj < 0 or nj >= gy:
                continue
            if blocked[nj, ni]:
                continue
            # Prevent knight/diagonal jumps from slicing across thin obstacle corners
            if abs(di) > 1 or abs(dj) > 1 or (di != 0 and dj != 0):
                mi, mj = ci + (di // 2 if abs(di) == 2 else di), cj + (dj // 2 if abs(dj) == 2 else dj)
                if blocked[mj, ci] and blocked[cj, mi]:
                    continue
                if abs(di) == 2 and blocked[cj, ci + (1 if di > 0 else -1)]:
                    continue
                if abs(dj) == 2 and blocked[cj + (1 if dj > 0 else -1), ci]:
                    continue

            nb = nj * gx + ni
            if closed[nb]:
                continue
            dh = d_cells * step_m
            dz = abs(float(z_grid[nj, ni]) - cz)
            grade = dz / dh
            if grade <= mg:
                grade_mult = 1.0 + 3.0 * (grade / mg) ** 2
            else:
                # C0-continuous above max_grade so gentle 10.5% slopes don't trigger micro-sawtooth hairpins,
                # while steep slopes (>12-15%) still incur heavy detour penalties.
                over = (grade - mg) / mg
                grade_mult = 4.0 + 35.0 * over + 60.0 * (over * over)
            spine_mult = 0.38 if road_bonus[nj, ni] else 1.0
            turn_cost = 0.0
            if plen > 0.0:
                cos_a = (pdx * di + pdy * dj) / (plen * d_cells)
                if cos_a < 0.85:
                    # Penalize tight zig-zag / micro-hairpin reversals so haul roads form
                    # clean, sweeping contours & wide switchbacks (min truck turning radius).
                    turn_cost = (0.85 - cos_a) * 45.0
            step_cost = dh * grade_mult * spine_mult + turn_cost
            ng = cg + step_cost
            if ng < float(g_score[nb]):
                g_score[nb] = ng
                came_from[nb] = cur
                # Admissible heuristic scaled by minimum spine multiplier (0.35)
                h = math.hypot(ei - ni, ej - nj) * step_m * 0.35
                heapq.heappush(heap, (ng + h, nb))

    if not found:
        return None

    # Reconstruct polyline & simplify with Douglas-Peucker
    raw_pts: list[tuple[float, float]] = []
    cur = end_node
    while cur != -1:
        cj, ci = divmod(int(cur), gx)
        raw_pts.append(to_world(ci, cj))
        cur = int(came_from[cur])
    raw_pts.reverse()
    raw_pts[0] = (float(start_xy[0]), float(start_xy[1]))
    raw_pts[-1] = (float(end_xy[0]), float(end_xy[1]))

    simp = _douglas_peucker(raw_pts, tol=2.2)
    # Remove micro-hairpins when a direct shortcut stays clear of obstacles and respects max_grade
    def _seg_clear_and_gentle(pa: tuple[float, float], pb: tuple[float, float], max_g: float) -> bool:
        seg_l = math.hypot(pb[0] - pa[0], pb[1] - pa[1])
        if seg_l <= EPS:
            return True
        n_chk = max(2, int(math.ceil(seg_l / 3.0)))
        for s in range(1, n_chk):
            u = s / n_chk
            px = pa[0] + u * (pb[0] - pa[0])
            py = pa[1] + u * (pb[1] - pa[1])
            if any(_point_in_rect(px, py, r, margin=margin_m * 0.5) for r in obstacle_rects):
                return False
        n_g = max(1, int(math.ceil(seg_l / 5.0)))
        for s in range(n_g):
            u0, u1 = s / n_g, (s + 1) / n_g
            z0 = terrain.height_at(pa[0] + u0 * (pb[0] - pa[0]), pa[1] + u0 * (pb[1] - pa[1]))
            z1 = terrain.height_at(pa[0] + u1 * (pb[0] - pa[0]), pa[1] + u1 * (pb[1] - pa[1]))
            if abs(z1 - z0) / (seg_l / n_g) > max_g:
                return False
        return True

    smoothed: list[tuple[float, float]] = [simp[0]]
    idx_s = 0
    while idx_s < len(simp) - 1:
        nxt = idx_s + 1
        # Look ahead up to 4 vertices to iron out micro-sawtooth kinks
        for cand in range(min(len(simp) - 1, idx_s + 4), idx_s + 1, -1):
            if _seg_clear_and_gentle(simp[idx_s], simp[cand], mg * 1.05):
                nxt = cand
                break
        smoothed.append(simp[nxt])
        idx_s = nxt

    # Remove any redundant near-duplicate points
    cleaned: list[list[float]] = [[round(smoothed[0][0], 1), round(smoothed[0][1], 1)]]
    for px, py in smoothed[1:]:
        if math.hypot(px - cleaned[-1][0], py - cleaned[-1][1]) >= 2.0:
            cleaned.append([round(px, 1), round(py, 1)])
    if len(cleaned) < 2:
        cleaned.append([round(end_xy[0], 1), round(end_xy[1], 1)])
    return cleaned


def plan_auto_haul_roads(
    terrain: Terrain,
    layout: MineLayout,
    cfg: dict,
    pit_id: int | None = None,
    dump_ids: list[int] | None = None,
) -> list[dict]:
    """Design grade-limited, obstacle-free haul roads connecting unconnected Pit <-> Dump/Pile pairs.

    Shares existing road corridors & newly planned trunk spines automatically so the whole mine
    gets a clean, cohesive civil-engineered haul road network.
    """
    if not layout.pits or not layout.dumps:
        return []

    roads_cfg = cfg.get("roads", {})
    offset_m = float(roads_cfg.get("loading_offset_m", 5.0))
    max_grade = float(roads_cfg.get("max_grade", 0.10))
    max_x = terrain.nx * terrain.cell
    max_y = terrain.ny * terrain.cell

    target_pids = [pit_id] if pit_id is not None else sorted(layout.pits.keys())
    target_dids = sorted(dump_ids) if dump_ids is not None else sorted(layout.dumps.keys())

    obstacles = _collect_obstacle_rects(layout)

    # Collect existing road segments so new routes merge onto shared trunk spines
    existing_segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for nids in layout.roads.roads.values():
        for a, b in zip(nids[:-1], nids[1:]):
            if a in layout.roads.nodes and b in layout.roads.nodes:
                existing_segs.append((layout.roads.nodes[a], layout.roads.nodes[b]))

    # Order dumps so non-topsoil main haul destinations (Waste, Ore, PAF) build the primary spine
    # cleanly first, and Topsoil Pile connects cleanly from its nearest pit side
    ordered_dids = sorted(
        target_dids,
        key=lambda d: (1 if layout.dumps[d].kind == "topsoil" else 0, d),
    )

    planned: list[dict] = []
    for pid in target_pids:
        if pid not in layout.pits:
            continue
        pit = layout.pits[pid]
        pit_portals = [
            pt for pt in _rect_portals(pit.rect, offset_m, max_x, max_y)
            if not any(_point_in_rect(pt[0], pt[1], r, margin=1.5) for r in obstacles)
        ]
        if not pit_portals:
            pit_portals = _rect_portals(pit.rect, offset_m, max_x, max_y)

        # Remember preferred main haul portal on this pit & trunk vertices already reachable from pid
        primary_pit_portal: tuple[float, float] | None = layout.loading_points.get(pid)
        trunk_vertices: list[tuple[float, float]] = []

        for did in ordered_dids:
            if did not in layout.dumps:
                continue
            # Skip if already connected by an existing road
            if layout.route_between(pid, did) is not None:
                continue
            dump = layout.dumps[did]
            dump_portals = [
                pt for pt in _rect_portals(dump.rect, offset_m, max_x, max_y)
                if not any(_point_in_rect(pt[0], pt[1], r, margin=1.5) for r in obstacles)
            ]
            if not dump_portals:
                dump_portals = _rect_portals(dump.rect, offset_m, max_x, max_y)

            # Pick best (start_point, dump_portal) pair: include direct pit portals AND nearest
            # reachable trunk vertices (so secondary dumps branch cleanly via T-junctions instead of
            # duplicating parallel switchbacks!)
            dcx = dump.rect[0] + 0.5 * dump.rect[2]
            dcy = dump.rect[1] + 0.5 * dump.rect[3]
            pcx = pit.rect[0] + 0.5 * pit.rect[2]
            pcy = pit.rect[1] + 0.5 * pit.rect[3]

            cand_pit_pts = list(pit_portals)
            if dump.kind != "topsoil" and primary_pit_portal is not None:
                same_side = (
                    (primary_pit_portal[0] - pcx) * (dcx - pcx)
                    + (primary_pit_portal[1] - pcy) * (dcy - pcy)
                ) >= -100.0
                if same_side:
                    cand_pit_pts = [primary_pit_portal] + [p for p in pit_portals if p != primary_pit_portal]

            cand_starts: list[tuple[float, float]] = list(cand_pit_pts[:2])
            if trunk_vertices:
                # Add up to 2 closest trunk vertices (at least 10 m clear of dump) as T-junction candidates
                near_trunk = sorted(
                    (
                        (math.hypot(tx - dcx, ty - dcy), (tx, ty))
                        for tx, ty in trunk_vertices
                        if not any(_point_in_rect(tx, ty, r, margin=1.0) for r in obstacles)
                    ),
                    key=lambda item: item[0],
                )
                for _, tv in near_trunk[:2]:
                    if all(math.hypot(tv[0] - s[0], tv[1] - s[1]) > 5.0 for s in cand_starts):
                        cand_starts.append(tv)

            pairs = [
                (math.hypot(sp[0] - ep[0], sp[1] - ep[1]), sp, ep)
                for sp in cand_starts
                for ep in dump_portals
            ]
            pairs.sort(key=lambda item: item[0])

            best_pts: list[list[float]] | None = None
            best_prof: dict | None = None
            for _, sp, ep in pairs[:5]:
                pts = route_between_portals(
                    terrain, sp, ep, obstacles, existing_segs, max_grade=max_grade,
                )
                if pts is None:
                    continue
                prof = evaluate_road_profile(terrain, pts)
                if best_pts is None or (
                    prof["max_grade_pct"] <= max_grade * 100.0 + 1.0
                    and (best_prof["max_grade_pct"] > max_grade * 100.0 + 1.0 or prof["length_m"] < best_prof["length_m"])
                ):
                    best_pts = pts
                    best_prof = prof
                    if prof["max_grade_pct"] <= max_grade * 100.0 + 0.5:
                        break

            if best_pts is None or best_prof is None:
                continue

            for a, b in zip(best_pts[:-1], best_pts[1:]):
                existing_segs.append(((a[0], a[1]), (b[0], b[1])))
            for pt in best_pts:
                trunk_vertices.append((float(pt[0]), float(pt[1])))
            if dump.kind != "topsoil" and primary_pit_portal is None:
                primary_pit_portal = (best_pts[0][0], best_pts[0][1])

            label = (
                f"Topsoil Pile {did}" if dump.kind == "topsoil"
                else (f"Ore Stockpile {did}" if dump.kind == "ore"
                      else (f"PAF Dump {did}" if dump.waste_class == "paf" else f"Waste Dump {did}"))
            )
            planned.append({
                "pit_id": pid,
                "dump_id": did,
                "label": f"Pit {pid} -> {label}",
                "points": best_pts,
                **best_prof,
            })

    return planned
