"""Terrain heightmap, excavation (pit) and placement (dump) on a NumPy grid.

Grid convention: heights[j, i] is the elevation of the cell whose centre is at
x = (i + 0.5) * cell, y = (j + 0.5) * cell. Flat index = j * nx + i.
Every cell is a vertical prism, so the volume of a height change dz in one
cell is dz * cell**2. That makes volume bookkeeping exact.
"""
from __future__ import annotations

import math

import numpy as np

EPS = 1e-9


class Terrain:
    def __init__(self, width_m: float, length_m: float, cell_size_m: float, ground_elevation_m: float):
        self.cell = float(cell_size_m)
        self.nx = int(round(width_m / self.cell))
        self.ny = int(round(length_m / self.cell))
        self._heights = np.full((self.ny, self.nx), float(ground_elevation_m), dtype=np.float64)
        self._flat = self._heights.reshape(-1)
        self.original = self._heights.copy()
        self.blasted = np.zeros(self.ny * self.nx, dtype=bool)
        self._dirty_mask = np.zeros(self.ny * self.nx, dtype=bool)
        self._has_dirty: bool = False
        self._dirty_blasted: set[int] = set()

    @property
    def heights(self) -> np.ndarray:
        return self._heights

    @heights.setter
    def heights(self, arr: np.ndarray) -> None:
        self._heights = arr
        self._flat = arr.reshape(-1)

    @classmethod
    def from_config(cls, cfg: dict) -> "Terrain":
        t = cfg["terrain"]
        obj = cls(t["width_m"], t["length_m"], t["cell_size_m"], t["ground_elevation_m"])
        dem_path = str(t.get("dem_path", "") or "").strip()
        if dem_path:
            from .dem import load_dem

            heights = load_dem(dem_path, obj.nx, obj.ny)
            obj.heights = heights
            obj.original = heights.copy()
        return obj

    # --- geometry helpers -------------------------------------------------
    @property
    def cell_area(self) -> float:
        return self.cell * self.cell

    @property
    def flat(self) -> np.ndarray:
        """Writable 1-D view of the height grid."""
        return self._flat

    def cell_center(self, idx: int) -> tuple[float, float]:
        j, i = divmod(int(idx), self.nx)
        return (i + 0.5) * self.cell, (j + 0.5) * self.cell

    def cells_in_rect(self, x0: float, y0: float, width: float, length: float) -> np.ndarray:
        """Flat indices of cells whose centres fall inside the rectangle."""
        i0 = max(0, int(math.ceil(x0 / self.cell - 0.5)))
        i1 = min(self.nx, int(math.ceil((x0 + width) / self.cell - 0.5)))
        j0 = max(0, int(math.ceil(y0 / self.cell - 0.5)))
        j1 = min(self.ny, int(math.ceil((y0 + length) / self.cell - 0.5)))
        if i1 <= i0 or j1 <= j0:
            return np.empty(0, dtype=np.int64)
        jj, ii = np.meshgrid(np.arange(j0, j1), np.arange(i0, i1), indexing="ij")
        return (jj * self.nx + ii).ravel().astype(np.int64)

    def height_at(self, x: float, y: float) -> float:
        i = min(max(int(x / self.cell), 0), self.nx - 1)
        j = min(max(int(y / self.cell), 0), self.ny - 1)
        return float(self.heights[j, i])

    def volume_change(self, cells: np.ndarray | None = None) -> float:
        """Net volume (m3) added (+) or removed (-) relative to the original surface."""
        diff = self.heights - self.original
        if cells is not None:
            diff = diff.reshape(-1)[cells]
        return float(diff.sum() * self.cell_area)

    # --- civil earthworks grading for non-flat terrain -------------------
    def grade_pad(
        self,
        x0: float,
        y0: float,
        width: float,
        length: float,
        skirt_m: float = 6.0,
        exclude_rects: list[tuple[float, float, float, float]] | None = None,
    ) -> dict:
        """Grade a balanced cut-and-fill level work pad on sloped terrain with smooth tie-in slopes.

        No-op on flat terrain (relief <= 0.15 m). Updates ``original`` on graded cells so subsequent
        dump/tailings volume accounting remains exact (0.0 m3 balance error).
        """
        cells = self.cells_in_rect(x0, y0, width, length)
        if cells.size == 0:
            return {"graded": False, "pad_z": 0.0, "cut_m3": 0.0, "fill_m3": 0.0}
        flat = self.flat
        orig_flat = self.original.reshape(-1)
        z_in = flat[cells]
        pad_z = float(z_in.mean())
        relief = float(z_in.max() - z_in.min())
        if relief <= 0.15:
            return {"graded": False, "pad_z": round(pad_z, 2), "cut_m3": 0.0, "fill_m3": 0.0}

        area = self.cell_area
        diff_in = z_in - pad_z
        cut_m3 = float(np.maximum(diff_in, 0.0).sum() * area)
        fill_m3 = float(np.maximum(-diff_in, 0.0).sum() * area)

        for idx in cells:
            i_idx = int(idx)
            self.set_flat(i_idx, pad_z)
            orig_flat[i_idx] = pad_z

        # Smooth cut/fill transition skirt tying the level pad cleanly into the surrounding hillside
        sk = max(0.0, float(skirt_m))
        if sk > 0.5:
            outer = self.cells_in_rect(x0 - sk, y0 - sk, width + 2.0 * sk, length + 2.0 * sk)
            excl = exclude_rects or []
            j, i = np.divmod(outer, self.nx)
            cx = (i + 0.5) * self.cell
            cy = (j + 0.5) * self.cell
            dx = np.maximum(np.maximum(x0 - cx, 0.0), cx - (x0 + width))
            dy = np.maximum(np.maximum(y0 - cy, 0.0), cy - (y0 + length))
            dist = np.hypot(dx, dy)
            ring_mask = (dist > 1e-6) & (dist < sk)
            ring_cells = outer[ring_mask]
            ring_dist = dist[ring_mask]
            ring_cx = cx[ring_mask]
            ring_cy = cy[ring_mask]
            for idx, d, px_c, py_c in zip(ring_cells, ring_dist, ring_cx, ring_cy):
                skip = False
                for rx, ry, rw, rl in excl:
                    if rx <= px_c <= rx + rw and ry <= py_c <= ry + rl:
                        skip = True
                        break
                if skip:
                    continue
                i_idx = int(idx)
                u = float(d / sk)
                s = u * u * (3.0 - 2.0 * u)  # smoothstep: 0 at pad edge -> 1 at natural hillside
                z_old = float(flat[i_idx])
                z_new = pad_z * (1.0 - s) + z_old * s
                dz = z_old - z_new
                if dz > 0:
                    cut_m3 += dz * area
                else:
                    fill_m3 += (-dz) * area
                self.set_flat(i_idx, z_new)
                orig_flat[i_idx] = z_new

        return {
            "graded": True,
            "pad_z": round(pad_z, 2),
            "cut_m3": round(cut_m3, 1),
            "fill_m3": round(fill_m3, 1),
            "earthworks_m3": round(cut_m3 + fill_m3, 1),
        }

    def grade_road_corridor(
        self,
        points: list[tuple[float, float]] | list[list[float]],
        width_m: float = 12.0,
        skirt_m: float = 4.0,
        exclude_rects: list[tuple[float, float, float, float]] | None = None,
        max_grade: float = 0.10,
        exclude_segments: list[tuple[tuple[float, float], tuple[float, float]]] | None = None,
    ) -> dict:
        """Bench a level cross-slope, max-grade-clamped haul road corridor on sloped terrain.

        Enforces longitudinal design grade ``<= max_grade`` (when geometrically feasible between
        pinned endpoints) using a symmetric convex Lipschitz forward/backward projection so
        localized pad-skirt jumps or hillside knolls are graded into smooth engineered ramps.
        No-op on flat terrain (relief <= 0.15 m). Preserves existing facility footprints.
        """
        if len(points) < 2:
            return {"graded": False, "cut_m3": 0.0, "fill_m3": 0.0, "earthworks_m3": 0.0}

        # Densify polyline every 1.0 m (matching terrain cell resolution) along centerline
        samples: list[tuple[float, float]] = []
        for a, b in zip(points[:-1], points[1:]):
            ax, ay = float(a[0]), float(a[1])
            bx, by = float(b[0]), float(b[1])
            seg_len = math.hypot(bx - ax, by - ay)
            n_sub = max(1, int(math.ceil(seg_len / 1.0)))
            for s in range(n_sub):
                u = s / n_sub
                samples.append((ax + u * (bx - ax), ay + u * (by - ay)))
        samples.append((float(points[-1][0]), float(points[-1][1])))

        # Smooth centerline elevation profile (5-point moving average, endpoints pinned to ground)
        z_raw = np.array([self.height_at(px, py) for px, py in samples], dtype=np.float64)
        z_cl = z_raw.copy()
        if z_raw.size >= 5:
            for k in range(1, z_raw.size - 1):
                lo = max(0, k - 2)
                hi = min(z_raw.size, k + 3)
                z_cl[k] = float(z_raw[lo:hi].mean())

        # Symmetric forward/backward Lipschitz longitudinal grade projection (pins both endpoints)
        if z_cl.size >= 2 and float(max_grade) > 0.0:
            ds = np.array(
                [
                    math.hypot(samples[k + 1][0] - samples[k][0], samples[k + 1][1] - samples[k][1])
                    for k in range(len(samples) - 1)
                ],
                dtype=np.float64,
            )
            tot_len = float(ds.sum())
            if tot_len > EPS:
                min_feasible = abs(float(z_raw[-1] - z_raw[0])) / tot_len
                eff_g = max(float(max_grade) * 0.85, min_feasible + 1e-4)

                def _clamp_fwd(arr: np.ndarray) -> np.ndarray:
                    out = arr.copy()
                    out[0] = z_raw[0]
                    for k in range(1, out.size):
                        step_lim = eff_g * float(ds[k - 1])
                        out[k] = min(max(out[k], out[k - 1] - step_lim), out[k - 1] + step_lim)
                    return out

                def _clamp_bwd(arr: np.ndarray) -> np.ndarray:
                    out = arr.copy()
                    out[-1] = z_raw[-1]
                    for k in range(out.size - 2, -1, -1):
                        step_lim = eff_g * float(ds[k])
                        out[k] = min(max(out[k], out[k + 1] - step_lim), out[k + 1] + step_lim)
                    return out

                # Forward-then-backward and backward-then-forward both satisfy |dz/ds| <= eff_g and pin ends;
                # their midpoint is strictly convex-feasible, cut/fill balanced, and reversal-symmetric.
                u_fb = _clamp_bwd(_clamp_fwd(z_cl))
                u_bf = _clamp_fwd(_clamp_bwd(z_cl))
                z_cl = 0.5 * (u_fb + u_bf)

        half_w = max(2.0, float(width_m) * 0.5)
        sk = max(1.0, float(skirt_m))
        reach = half_w + sk
        excl = exclude_rects or []
        excl_segs = exclude_segments or []
        excl_seg_r2 = (half_w * 0.95) ** 2
        flat = self.flat
        orig_flat = self.original.reshape(-1)
        area = self.cell_area

        # Bounding box of corridor
        xs = [p[0] for p in samples]
        ys = [p[1] for p in samples]
        cand = self.cells_in_rect(
            min(xs) - reach, min(ys) - reach,
            (max(xs) - min(xs)) + 2.0 * reach, (max(ys) - min(ys)) + 2.0 * reach,
        )
        if cand.size == 0:
            return {"graded": False, "cut_m3": 0.0, "fill_m3": 0.0, "earthworks_m3": 0.0}

        # Check if terrain around road is already flat
        if float(flat[cand].max() - flat[cand].min()) <= 0.15:
            return {"graded": False, "cut_m3": 0.0, "fill_m3": 0.0, "earthworks_m3": 0.0}

        sx_arr = np.array(xs, dtype=np.float64)
        sy_arr = np.array(ys, dtype=np.float64)
        n_samp = len(samples)
        t0x, t0y = samples[1][0] - samples[0][0], samples[1][1] - samples[0][1]
        t1x, t1y = samples[-1][0] - samples[-2][0], samples[-1][1] - samples[-2][1]
        j, i = np.divmod(cand, self.nx)
        cx = (i + 0.5) * self.cell
        cy = (j + 0.5) * self.cell

        cut_m3 = 0.0
        fill_m3 = 0.0
        graded_any = False
        for idx, px_c, py_c in zip(cand, cx, cy):
            # Exclude existing pits, dumps, plants, TSFs, ponds & already-graded parent road benches
            skip = False
            for rx, ry, rw, rl in excl:
                if rx <= px_c <= rx + rw and ry <= py_c <= ry + rl:
                    skip = True
                    break
            if not skip and excl_segs:
                for (ax_s, ay_s), (bx_s, by_s) in excl_segs:
                    vx_s, vy_s = bx_s - ax_s, by_s - ay_s
                    l2_s = vx_s * vx_s + vy_s * vy_s
                    if l2_s <= EPS:
                        d2_s = (px_c - ax_s) ** 2 + (py_c - ay_s) ** 2
                    else:
                        t_s = max(0.0, min(1.0, ((px_c - ax_s) * vx_s + (py_c - ay_s) * vy_s) / l2_s))
                        d2_s = (px_c - (ax_s + t_s * vx_s)) ** 2 + (py_c - (ay_s + t_s * vy_s)) ** 2
                    if d2_s <= excl_seg_r2:
                        skip = True
                        break
            if skip:
                continue
            d2 = (sx_arr - px_c) ** 2 + (sy_arr - py_c) ** 2
            k_near = int(np.argmin(d2))
            # Avoid stamping flat circular end-caps past road endpoints (keeps T-junctions flush!)
            if k_near <= 4 and ((px_c - samples[0][0]) * t0x + (py_c - samples[0][1]) * t0y) < 0.0:
                continue
            if k_near >= n_samp - 5 and ((px_c - samples[-1][0]) * t1x + (py_c - samples[-1][1]) * t1y) > 0.0:
                continue
            dist = math.sqrt(float(d2[k_near]))
            if dist >= reach:
                continue
            # Linearly interpolate centerline elevation between adjacent samples for exact
            # reversal symmetry and smooth sub-cell longitudinal grading (zero 1 m staircase).
            target_z = float(z_cl[k_near])
            best_seg_d2 = float(d2[k_near])
            for ka, kb in ((k_near - 1, k_near), (k_near, k_near + 1)):
                if 0 <= ka and kb < n_samp:
                    ax_c, ay_c = samples[ka]
                    bx_c, by_c = samples[kb]
                    vx_c, vy_c = bx_c - ax_c, by_c - ay_c
                    l2_c = vx_c * vx_c + vy_c * vy_c
                    if l2_c > EPS:
                        u_c = max(0.0, min(1.0, ((px_c - ax_c) * vx_c + (py_c - ay_c) * vy_c) / l2_c))
                        sd2 = (px_c - (ax_c + u_c * vx_c)) ** 2 + (py_c - (ay_c + u_c * vy_c)) ** 2
                        if sd2 <= best_seg_d2 + 1e-12:
                            best_seg_d2 = sd2
                            target_z = float(z_cl[ka] * (1.0 - u_c) + z_cl[kb] * u_c)
            dist = math.sqrt(best_seg_d2)
            if dist >= reach:
                continue
            i_idx = int(idx)
            z_old = float(flat[i_idx])
            if dist <= half_w:
                z_new = target_z
            else:
                u = (dist - half_w) / sk
                s = u * u * (3.0 - 2.0 * u)
                z_new = target_z * (1.0 - s) + z_old * s
            if abs(z_new - z_old) <= 0.02:
                continue
            dz = z_old - z_new
            if dz > 0:
                cut_m3 += dz * area
            else:
                fill_m3 += (-dz) * area
            self.set_flat(i_idx, z_new)
            orig_flat[i_idx] = z_new
            graded_any = True

        return {
            "graded": graded_any,
            "cut_m3": round(cut_m3, 1),
            "fill_m3": round(fill_m3, 1),
            "earthworks_m3": round(cut_m3 + fill_m3, 1),
        }

    # --- change tracking for the browser ---------------------------------
    def set_flat(self, idx: int, z: float) -> None:
        self._flat[idx] = z
        self._dirty_mask[idx] = True
        self._has_dirty = True

    def add_flat_many(self, indices: np.ndarray, dz: float) -> None:
        """Vectorized uniform elevation delta across flat cell indices (exact bit-for-bit match)."""
        if indices.size == 0 or dz == 0.0:
            return
        self._flat[indices] += dz
        self._dirty_mask[indices] = True
        self._has_dirty = True

    def pop_dirty(self) -> tuple[list[int], list[float]]:
        """Return and clear the cells changed since the last call."""
        if not self._has_dirty:
            return [], []
        idx_arr = np.flatnonzero(self._dirty_mask)
        self._dirty_mask[idx_arr] = False
        self._has_dirty = False
        z = self._flat[idx_arr]
        return idx_arr.tolist(), [round(float(v), 3) for v in z]

    def set_blasted(self, idx: int, state: bool) -> None:
        flag = bool(state)
        if bool(self.blasted[idx]) != flag:
            self.blasted[idx] = flag
            self._dirty_blasted.add(int(idx))

    def set_blasted_many(self, indices: np.ndarray, state: bool) -> None:
        if indices.size == 0:
            return
        flag = bool(state)
        changed = indices[self.blasted[indices] != flag]
        if changed.size == 0:
            return
        self.blasted[changed] = flag
        self._dirty_blasted.update(int(i) for i in changed)

    def blasted_cells(self) -> list[int]:
        """Flat indices of all cells currently blasted and not yet dug."""
        return [int(i) for i in np.flatnonzero(self.blasted)]

    def pop_blasted_dirty(self) -> tuple[list[int], list[int]]:
        """Return and clear (newly_blasted, newly_unblasted) cell indices since last call."""
        if not self._dirty_blasted:
            return [], []
        idx = sorted(self._dirty_blasted)
        self._dirty_blasted.clear()
        blasted_on = [i for i in idx if self.blasted[i]]
        blasted_off = [i for i in idx if not self.blasted[i]]
        return blasted_on, blasted_off

    def sample_profile(
        self,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        *,
        samples: int = 80,
        block_model=None,
        cutoff_gt: float = 0.0,
    ) -> dict:
        """V96: Sample a 2D elevation & geology cross-section along (x0, y0) -> (x1, y1)."""
        n = max(4, min(240, int(samples)))
        w_m = self.nx * self.cell
        l_m = self.ny * self.cell
        ax = max(0.0, min(w_m, float(x0)))
        ay = max(0.0, min(l_m, float(y0)))
        bx = max(0.0, min(w_m, float(x1)))
        by = max(0.0, min(l_m, float(y1)))
        length_m = math.hypot(bx - ax, by - ay)
        orig_flat = self.original.reshape(-1)
        pts: list[dict] = []
        min_z = float("inf")
        max_z = float("-inf")
        max_cut = 0.0
        max_fill = 0.0
        unit = getattr(block_model, "unit", "g/t Au") if block_model is not None else "g/t Au"
        dep = getattr(block_model, "deposit", "gold") if block_model is not None else "gold"
        for k in range(n):
            f = k / (n - 1)
            x = ax + f * (bx - ax)
            y = ay + f * (by - ay)
            ci = min(self.nx - 1, max(0, int(x / self.cell)))
            cj = min(self.ny - 1, max(0, int(y / self.cell)))
            idx = cj * self.nx + ci
            cur_z = float(self._flat[idx])
            org_z = float(orig_flat[idx])
            dz = cur_z - org_z
            if dz < -max_cut:
                max_cut = -dz
            if dz > max_fill:
                max_fill = dz
            min_z = min(min_z, cur_z, org_z)
            max_z = max(max_z, cur_z, org_z)
            grade = 0.0
            is_ore = False
            if block_model is not None:
                gm = block_model.element_grades_at(x, y, cur_z - 2.5)
                grade = float(gm["Cu"] if dep == "copper" else (gm["Fe"] if dep == "iron" else gm["Au"]))
                is_ore = grade >= float(cutoff_gt)
            pts.append({
                "dist_m": round(f * length_m, 2),
                "x": round(x, 2),
                "y": round(y, 2),
                "orig_z": round(org_z, 2),
                "curr_z": round(cur_z, 2),
                "delta_z": round(dz, 2),
                "grade": round(grade, 3),
                "is_ore": bool(is_ore),
            })
        return {
            "ok": True,
            "start": [round(ax, 2), round(ay, 2)],
            "end": [round(bx, 2), round(by, 2)],
            "length_m": round(length_m, 1),
            "min_z": round(min_z, 2),
            "max_z": round(max_z, 2),
            "max_cut_m": round(max_cut, 2),
            "max_fill_m": round(max_fill, 2),
            "unit": str(unit),
            "cutoff": round(float(cutoff_gt), 3),
            "points": pts,
        }


def _order_by_distance(terrain: Terrain, cells: np.ndarray, x: float, y: float) -> np.ndarray:
    """Sort cells by distance from a point, ties broken by index (deterministic)."""
    j, i = np.divmod(cells, terrain.nx)
    cx, cy = (i + 0.5) * terrain.cell, (j + 0.5) * terrain.cell
    d2 = (cx - x) ** 2 + (cy - y) ** 2
    return cells[np.lexsort((cells, np.round(d2, 6)))]


def bench_setback(bench_height: float, batter_angle_deg: float, berm_width_m: float) -> float:
    """Horizontal setback per bench: bench_height / tan(batter) + berm (0 for 90 deg and berm 0)."""
    batter = float(batter_angle_deg)
    berm = float(berm_width_m)
    if not (0.0 < batter <= 90.0):
        raise ValueError("batter_angle_deg must be greater than 0 and at most 90 degrees")
    if berm < 0.0:
        raise ValueError("berm_width_m must be non-negative")
    batter_offset = 0.0 if abs(batter - 90.0) <= EPS else float(bench_height) / math.tan(math.radians(batter))
    return batter_offset + berm


class Pit:
    """A rectangular pit mined top-down in benches, with optional stepped walls.

    Within each bench the excavator works outward from the loading point, so
    the face advances away from the trucks. Bench k (0-based) includes only
    cells whose centres are at least k * setback from the pit's outer edge
    (distance to the nearest rectangle side). When batter_angle_deg == 90 and
    berm_width_m == 0, setback is 0 and walls are vertical (Phase 1 demo).
    """

    def __init__(
        self,
        terrain: Terrain,
        x: float,
        y: float,
        width: float,
        length: float,
        depth: float,
        bench_height: float,
        start_xy: tuple[float, float],
        batter_angle_deg: float = 90.0,
        berm_width_m: float = 0.0,
        ramp: bool = False,
    ):
        self.terrain = terrain
        self.rect = (float(x), float(y), float(width), float(length))
        self.depth = float(depth)
        self.bench_height = float(bench_height)
        self.batter_angle_deg = float(batter_angle_deg)
        self.berm_width_m = float(berm_width_m)
        self.ramp = bool(ramp)
        self.setback = bench_setback(self.bench_height, self.batter_angle_deg, self.berm_width_m)

        cells = terrain.cells_in_rect(x, y, width, length)
        if cells.size == 0:
            raise ValueError("pit footprint is outside the terrain")
        self.cells = cells
        self._max_benches = max(1, int(math.ceil(self.depth / self.bench_height - EPS)))
        self._cell_blasted_count: dict[int, int] = {}
        self._build_benches(start_xy)
        self.bench = 0
        self.ptr = 0
        self.removed_bank_m3 = 0.0
        self.blasted_bank_m3 = 0.0
        self.topsoil_stripped = False
        self.topsoil_stripped_m3 = 0.0
        self.topsoil_in_progress = False
        self.topsoil_order: np.ndarray | None = None
        self.topsoil_ptr: int = 0
        self.topsoil_thickness_m: float = 0.0
        self.topsoil_lanes: list[dict] = []
        self.topsoil_cell_done: set[int] = set()
        self.free_dig_bank_m3 = 0.0
        self.overburden_free_dig_done = False
        self.pushback_count = 0
        self.pushback_rects: list[list[float]] = []

    def _build_benches(self, start_xy: tuple[float, float]) -> None:
        prev_blasted: list[dict[int, float]] = []
        if hasattr(self, "bench_blasted"):
            for b_order, b_blasted in zip(self.bench_orders, self.bench_blasted):
                nz = np.flatnonzero(b_blasted > EPS)
                prev_blasted.append({int(b_order[k]): float(b_blasted[k]) for k in nz})

        self.order = _order_by_distance(self.terrain, self.cells, *start_xy)
        src_flat = (
            self.terrain.original.reshape(-1)
            if (getattr(self, "topsoil_stripped", False) or getattr(self, "topsoil_stripped_m3", 0.0) > EPS)
            else self.terrain.flat
        )
        self.surface = src_flat[self.order].copy()  # pre-mining elevation, in dig order

        x0, y0, w, l = self.rect
        j, i = np.divmod(self.order, self.terrain.nx)
        cx = (i + 0.5) * self.terrain.cell
        cy = (j + 0.5) * self.terrain.cell
        d_edge = np.minimum(
            np.minimum(cx - x0, (x0 + w) - cx),
            np.minimum(cy - y0, (y0 + l) - cy),
        )

        self.bench_orders: list[np.ndarray] = []
        self.bench_surfaces: list[np.ndarray] = []
        self.bench_blasted: list[np.ndarray] = []
        self.bench_dug_done: list[np.ndarray] = []
        self.bench_remaining_cells: list[int] = []
        for k in range(self._max_benches):
            inset = k * self.setback
            if inset <= EPS:
                b_order = self.order
                b_surface = self.surface
            else:
                mask = d_edge >= inset - EPS
                if not np.any(mask):
                    break
                b_order = self.order[mask]
                b_surface = self.surface[mask]
            b_blasted = np.zeros(b_order.size, dtype=np.float64)
            if k < len(prev_blasted) and prev_blasted[k]:
                pmap = prev_blasted[k]
                for slot, idx in enumerate(b_order):
                    val = pmap.get(int(idx))
                    if val is not None:
                        b_blasted[slot] = val
            self.bench_orders.append(b_order)
            self.bench_surfaces.append(b_surface)
            self.bench_blasted.append(b_blasted)
            self.bench_dug_done.append(np.zeros(b_order.size, dtype=bool))
            self.bench_remaining_cells.append(int(b_order.size))

        self.n_benches = len(self.bench_orders)

    def set_start(self, start_xy: tuple[float, float]) -> None:
        """Re-order dig cells from a new loading point (only before digging starts)."""
        if self.removed_bank_m3 > EPS:
            return
        self._build_benches(start_xy)

    def redesign(
        self,
        *,
        depth_m: float | None = None,
        batter_angle_deg: float | None = None,
        berm_width_m: float | None = None,
    ) -> dict:
        """Modify target depth, batter angle, or catch berm width for remaining unexcavated benches.

        Already-excavated and active benches remain untouched in place so excavation progresses
        realistically over simulated time with exact 0.0 m3 pit volume balance closure.
        """
        new_depth = float(self.depth if depth_m is None else depth_m)
        new_batter = float(self.batter_angle_deg if batter_angle_deg is None else batter_angle_deg)
        new_berm = float(self.berm_width_m if berm_width_m is None else berm_width_m)

        if not (self.bench_height <= new_depth <= 100.0):
            raise ValueError(f"Pit depth must be between {self.bench_height:g} and 100 m.")
        if not (30.0 <= new_batter <= 90.0):
            raise ValueError("Batter angle must be between 30 and 90 degrees.")
        if not (0.0 <= new_berm <= 20.0):
            raise ValueError("Berm width must be between 0 and 20 m.")

        # Determine last frozen bench whose cells/thickness must remain immutable
        if self.complete:
            keep_end = self.n_benches - 1
        else:
            b = self.bench
            cur_touched = bool(
                np.any(self.bench_dug_done[b])
                or np.any(self.bench_blasted[b] > EPS)
                or (b == 0 and (self.topsoil_stripped or self.topsoil_stripped_m3 > EPS or self.topsoil_in_progress))
            )
            keep_end = b if cur_touched else (b - 1)

        min_depth = self.bench_floor_offset(keep_end) if keep_end >= 0 else self.bench_height
        if new_depth < min_depth - EPS:
            raise ValueError(
                f"Cannot reduce depth to {new_depth:g} m — active/excavated benches already reach {min_depth:g} m."
            )
        # If deepening past a partial frozen bench (rare non-multiple depth), keep frozen bench thickness immutable
        if keep_end >= 0 and self.bench_thickness(keep_end) < self.bench_height - EPS and new_depth > self.depth + EPS:
            raise ValueError(
                f"Active bench {keep_end + 1} has partial thickness ({self.bench_thickness(keep_end):g} m); "
                f"use bench multiples of {self.bench_height:g} m."
            )

        old_vol = self.design_volume_m3
        old_setback = self.setback
        new_setback = bench_setback(self.bench_height, new_batter, new_berm)
        new_max_benches = max(1, int(math.ceil(new_depth / self.bench_height - EPS)))

        x0, y0, w, l = self.rect
        j, i = np.divmod(self.order, self.terrain.nx)
        cx = (i + 0.5) * self.terrain.cell
        cy = (j + 0.5) * self.terrain.cell
        d_edge = np.minimum(
            np.minimum(cx - x0, (x0 + w) - cx),
            np.minimum(cy - y0, (y0 + l) - cy),
        )

        # Preserve frozen benches 0..keep_end identically
        new_orders = list(self.bench_orders[: keep_end + 1])
        new_surfaces = list(self.bench_surfaces[: keep_end + 1])
        new_blasted = list(self.bench_blasted[: keep_end + 1])
        new_dug = list(self.bench_dug_done[: keep_end + 1])
        new_rem = list(self.bench_remaining_cells[: keep_end + 1])

        base_inset = max(0, keep_end) * old_setback if keep_end >= 0 else 0.0
        for k in range(keep_end + 1, new_max_benches):
            step_n = k - max(0, keep_end) if keep_end >= 0 else k
            inset = base_inset + step_n * new_setback
            if inset <= EPS:
                b_order = self.order
                b_surface = self.surface
            else:
                mask = d_edge >= inset - EPS
                if not np.any(mask):
                    break
                b_order = self.order[mask]
                b_surface = self.surface[mask]
            new_orders.append(b_order)
            new_surfaces.append(b_surface)
            new_blasted.append(np.zeros(b_order.size, dtype=np.float64))
            new_dug.append(np.zeros(b_order.size, dtype=bool))
            new_rem.append(int(b_order.size))

        was_complete = self.complete
        self.depth = new_depth
        self.batter_angle_deg = new_batter
        self.berm_width_m = new_berm
        self.setback = new_setback
        self._max_benches = new_max_benches
        self.bench_orders = new_orders
        self.bench_surfaces = new_surfaces
        self.bench_blasted = new_blasted
        self.bench_dug_done = new_dug
        self.bench_remaining_cells = new_rem
        self.n_benches = len(self.bench_orders)
        if was_complete and self.n_benches > keep_end + 1:
            self.bench = keep_end + 1
            self.ptr = 0

        new_vol = self.design_volume_m3
        return {
            "depth_m": self.depth,
            "batter_angle_deg": self.batter_angle_deg,
            "berm_width_m": self.berm_width_m,
            "n_benches": self.n_benches,
            "old_design_volume_m3": round(old_vol, 1),
            "new_design_volume_m3": round(new_vol, 1),
            "delta_volume_m3": round(new_vol - old_vol, 1),
        }

    @staticmethod
    def compute_lateral_rect(
        rect: tuple[float, float, float, float],
        direction: str,
        expand_m: float,
    ) -> tuple[tuple[float, float, float, float], tuple[float, float, float, float]]:
        """Return (new_full_rect, added_strip_rect) for a lateral expansion."""
        x0, y0, w, l = rect
        d = str(direction or "").strip().lower()
        ex = float(expand_m)
        if d not in ("east", "west", "north", "south"):
            raise ValueError("direction must be one of: east, west, north, south.")
        if not (5.0 <= ex <= 80.0):
            raise ValueError("expand_m must be between 5 and 80 m.")
        if d == "east":
            return (x0, y0, w + ex, l), (x0 + w, y0, ex, l)
        if d == "west":
            return (x0 - ex, y0, w + ex, l), (x0 - ex, y0, ex, l)
        if d == "north":
            return (x0, y0, w, l + ex), (x0, y0 + l, w, ex)
        return (x0, y0 - ex, w, l + ex), (x0, y0 - ex, w, ex)

    def pushback_lateral(
        self,
        direction: str,
        expand_m: float,
        start_xy: tuple[float, float] | None = None,
    ) -> dict:
        """Phase 11b: Stage a lateral Phase 2 pit pushback via simulated excavation (zero instant cut).

        Already-excavated/blasted cells remain completely untouched in place; newly annexed
        pushback cells are appended to every bench top-down as unblasted in-situ rock so
        excavators progressively strip and mine the pushback with exact 0.0 m3 volume closure.
        """
        if self.topsoil_in_progress:
            raise ValueError(
                "Wait for active topsoil stripping to finish (or complete it) before staging a lateral pushback."
            )
        new_rect, strip_rect = self.compute_lateral_rect(self.rect, direction, expand_m)
        nx0, ny0, nw, nl = new_rect
        new_all = self.terrain.cells_in_rect(nx0, ny0, nw, nl)
        if new_all.size <= self.cells.size:
            raise ValueError("Pushback footprint adds no terrain cells inside the map.")
        added_cells = np.setdiff1d(new_all, self.cells, assume_unique=False)
        if added_cells.size == 0:
            raise ValueError("Pushback footprint adds no new cells.")

        old_vol = self.design_volume_m3
        orig_flat = self.terrain.original.reshape(-1)
        anchor = start_xy if start_xy is not None else (nx0 + nw * 0.5, ny0 + nl * 0.5)
        added_ordered = _order_by_distance(self.terrain, added_cells, *anchor)
        added_surf = orig_flat[added_ordered].copy()

        self.rect = new_rect
        self.cells = new_all
        self.order = np.concatenate([self.order, added_ordered])
        self.surface = np.concatenate([self.surface, added_surf])

        j_all, i_all = np.divmod(self.order, self.terrain.nx)
        cx_all = (i_all + 0.5) * self.terrain.cell
        cy_all = (j_all + 0.5) * self.terrain.cell
        d_edge_all = np.minimum(
            np.minimum(cx_all - nx0, (nx0 + nw) - cx_all),
            np.minimum(cy_all - ny0, (ny0 + nl) - cy_all),
        )

        first_open_bench: int | None = None
        for k in range(self._max_benches):
            inset = k * self.setback
            if inset <= EPS:
                qual_order = self.order
                qual_surf = self.surface
            else:
                mask = d_edge_all >= inset - EPS
                if not np.any(mask):
                    break
                qual_order = self.order[mask]
                qual_surf = self.surface[mask]

            if k < len(self.bench_orders):
                existing = self.bench_orders[k]
                if existing.size > 0:
                    new_mask = ~np.isin(qual_order, existing)
                    add_b = qual_order[new_mask]
                    add_s = qual_surf[new_mask]
                else:
                    add_b = qual_order
                    add_s = qual_surf
                if add_b.size > 0:
                    self.bench_orders[k] = np.concatenate([existing, add_b])
                    self.bench_surfaces[k] = np.concatenate([self.bench_surfaces[k], add_s])
                    self.bench_blasted[k] = np.concatenate(
                        [self.bench_blasted[k], np.zeros(add_b.size, dtype=np.float64)]
                    )
                    self.bench_dug_done[k] = np.concatenate(
                        [self.bench_dug_done[k], np.zeros(add_b.size, dtype=bool)]
                    )
                    self.bench_remaining_cells[k] += int(add_b.size)
            else:
                self.bench_orders.append(qual_order)
                self.bench_surfaces.append(qual_surf)
                self.bench_blasted.append(np.zeros(qual_order.size, dtype=np.float64))
                self.bench_dug_done.append(np.zeros(qual_order.size, dtype=bool))
                self.bench_remaining_cells.append(int(qual_order.size))

            if first_open_bench is None and k < len(self.bench_remaining_cells) and self.bench_remaining_cells[k] > 0:
                first_open_bench = k

        self.n_benches = len(self.bench_orders)
        if first_open_bench is not None:
            self.bench = first_open_bench
            undug = np.flatnonzero(~self.bench_dug_done[first_open_bench])
            self.ptr = int(undug[0]) if undug.size > 0 else 0

        self.pushback_count += 1
        self.pushback_rects.append([round(v, 2) for v in strip_rect])
        new_vol = self.design_volume_m3
        return {
            "direction": str(direction).lower(),
            "expand_m": round(float(expand_m), 2),
            "rect": [round(v, 2) for v in new_rect],
            "strip_rect": [round(v, 2) for v in strip_rect],
            "n_benches": self.n_benches,
            "pushback_count": self.pushback_count,
            "old_design_volume_m3": round(old_vol, 1),
            "new_design_volume_m3": round(new_vol, 1),
            "delta_volume_m3": round(new_vol - old_vol, 1),
            "added_area_m2": round(float(added_cells.size * self.terrain.cell_area), 1),
        }

    @property
    def design_volume_m3(self) -> float:
        area = self.terrain.cell_area
        return float(
            sum(
                b_order.size * area * self.bench_thickness(k)
                for k, b_order in enumerate(self.bench_orders)
            )
        )

    @property
    def blasted_in_place_m3(self) -> float:
        """Bank volume (m3) currently blasted and waiting to be dug."""
        return float(sum(float(arr.sum()) for arr in self.bench_blasted))

    @property
    def in_situ_m3(self) -> float:
        """Remaining unblasted in-situ bank volume (m3)."""
        rem = (
            self.design_volume_m3
            - self.removed_bank_m3
            - self.blasted_in_place_m3
            - self.topsoil_stripped_m3
        )
        return 0.0 if abs(rem) <= EPS else max(0.0, rem)

    def init_topsoil_lanes(
        self,
        start_xy: tuple[float, float],
        thickness_m: float = 0.5,
        lane_width_m: float = 6.0,
        *,
        preserve_done: bool = False,
        allow_completed: bool = False,
    ) -> dict:
        """Divide the pit into systematic parallel bulldozer push lanes running across the full pit
        from the far end toward the topsoil collection edge nearest start_xy."""
        if self.topsoil_stripped and not allow_completed:
            raise ValueError("Topsoil has already been stripped from this pit")
        if (self.removed_bank_m3 > EPS or self.blasted_bank_m3 > EPS) and not allow_completed:
            raise ValueError("Cannot strip topsoil after rock blasting or excavation has begun")
        h = (
            self.topsoil_thickness_m
            if (preserve_done and self.topsoil_thickness_m > EPS)
            else min(float(thickness_m), self.bench_thickness(0) * 0.5)
        )
        if h <= EPS:
            return {"target_m3": 0.0, "lanes": [], "windrow_xy": start_xy, "push_dir": (-1.0, 0.0), "side": "west"}

        x0, y0, w, l = self.rect
        rx, ry = float(start_xy[0]), float(start_xy[1])
        sides = [
            (abs(rx - x0), "west"),
            (abs(rx - (x0 + w)), "east"),
            (abs(ry - y0), "south"),
            (abs(ry - (y0 + l)), "north"),
        ]
        sides.sort(key=lambda s: s[0])
        side = sides[0][1]

        j, i = np.divmod(self.cells, self.terrain.nx)
        cx = (i + 0.5) * self.terrain.cell
        cy = (j + 0.5) * self.terrain.cell

        # Push direction goes FROM far edge TO collection edge (where windrow & loader sit).
        # `along` is distance FROM collection edge (0 at windrow edge -> lane_len at far edge)
        # so slot-dozing strokes strip 0..30 m, 30..60 m, 60..90 m systematically into the windrow!
        if side == "west":
            push_ux, push_uy = -1.0, 0.0
            lane_len = w
            along = cx - x0
            across = cy - y0
            across_span = l
            portal_across = min(max(ry - y0, 0.0), l)
            windrow_xy = (x0 + 11.0, min(max(ry + 4.5, y0 + 10.0), y0 + l - 10.0))
        elif side == "east":
            push_ux, push_uy = 1.0, 0.0
            lane_len = w
            along = (x0 + w) - cx
            across = cy - y0
            across_span = l
            portal_across = min(max(ry - y0, 0.0), l)
            windrow_xy = (x0 + w - 11.0, min(max(ry + 4.5, y0 + 10.0), y0 + l - 10.0))
        elif side == "south":
            push_ux, push_uy = 0.0, -1.0
            lane_len = l
            along = cy - y0
            across = cx - x0
            across_span = w
            portal_across = min(max(rx - x0, 0.0), w)
            windrow_xy = (min(max(rx + 4.5, x0 + 10.0), x0 + w - 10.0), y0 + 11.0)
        else:
            push_ux, push_uy = 0.0, 1.0
            lane_len = l
            along = (y0 + l) - cy
            across = cx - x0
            across_span = w
            portal_across = min(max(rx - x0, 0.0), w)
            windrow_xy = (min(max(rx + 4.5, x0 + 10.0), x0 + w - 10.0), y0 + l - 11.0)

        lw = max(4.0, float(lane_width_m))
        n_lanes = max(1, int(math.ceil(across_span / lw)))
        lane_ids = np.minimum(n_lanes - 1, np.floor(across / lw).astype(np.int64))

        lanes: list[dict] = []
        for lid in range(n_lanes):
            mask = lane_ids == lid
            if not np.any(mask):
                continue
            l_cells = self.cells[mask]
            l_along = along[mask]
            ord_idx = np.argsort(l_along)
            l_cells = l_cells[ord_idx]
            l_along = l_along[ord_idx]
            mid_across = min((lid + 0.5) * lw, across_span - 2.0)
            if side == "west":
                col_xy = (x0 + 11.0, y0 + mid_across)
                far_xy = (x0 + w - 2.0, y0 + mid_across)
            elif side == "east":
                col_xy = (x0 + w - 11.0, y0 + mid_across)
                far_xy = (x0 + 2.0, y0 + mid_across)
            elif side == "south":
                col_xy = (x0 + mid_across, y0 + 11.0)
                far_xy = (x0 + mid_across, y0 + l - 2.0)
            else:
                col_xy = (x0 + mid_across, y0 + l - 11.0)
                far_xy = (x0 + mid_across, y0 + 2.0)
            lanes.append({
                "id": len(lanes),
                "cells": l_cells,
                "along": l_along,
                "cleared_to": 0.0,
                "collection_xy": col_xy,
                "far_xy": far_xy,
                "length_m": max(4.0, lane_len),
                "dist_to_portal": abs(mid_across - portal_across),
                "claimed": False,
                "done": False,
            })

        lanes.sort(key=lambda ln: ln["dist_to_portal"])
        for idx_l, ln in enumerate(lanes):
            ln["id"] = idx_l

        self.topsoil_lanes = lanes
        self.topsoil_order = np.concatenate([ln["cells"] for ln in lanes]) if lanes else self.cells.copy()
        self.topsoil_ptr = 0
        if not preserve_done:
            self.topsoil_cell_done = set()
        self.topsoil_thickness_m = h
        self.topsoil_in_progress = not self.topsoil_stripped
        target_m3 = float(self.cells.size * self.terrain.cell_area * h)
        return {
            "target_m3": target_m3,
            "lanes": lanes,
            "windrow_xy": windrow_xy,
            "push_dir": (push_ux, push_uy),
            "side": side,
        }

    def strip_topsoil_lane_band(self, lane: dict, d_lo: float, d_hi: float) -> float:
        """Strip all unstripped cells in `lane` whose distance from collection edge is in [d_lo, d_hi]."""
        if self.topsoil_stripped or lane["done"]:
            return 0.0
        h = self.topsoil_thickness_m
        cells = lane["cells"]
        along = lane["along"]
        lo = min(float(d_lo), float(d_hi)) - 1e-6
        hi = max(float(d_lo), float(d_hi)) + 1e-6
        i0 = int(np.searchsorted(along, lo, side="left"))
        i1 = int(np.searchsorted(along, hi, side="right"))
        if i1 <= i0:
            return 0.0
        flat = self.terrain.flat
        count = 0
        for idx in cells[i0:i1]:
            i_idx = int(idx)
            if i_idx not in self.topsoil_cell_done:
                self.terrain.set_flat(i_idx, float(flat[i_idx]) - h)
                self.topsoil_cell_done.add(i_idx)
                count += 1
        got_m3 = float(count * self.terrain.cell_area * h)
        self.topsoil_stripped_m3 += got_m3
        if len(self.topsoil_cell_done) >= int(self.cells.size):
            self.topsoil_stripped = True
            self.topsoil_in_progress = False
        return got_m3

    def init_topsoil_strip(
        self,
        start_xy: tuple[float, float],
        thickness_m: float = 0.5,
    ) -> float:
        """Prepare progressive strip-by-strip topsoil removal ordered from the topsoil road entrance."""
        info = self.init_topsoil_lanes(start_xy, thickness_m)
        return float(info["target_m3"])

    def strip_topsoil_step(
        self,
        bank_m3: float,
        thickness_m: float = 0.5,
        start_xy: tuple[float, float] | None = None,
    ) -> tuple[float, tuple[float, float] | None]:
        """Strip one loader/truck increment of organic topsoil from the advancing strip front."""
        if self.topsoil_stripped:
            return 0.0, None
        if self.topsoil_order is None:
            px, py, pw, pl = self.rect
            sx = start_xy or self.loading_point or (px, py + pl * 0.5)
            self.init_topsoil_strip(sx, thickness_m)
        h = self.topsoil_thickness_m
        cell_vol = self.terrain.cell_area * h
        if cell_vol <= EPS or self.topsoil_order is None:
            return 0.0, None
        rem = int(self.topsoil_order.size) - self.topsoil_ptr
        if rem <= 0:
            self.topsoil_stripped = True
            self.topsoil_in_progress = False
            return 0.0, None
        n = min(rem, max(1, int(round(float(bank_m3) / cell_vol))))
        flat = self.terrain.flat
        slice_cells = self.topsoil_order[self.topsoil_ptr : self.topsoil_ptr + n]
        stripped_now = 0
        for idx in slice_cells:
            i_idx = int(idx)
            if i_idx not in self.topsoil_cell_done:
                self.terrain.set_flat(i_idx, float(flat[i_idx]) - h)
                self.topsoil_cell_done.add(i_idx)
                stripped_now += 1
        self.topsoil_ptr += n
        got_m3 = float(stripped_now * cell_vol)
        self.topsoil_stripped_m3 += got_m3
        front_idx = int(self.topsoil_order[min(self.topsoil_ptr, int(self.topsoil_order.size) - 1)])
        front_xy = self.terrain.cell_center(front_idx)
        if self.topsoil_ptr >= int(self.topsoil_order.size) or len(self.topsoil_cell_done) >= int(self.cells.size):
            self.topsoil_stripped = True
            self.topsoil_in_progress = False
        return got_m3, front_xy

    def strip_topsoil(self, thickness_m: float = 0.5) -> float:
        """Strip all remaining organic topsoil layer from the pit footprint (free-dig, zero explosives)."""
        if self.topsoil_stripped:
            raise ValueError("Topsoil has already been stripped from this pit")
        if self.removed_bank_m3 > EPS or self.blasted_bank_m3 > EPS:
            raise ValueError("Cannot strip topsoil after rock blasting or excavation has begun")
        h = self.topsoil_thickness_m if self.topsoil_order is not None else min(float(thickness_m), self.bench_thickness(0) * 0.5)
        if h <= EPS:
            return 0.0
        area = self.terrain.cell_area
        flat = self.terrain.flat
        if self.topsoil_cell_done:
            rem_cells = [int(c) for c in self.cells if int(c) not in self.topsoil_cell_done]
            for ln in self.topsoil_lanes:
                ln["ptr"] = int(ln["cells"].size)
                ln["done"] = True
        elif self.topsoil_order is not None:
            rem_cells = self.topsoil_order[self.topsoil_ptr :]
            self.topsoil_ptr = int(self.topsoil_order.size)
        else:
            rem_cells = self.cells
        for idx in rem_cells:
            i_idx = int(idx)
            self.terrain.set_flat(i_idx, float(flat[i_idx]) - h)
            self.topsoil_cell_done.add(i_idx)
        vol = float(len(rem_cells) * area * h)
        self.topsoil_stripped = True
        self.topsoil_in_progress = False
        self.topsoil_stripped_m3 += vol
        return vol

    def mark_overburden_free_dig(self) -> float:
        """Release Bench 1 (overburden) for free-digging without explosives."""
        if self.complete or self.bench > 0:
            return 0.0
        in_situ = self._bench_in_situ_volumes(0)
        chosen_ks = np.flatnonzero(in_situ > EPS)
        if chosen_ks.size == 0:
            self.overburden_free_dig_done = True
            return 0.0
        chosen_vols = in_situ[chosen_ks]
        self.bench_blasted[0][chosen_ks] += chosen_vols
        vol = float(chosen_vols.sum())
        self.free_dig_bank_m3 += vol
        self.overburden_free_dig_done = True
        return vol

    @property
    def complete(self) -> bool:
        return self.bench >= self.n_benches

    def _bench_top_offset(self, bench: int) -> float:
        return min(bench * self.bench_height, self.depth)

    def bench_floor_offset(self, bench: int) -> float:
        return min((bench + 1) * self.bench_height, self.depth)

    def bench_thickness(self, bench: int) -> float:
        return self.bench_floor_offset(bench) - self._bench_top_offset(bench)

    def has_blasted_on_current_bench(self) -> bool:
        if self.complete:
            return False
        return bool(np.any((~self.bench_dug_done[self.bench]) & (self.bench_blasted[self.bench] > EPS)))

    def _active_ptr(self) -> int:
        b = self.bench
        n_b = self.bench_orders[b].size
        if 0 <= self.ptr < n_b and not self.bench_dug_done[b][self.ptr]:
            return self.ptr
        cands = np.flatnonzero((~self.bench_dug_done[b]) & (self.bench_blasted[b] > EPS))
        if cands.size > 0:
            return int(cands[0])
        cands = np.flatnonzero(~self.bench_dug_done[b])
        if cands.size > 0:
            return int(cands[0])
        return 0

    def current_cell(self) -> int | None:
        if self.complete:
            return None
        return int(self.bench_orders[self.bench][self._active_ptr()])

    def floor_elevation(self) -> float:
        """Elevation of the bench currently being mined (at the current cell)."""
        if self.complete:
            last = self.n_benches - 1
            return float(self.bench_surfaces[last].min() - self.bench_floor_offset(last))
        return float(
            self.bench_surfaces[self.bench][self._active_ptr()] - self.bench_floor_offset(self.bench)
        )

    def _bench_in_situ_volumes(self, bench: int) -> np.ndarray:
        idx_arr = self.bench_orders[bench]
        surf_arr = self.bench_surfaces[bench]
        top = surf_arr - self._bench_top_offset(bench)
        floor = surf_arr - self.bench_floor_offset(bench)
        cur = np.minimum(self.terrain.flat[idx_arr], top)
        rem = np.where(
            self.bench_dug_done[bench],
            0.0,
            np.maximum(0.0, (cur - floor) * self.terrain.cell_area),
        )
        return np.maximum(0.0, rem - self.bench_blasted[bench])

    def _mark_cells_blasted(self, cell_indices: np.ndarray) -> None:
        if cell_indices.size == 0:
            return
        newly_on: list[int] = []
        counts = self._cell_blasted_count
        for raw_idx in cell_indices:
            idx = int(raw_idx)
            prev = counts.get(idx, 0)
            counts[idx] = prev + 1
            if prev == 0:
                newly_on.append(idx)
        if newly_on:
            self.terrain.set_blasted_many(np.asarray(newly_on, dtype=np.int64), True)

    def _mark_cell_unblasted(self, idx: int) -> None:
        counts = self._cell_blasted_count
        prev = counts.get(idx, 0)
        if prev <= 1:
            counts.pop(idx, None)
            self.terrain.set_blasted(idx, False)
        else:
            counts[idx] = prev - 1

    def blast(self, volume_m3: float) -> float:
        """Blast the next in-situ bank volume in dig order (whole cells, current bench first)."""
        want = float(volume_m3)
        if want <= 0.0 or self.complete:
            self.last_blasted_cells = np.empty(0, dtype=np.int64)
            return 0.0
        blasted_total = 0.0
        newly_blasted: list[np.ndarray] = []
        for b in range(self.bench, self.n_benches):
            if blasted_total >= want - EPS:
                break
            in_situ = self._bench_in_situ_volumes(b)
            avail_ks = np.flatnonzero(in_situ > EPS)
            if avail_ks.size == 0:
                continue
            vols = in_situ[avail_ks]
            need = want - blasted_total
            csum = np.cumsum(vols)
            pos = int(np.searchsorted(csum, need - EPS, side="left"))
            take_n = min(pos + 1, avail_ks.size)
            chosen_ks = avail_ks[:take_n]
            chosen_vols = vols[:take_n]
            was_zero = self.bench_blasted[b][chosen_ks] <= EPS
            self.bench_blasted[b][chosen_ks] += chosen_vols
            blasted_total += float(chosen_vols.sum())
            chosen_cells = self.bench_orders[b][chosen_ks]
            newly_blasted.append(chosen_cells)
            self._mark_cells_blasted(chosen_cells[was_zero])
        self.last_blasted_cells = np.concatenate(newly_blasted) if newly_blasted else np.empty(0, dtype=np.int64)
        self.blasted_bank_m3 += blasted_total
        return blasted_total

    def blast_rect(self, x: float, y: float, w: float, l: float) -> float:
        """Blast current-bench in-situ cells whose centres fall inside the rectangle."""
        w_f, l_f = float(w), float(l)
        if w_f <= 0.0 or l_f <= 0.0 or self.complete:
            self.last_blasted_cells = np.empty(0, dtype=np.int64)
            return 0.0
        rect_cells = self.terrain.cells_in_rect(float(x), float(y), w_f, l_f)
        if rect_cells.size == 0:
            self.last_blasted_cells = np.empty(0, dtype=np.int64)
            return 0.0
        b = self.bench
        idx_arr = self.bench_orders[b]
        in_rect = np.isin(idx_arr, rect_cells)
        if not np.any(in_rect):
            self.last_blasted_cells = np.empty(0, dtype=np.int64)
            return 0.0
        in_situ = self._bench_in_situ_volumes(b)
        chosen_ks = np.flatnonzero(in_rect & (in_situ > EPS))
        if chosen_ks.size == 0:
            self.last_blasted_cells = np.empty(0, dtype=np.int64)
            return 0.0
        chosen_vols = in_situ[chosen_ks]
        was_zero = self.bench_blasted[b][chosen_ks] <= EPS
        self.bench_blasted[b][chosen_ks] += chosen_vols
        blasted_total = float(chosen_vols.sum())
        chosen_cells = idx_arr[chosen_ks]
        self.last_blasted_cells = chosen_cells.copy()
        self._mark_cells_blasted(chosen_cells[was_zero])
        self.blasted_bank_m3 += blasted_total
        return blasted_total

    def _dig_internal(
        self,
        volume_m3: float,
        blasted_only: bool = False,
        block_model=None,
        density: float = 0.0,
    ) -> tuple[float, dict[str, float], dict[str, float], float]:
        """Remove up to volume_m3 of bank material; return (bank_m3, metals, domains, paf_t)."""
        area = self.terrain.cell_area
        flat = self.terrain.flat
        dirty_mask = self.terrain._dirty_mask
        t_nx = self.terrain.nx
        t_cell = self.terrain.cell
        want = float(volume_m3)
        got = 0.0
        metals = {"Au_g": 0.0, "Cu_t": 0.0, "Fe_t": 0.0}
        domains = {"overburden": 0.0, "oxide": 0.0, "transition": 0.0, "sulfide": 0.0}
        paf_t = 0.0

        _fast_geo = getattr(block_model, "cell_geology_at", None) if block_model is not None else None

        def _accum_geology(idx: int, slice_vol: float, z_mid: float) -> None:
            nonlocal paf_t
            if block_model is None or slice_vol <= 0.0:
                return
            j_c, i_c = divmod(idx, t_nx)
            cx = (i_c + 0.5) * t_cell
            cy = (j_c + 0.5) * t_cell
            mass_t = slice_vol * density
            if _fast_geo is not None:
                au, cu, fe, dom, is_paf = _fast_geo(cx, cy, z_mid)
                metals["Au_g"] += mass_t * au
                metals["Cu_t"] += mass_t * (cu / 100.0)
                metals["Fe_t"] += mass_t * (fe / 100.0)
                domains[dom] = domains.get(dom, 0.0) + mass_t
                if is_paf:
                    paf_t += mass_t
                return
            el = block_model.element_grades_at(cx, cy, z_mid)
            metals["Au_g"] += mass_t * el["Au"]
            metals["Cu_t"] += mass_t * (el["Cu"] / 100.0)
            metals["Fe_t"] += mass_t * (el["Fe"] / 100.0)
            dom = block_model.domain_at(cx, cy, z_mid)
            domains[dom] = domains.get(dom, 0.0) + mass_t
            if block_model.is_paf_at(cx, cy, z_mid):
                paf_t += mass_t

        while want - got > EPS and not self.complete:
            b = self.bench
            b_order = self.bench_orders[b]
            b_surface = self.bench_surfaces[b]
            b_blasted = self.bench_blasted[b]
            b_done = self.bench_dug_done[b]
            n_b = b_order.size

            if blasted_only:
                if 0 <= self.ptr < n_b and not b_done[self.ptr] and b_blasted[self.ptr] > EPS:
                    k = self.ptr
                else:
                    cands = np.flatnonzero((~b_done) & (b_blasted > EPS))
                    if cands.size == 0:
                        break
                    k = int(cands[0])
                    self.ptr = k
            else:
                if 0 <= self.ptr < n_b and not b_done[self.ptr]:
                    k = self.ptr
                else:
                    cands = np.flatnonzero(~b_done)
                    if cands.size == 0:
                        self.bench_remaining_cells[b] = 0
                        self._advance()
                        continue
                    k = int(cands[0])
                    self.ptr = k

            idx = int(b_order[k])
            floor = float(b_surface[k]) - self.bench_floor_offset(b)
            z_before = float(flat[idx])
            avail = (z_before - floor) * area
            blasted_avail = float(b_blasted[k])
            limit = min(avail, blasted_avail) if blasted_only else avail
            take = min(limit, want - got)
            if take > 0:
                z_after = z_before - take / area
                flat[idx] = z_after
                dirty_mask[idx] = True
                self.terrain._has_dirty = True
                got += take
                if block_model is not None:
                    _accum_geology(idx, take, 0.5 * (z_before + z_after))
                if blasted_avail > EPS:
                    used_b = min(blasted_avail, take)
                    b_blasted[k] = max(0.0, blasted_avail - used_b)
            if avail - take <= EPS:
                if flat[idx] != floor:  # snap round-off so benches finish clean, and count it
                    z_cur = float(flat[idx])
                    snap_vol = (z_cur - floor) * area
                    got += snap_vol
                    flat[idx] = floor
                    dirty_mask[idx] = True
                    self.terrain._has_dirty = True
                    if block_model is not None:
                        _accum_geology(idx, snap_vol, 0.5 * (z_cur + floor))
                if blasted_avail > EPS:
                    b_blasted[k] = 0.0
                    self._mark_cell_unblasted(idx)
                b_done[k] = True
                self.bench_remaining_cells[b] -= 1
                self._advance()
            elif blasted_avail > EPS and b_blasted[k] <= EPS:
                b_blasted[k] = 0.0
                self._mark_cell_unblasted(idx)
        self.removed_bank_m3 += got
        return got, metals, domains, paf_t

    def dig(self, volume_m3: float, blasted_only: bool = False) -> float:
        """Remove up to volume_m3 of bank material; return what was removed.

        When ``blasted_only`` is True (used by the excavator), only blasted
        bank volume may be excavated.
        """
        got, _, _, _ = self._dig_internal(volume_m3, blasted_only=blasted_only)
        return got

    def dig_with_gold(
        self,
        volume_m3: float,
        block_model,
        density: float,
        blasted_only: bool = False,
    ) -> tuple[float, float]:
        """Remove up to volume_m3 of bank material and return (bank_m3, gold_g)."""
        got, metals, _, _ = self._dig_internal(
            volume_m3,
            blasted_only=blasted_only,
            block_model=block_model,
            density=float(density),
        )
        return got, metals["Au_g"]

    def dig_with_geology(
        self,
        volume_m3: float,
        block_model,
        density: float,
        blasted_only: bool = False,
    ) -> tuple[float, dict[str, float], dict[str, float], float]:
        """Remove up to volume_m3 and return (bank_m3, metals, domains, paf_t)."""
        return self._dig_internal(
            volume_m3,
            blasted_only=blasted_only,
            block_model=block_model,
            density=float(density),
        )

    def bench_progress(self) -> list[dict]:
        """Per-bench excavation progress metadata for 3D stepped-wall rendering & tests."""
        out: list[dict] = []
        batter_run = (
            0.0
            if abs(self.batter_angle_deg - 90.0) <= EPS
            else self.bench_height / math.tan(math.radians(self.batter_angle_deg))
        )
        for k, b_order in enumerate(self.bench_orders):
            total = int(b_order.size)
            rem = int(self.bench_remaining_cells[k]) if k < len(self.bench_remaining_cells) else 0
            dug = max(0, total - rem)
            frac = float(dug / total) if total > 0 else 1.0
            out.append({
                "bench": k + 1,
                "depth_m": round(float(self.bench_floor_offset(k)), 2),
                "inset_m": round(float(k * self.setback), 2),
                "batter_run_m": round(float(batter_run), 2),
                "berm_width_m": round(float(self.berm_width_m), 2),
                "dug_frac": round(frac, 4),
                "complete": rem == 0,
            })
        return out

    def _advance(self) -> None:
        if self.bench_remaining_cells[self.bench] <= 0:
            self.bench += 1
            self.ptr = 0
            while self.bench < self.n_benches and self.bench_remaining_cells[self.bench] <= 0:
                self.bench += 1
            return
        self.ptr += 1
        if self.ptr >= self.bench_orders[self.bench].size:
            self.ptr = 0


class Dump:
    """A waste dump (NAF or engineered PAF), ore stockpile, or topsoil stockpile built in lifts."""

    def __init__(self, terrain: Terrain, x: float, y: float, width: float, length: float,
                 lift_height: float, tip_xy: tuple[float, float], kind: str = "waste",
                 waste_class: str | None = None, repose_deg: float = 90.0,
                 max_lifts: int = 3, lift_berm_m: float | None = None):
        if kind not in ("waste", "ore", "topsoil"):
            raise ValueError(f"Unknown dump kind {kind!r}; expected 'waste', 'ore', or 'topsoil'")
        if waste_class is None:
            wc = "ore" if kind == "ore" else ("topsoil" if kind == "topsoil" else "naf")
        else:
            wc = str(waste_class).lower()
        if wc not in ("naf", "paf", "ore", "topsoil"):
            raise ValueError(f"Unknown waste_class {wc!r}; expected 'naf', 'paf', 'ore', or 'topsoil'")
        self.terrain = terrain
        self.rect = (float(x), float(y), float(width), float(length))
        self.lift_height = float(lift_height)
        self.repose_deg = float(repose_deg)
        self.max_lifts = max(1, int(max_lifts))
        self.kind = kind
        self.waste_class = wc
        if lift_berm_m is None:
            # Engineered waste dumps step inward with a 3.5 m catch bench between lifts;
            # ore surge stockpiles remain continuous 37-deg repose cones; topsoil uses flat rows.
            self.lift_berm_m = 3.5 if (kind == "waste" and self.repose_deg < 89.5) else 0.0
        else:
            self.lift_berm_m = max(0.0, float(lift_berm_m))
        cells = terrain.cells_in_rect(x, y, width, length)
        if cells.size == 0:
            raise ValueError("dump footprint is outside the terrain")
        self.cells = cells
        self.order = self._order_cells(tip_xy)
        self.base = terrain.flat[self.order].copy()
        self.max_height = self._compute_max_heights(self.order)
        self._design_max_height = self.max_height.copy()
        self.lift = 0
        self.ptr = 0
        self.placed_loose_m3 = 0.0
        self.placed_tonnes = 0.0
        self.placed_gold_g = 0.0
        self.placed_cu_t = 0.0
        self.placed_fe_t = 0.0
        self.placed_paf_t = 0.0
        self.placed_domains: dict[str, float] = {
            "overburden": 0.0, "oxide": 0.0, "transition": 0.0, "sulfide": 0.0,
        }
        self.extension_count = 0
        self.extension_rects: list[list[float]] = []
        # Phase 13C progressive rehabilitation & closure tracking
        self.rehab_frac: float = 0.0
        self.rehab_area_m2: float = 0.0
        self.rehab_topsoil_t: float = 0.0

    def _order_cells(self, tip_xy: tuple[float, float]) -> np.ndarray:
        """Order placement cells: topsoil piles use back-to-front row layering (paddock dumping) so trucks
        never drive over fresh soft soil; waste/ore dumps advance outward from tip_xy."""
        if self.kind != "topsoil":
            return _order_by_distance(self.terrain, self.cells, *tip_xy)
        x0, y0, w, l = self.rect
        tx, ty = float(tip_xy[0]), float(tip_xy[1])
        j, i = np.divmod(self.cells, self.terrain.nx)
        cx = (i + 0.5) * self.terrain.cell
        cy = (j + 0.5) * self.terrain.cell
        # Distance FROM entrance (fill farthest back row first -> work forward toward entrance in 8 m rows)
        sides = [
            (abs(tx - (x0 + w)), "east"),
            (abs(tx - x0), "west"),
            (abs(ty - (y0 + l)), "north"),
            (abs(ty - y0), "south"),
        ]
        sides.sort(key=lambda s: s[0])
        side = sides[0][1]
        if side == "east":
            row = np.floor((cx - x0) / 8.0)     # West back first -> East entrance last
            col = cy - y0
        elif side == "west":
            row = np.floor(((x0 + w) - cx) / 8.0)
            col = cy - y0
        elif side == "north":
            row = np.floor((cy - y0) / 8.0)
            col = cx - x0
        else:
            row = np.floor(((y0 + l) - cy) / 8.0)
            col = cx - x0
        return self.cells[np.lexsort((col, row))].copy()

    def _compute_max_heights(self, order: np.ndarray) -> np.ndarray:
        """Per-cell maximum stable fill height above original ground for 37° angle-of-repose slopes,
        with horizontal inter-lift catch berms on engineered waste dumps so each lift forms a distinct bench."""
        if self.repose_deg >= 89.5:
            return np.full(order.size, np.inf, dtype=np.float64)
        tan_r = math.tan(math.radians(max(15.0, min(85.0, self.repose_deg))))
        x0, y0, w, l = self.rect
        i = order % self.terrain.nx
        j = order // self.terrain.nx
        cx = (i + 0.5) * self.terrain.cell
        cy = (j + 0.5) * self.terrain.cell
        d_edge = np.minimum(
            np.minimum(cx - x0, (x0 + w) - cx),
            np.minimum(cy - y0, (y0 + l) - cy),
        )
        if self.lift_berm_m > EPS and self.lift_height > EPS:
            run_per_lift = self.lift_height / tan_r
            cycle = run_per_lift + self.lift_berm_m
            n_done = np.floor(d_edge / cycle)
            rem = d_edge - n_done * cycle
            h_in_lift = np.minimum(self.lift_height, rem * tan_r)
            return np.maximum(0.4, n_done * self.lift_height + h_in_lift)
        # Ensure perimeter cells hold a gentle toe slope (>= 0.4 m) and rise cleanly at tan(repose_deg)
        return np.maximum(0.4, d_edge * tan_r)

    def _cell_lift_bounds(self, k: int, lift: int) -> tuple[float, float]:
        """Return (floor_z, top_z) for cell k on the given lift respecting angle-of-repose cap."""
        base_z = float(self.base[k])
        cap = float(self.max_height[k])
        floor_h = min(lift * self.lift_height, cap)
        top_h = min((lift + 1) * self.lift_height, cap)
        return base_z + floor_h, base_z + top_h

    @property
    def avg_grade_gt(self) -> float:
        return self.placed_gold_g / self.placed_tonnes if self.placed_tonnes > EPS else 0.0

    @property
    def avg_cu_pct(self) -> float:
        return (self.placed_cu_t / self.placed_tonnes) * 100.0 if self.placed_tonnes > EPS else 0.0

    @property
    def avg_fe_pct(self) -> float:
        return (self.placed_fe_t / self.placed_tonnes) * 100.0 if self.placed_tonnes > EPS else 0.0

    def set_tip(self, tip_xy: tuple[float, float]) -> None:
        """Re-order placement cells from a new tip point (only before dumping starts)."""
        if self.placed_loose_m3 > 0:
            return
        self.order = self._order_cells(tip_xy)
        self.base = self.terrain.flat[self.order].copy()
        self.max_height = self._compute_max_heights(self.order)
        self._design_max_height = self.max_height.copy()

    @property
    def design_capacity_m3(self) -> float:
        """Geometric design loose-volume capacity (m3) bounded by max_lifts & angle of repose."""
        ckey = (self.max_lifts, self.cells.size, self.repose_deg, self.lift_height, self.lift_berm_m)
        if getattr(self, "_design_cap_key", None) == ckey:
            return self._design_cap_val
        if self.repose_deg >= 89.5:
            val = float(self.cells.size * self.terrain.cell_area * self.lift_height * self.max_lifts)
        else:
            h_cap = np.minimum(self.max_lifts * self.lift_height, self._design_max_height)
            val = float(np.sum(np.maximum(0.0, h_cap)) * self.terrain.cell_area)
        self._design_cap_key = ckey
        self._design_cap_val = val
        return val

    @property
    def fill_pct(self) -> float:
        """Fractional fill ratio in [0.0, 1.0+] against geometric design capacity."""
        cap = self.design_capacity_m3
        return float(self.placed_loose_m3 / cap) if cap > EPS else 0.0

    @property
    def remaining_capacity_m3(self) -> float:
        return max(0.0, self.design_capacity_m3 - self.placed_loose_m3)

    def capacity_state(self, throttle_pct: float = 0.80) -> str:
        """Return 'normal', 'high' (>= throttle_pct), or 'full' (>= 100%)."""
        f = self.fill_pct
        if f >= 1.0 - 1e-6:
            return "full"
        if f >= float(throttle_pct) - 1e-6:
            return "high"
        return "normal"

    def expand_lifts(self, extra_lifts: int = 1) -> dict:
        """Increase engineered lift limit (Phase 11.3) up to max 6 lifts, bounded by 37-deg repose pyramid."""
        add = int(extra_lifts)
        if not (1 <= add <= 3):
            raise ValueError("extra_lifts must be between 1 and 3.")
        if self.max_lifts + add > 6:
            raise ValueError(f"Dump max lifts cannot exceed 6 (currently {self.max_lifts}).")
        old_cap = self.design_capacity_m3
        self.max_lifts += add
        new_cap = self.design_capacity_m3
        if new_cap <= old_cap + 1.0:
            self.max_lifts -= add
            raise ValueError(
                "Pad has already reached its 37-degree angle-of-repose geometric peak height — "
                "build a new pad laterally to add more storage capacity."
            )
        return {
            "max_lifts": self.max_lifts,
            "old_capacity_m3": round(old_cap, 1),
            "new_capacity_m3": round(new_cap, 1),
            "added_capacity_m3": round(new_cap - old_cap, 1),
        }

    def ramp_geometry(self, tip_xy: tuple[float, float] | None = None, max_grade: float = 0.10) -> dict:
        """V95: Engineered gravel haul-ramp centerline (with automatic mid-slope switchback for max_lifts >= 4)."""
        x0, y0, w, l = self.rect
        cx, cy = x0 + w * 0.5, y0 + l * 0.5
        tx, ty = tip_xy if tip_xy is not None else (x0 - 4.0, cy)
        g_max = max(0.05, min(0.12, float(max_grade)))

        # Pick nearest perimeter edge to tip_xy and compute inward normal (ux, uy) + lateral tangent (lx, ly)
        ex = max(x0, min(x0 + w, float(tx)))
        ey = max(y0, min(y0 + l, float(ty)))
        d_left, d_right = abs(ex - x0), abs(ex - (x0 + w))
        d_bot, d_top = abs(ey - y0), abs(ey - (y0 + l))
        m_edge = min(d_left, d_right, d_bot, d_top)
        if m_edge == d_left:
            ux, uy, lx, ly = 1.0, 0.0, 0.0, 1.0
            lateral_span = l
            inward_span = w
        elif m_edge == d_right:
            ux, uy, lx, ly = -1.0, 0.0, 0.0, -1.0
            lateral_span = l
            inward_span = w
        elif m_edge == d_bot:
            ux, uy, lx, ly = 0.0, 1.0, -1.0, 0.0
            lateral_span = w
            inward_span = l
        else:
            ux, uy, lx, ly = 0.0, -1.0, 1.0, 0.0
            lateral_span = w
            inward_span = l

        base_z = float(self.terrain.height_at(ex, ey))
        design_peak = float(np.minimum(self.max_lifts * self.lift_height, self._design_max_height).max())
        built_h = (
            float((self.terrain.flat[self.order] - self.base).max())
            if self.placed_loose_m3 > EPS else 0.0
        )
        # Active ramp height tracks built lifts (or design peak for tall-dump planning)
        target_h = max(built_h, min(design_peak, self.max_lifts * self.lift_height)) if self.max_lifts >= 4 else built_h
        use_switchback = bool(self.kind == "waste" and self.max_lifts >= 4 and target_h > 10.0)

        if not use_switchback:
            run = max(12.0, min(inward_span * 0.55, target_h / g_max if target_h > EPS else 12.0))
            p0 = [round(ex - ux * 2.0, 2), round(ey - uy * 2.0, 2), round(base_z, 2)]
            p1 = [round(ex + ux * run, 2), round(ey + uy * run, 2), round(base_z + target_h, 2)]
            horiz = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            grade_pct = (target_h / max(horiz, 1e-6)) * 100.0 if target_h > EPS else 0.0
            return {
                "switchback": False,
                "max_grade_pct": round(grade_pct, 2),
                "total_length_m": round(horiz, 1),
                "target_height_m": round(target_h, 2),
                "points": [p0, p1],
            }

        # Tall waste dump (4-6 lifts): 2-leg switchback with level mid-slope turning pad so every leg <= max_grade!
        half_h = target_h * 0.5
        leg_run_needed = half_h / g_max
        # Allow ramp to wrap smoothly along the dump flank & back so horizontal leg length ALWAYS >= leg_run_needed
        lat_avail = max(24.0, lateral_span * 0.72)
        in_step = max(10.0, min(inward_span * 0.36, math.sqrt(max(1.0, leg_run_needed ** 2 - min(lat_avail, leg_run_needed * 0.85) ** 2))))
        lat_leg = math.sqrt(max(0.0, leg_run_needed ** 2 - in_step ** 2))
        turn_pad = 10.0
        # Start near flank toe, climb Leg 1 to mid-slope switchback pad, level 10m turn, climb Leg 2 back to crest
        s_x = ex - lx * min(lat_leg * 0.45, lateral_span * 0.32)
        s_y = ey - ly * min(lat_leg * 0.45, lateral_span * 0.32)
        m1_x = s_x + ux * in_step + lx * lat_leg
        m1_y = s_y + uy * in_step + ly * lat_leg
        m2_x = m1_x + ux * turn_pad
        m2_y = m1_y + uy * turn_pad
        top_x = m2_x + ux * in_step - lx * lat_leg
        top_y = m2_y + uy * in_step - ly * lat_leg
        pts = [
            [round(s_x, 2), round(s_y, 2), round(base_z, 2)],
            [round(m1_x, 2), round(m1_y, 2), round(base_z + half_h, 2)],
            [round(m2_x, 2), round(m2_y, 2), round(base_z + half_h, 2)],
            [round(top_x, 2), round(top_y, 2), round(base_z + target_h, 2)],
        ]
        max_g = 0.0
        tot_l = 0.0
        for a, b in zip(pts, pts[1:]):
            h_seg = math.hypot(b[0] - a[0], b[1] - a[1])
            tot_l += h_seg
            if h_seg > 1e-6:
                max_g = max(max_g, abs(b[2] - a[2]) / h_seg)
        return {
            "switchback": True,
            "max_grade_pct": round(max_g * 100.0, 2),
            "total_length_m": round(tot_l, 1),
            "target_height_m": round(target_h, 2),
            "turn_pad_m": turn_pad,
            "points": pts,
        }

    def expand_footprint(
        self,
        direction: str,
        expand_m: float,
        tip_xy: tuple[float, float] | None = None,
    ) -> dict:
        """Phase 11b: Extend pad footprint laterally via simulated work (zero instant fill teleporting).

        Existing placed material stays untouched in place while newly annexed ground cells and
        a taller 37-deg repose envelope unlock new storage capacity for subsequent truck dumps.
        """
        new_rect, strip_rect = Pit.compute_lateral_rect(self.rect, direction, expand_m)
        nx0, ny0, nw, nl = new_rect
        new_all = self.terrain.cells_in_rect(nx0, ny0, nw, nl)
        added_cells = np.setdiff1d(new_all, self.cells, assume_unique=False)
        if added_cells.size == 0:
            raise ValueError("Pad extension footprint adds no new cells inside the map.")

        old_cap = self.design_capacity_m3
        anchor = tip_xy if tip_xy is not None else (nx0 + nw * 0.5, ny0 + nl * 0.5)
        self.rect = new_rect
        self.cells = new_all
        # Re-order the entire expanded pad contiguously from the entrance/tip so trucks
        # advance outward seamlessly from the existing crest (zero detached islands/gaps).
        self.order = self._order_cells(anchor)
        orig_flat = self.terrain.original.reshape(-1)
        self.base = orig_flat[self.order].copy()
        self.max_height = self._compute_max_heights(self.order)
        self._design_max_height = self.max_height.copy()

        # Position (lift, ptr) at the first contiguous cell with remaining room on the lowest open lift
        flat = self.terrain.flat
        found = False
        for cand_lift in range(0, max(self.lift + 1, self.max_lifts)):
            for k in range(self.order.size):
                _, top = self._cell_lift_bounds(k, cand_lift)
                if top - float(flat[int(self.order[k])]) > EPS:
                    self.lift = cand_lift
                    self.ptr = k
                    found = True
                    break
            if found:
                break
        if not found:
            self.ptr = 0

        self.extension_count += 1
        self.extension_rects.append([round(v, 2) for v in strip_rect])

        new_cap = self.design_capacity_m3
        return {
            "direction": str(direction).lower(),
            "expand_m": round(float(expand_m), 2),
            "rect": [round(v, 2) for v in new_rect],
            "strip_rect": [round(v, 2) for v in strip_rect],
            "extension_count": self.extension_count,
            "added_area_m2": round(float(added_cells.size * self.terrain.cell_area), 1),
            "old_capacity_m3": round(old_cap, 1),
            "new_capacity_m3": round(new_cap, 1),
            "added_capacity_m3": round(new_cap - old_cap, 1),
        }

    def current_place_xy(self) -> tuple[float, float]:
        """World (x, y) of the active placement cell (clamped safely inside the pad)."""
        cx, cy = self.terrain.cell_center(self.current_cell())
        x0, y0, w, l = self.rect
        mx = min(4.5, w * 0.25)
        my = min(4.5, l * 0.25)
        return (
            min(max(cx, x0 + mx), x0 + w - mx),
            min(max(cy, y0 + my), y0 + l - my),
        )

    @property
    def lift_capacity_m3(self) -> float:
        if self.repose_deg >= 89.5:
            return self.cells.size * self.terrain.cell_area * self.lift_height
        lo = np.minimum(self.lift * self.lift_height, self.max_height)
        hi = np.minimum((self.lift + 1) * self.lift_height, self.max_height)
        return float(np.sum(np.maximum(0.0, hi - lo)) * self.terrain.cell_area)

    def current_cell(self) -> int:
        return int(self.order[self.ptr])

    def place(
        self,
        volume_m3: float,
        tonnes: float = 0.0,
        gold_g: float = 0.0,
        cu_t: float = 0.0,
        fe_t: float = 0.0,
        domains: dict[str, float] | None = None,
        paf_t: float = 0.0,
    ) -> float:
        """Place loose material; the dump grows a new lift when one is full."""
        area = self.terrain.cell_area
        flat = self.terrain.flat
        want = float(volume_m3)
        put = 0.0
        while want - put > EPS:
            k = self.ptr
            idx = int(self.order[k])
            _, top = self._cell_lift_bounds(k, self.lift)
            room = max(0.0, (top - float(flat[idx])) * area)
            add = min(room, want - put)
            if add > 0:
                self.terrain.set_flat(idx, float(flat[idx]) + add / area)
                put += add
            if room - add <= EPS:
                if float(flat[idx]) < top - EPS:
                    put += (top - float(flat[idx])) * area
                    self.terrain.set_flat(idx, top)
                self.ptr += 1
                if self.ptr >= self.order.size:
                    self.ptr = 0
                    self.lift += 1
                    # Safety guard: if a sloped pyramid reaches its geometric apex, gently raise interior crown
                    if self.repose_deg < 89.5 and float(np.max(self.max_height)) <= self.lift * self.lift_height + EPS:
                        peak = max(EPS, float(np.max(self.max_height)))
                        self.max_height = self.max_height * ((self.lift + 1) * self.lift_height / peak)
        self.placed_loose_m3 += put
        self.placed_tonnes += float(tonnes)
        self.placed_gold_g += float(gold_g)
        self.placed_cu_t += float(cu_t)
        self.placed_fe_t += float(fe_t)
        self.placed_paf_t += float(paf_t)
        if domains:
            for dname, dmass in domains.items():
                self.placed_domains[dname] = self.placed_domains.get(dname, 0.0) + float(dmass)
        return put

    def reclaim_multi(
        self,
        tonnes: float,
        density: float,
        swell: float,
    ) -> tuple[float, dict[str, float], dict[str, float]]:
        """Reclaim up to ``tonnes``; return (taken_t, metals, domains)."""
        want_t = float(tonnes)
        zero_m = {"Au_g": 0.0, "Cu_t": 0.0, "Fe_t": 0.0}
        zero_d = {"overburden": 0.0, "oxide": 0.0, "transition": 0.0, "sulfide": 0.0}
        if want_t <= EPS or self.placed_tonnes <= EPS:
            return 0.0, zero_m, zero_d
        take_t = min(want_t, self.placed_tonnes)
        exhausting = take_t >= self.placed_tonnes - EPS
        frac = 1.0 if exhausting else (take_t / self.placed_tonnes)
        take_gold_g = self.placed_gold_g if exhausting else frac * self.placed_gold_g
        take_cu_t = self.placed_cu_t if exhausting else frac * self.placed_cu_t
        take_fe_t = self.placed_fe_t if exhausting else frac * self.placed_fe_t
        take_paf_t = self.placed_paf_t if exhausting else frac * self.placed_paf_t
        take_domains = {
            k: (v if exhausting else frac * v) for k, v in self.placed_domains.items()
        }
        want_vol = (
            self.placed_loose_m3
            if exhausting
            else min(self.placed_loose_m3, take_t / float(density) * float(swell))
        )

        area = self.terrain.cell_area
        flat = self.terrain.flat
        removed = 0.0
        while want_vol - removed > EPS:
            k = self.ptr
            idx = int(self.order[k])
            floor, _ = self._cell_lift_bounds(k, self.lift)
            avail = max(0.0, (float(flat[idx]) - floor) * area)
            if avail <= EPS:
                if self.ptr > 0:
                    self.ptr -= 1
                    continue
                if self.lift > 0:
                    self.lift -= 1
                    self.ptr = self.order.size - 1
                    continue
                # Fallback scan if an expanded pad has material above base at any cell
                rem_scan = False
                for sk in range(self.order.size - 1, -1, -1):
                    sidx = int(self.order[sk])
                    s_avail = max(0.0, (float(flat[sidx]) - float(self.base[sk])) * area)
                    if s_avail > EPS:
                        s_take = min(s_avail, want_vol - removed)
                        self.terrain.set_flat(sidx, float(flat[sidx]) - s_take / area)
                        removed += s_take
                        rem_scan = True
                        if want_vol - removed <= EPS:
                            break
                if rem_scan:
                    continue
                break
            take_v = min(avail, want_vol - removed)
            new_z = float(flat[idx]) - take_v / area
            if new_z - floor <= EPS:
                take_v = avail
                new_z = float(floor)
            self.terrain.set_flat(idx, new_z)
            removed += take_v
            if avail - take_v <= EPS:
                if self.ptr > 0:
                    self.ptr -= 1
                elif self.lift > 0:
                    self.lift -= 1
                    self.ptr = self.order.size - 1

        self.placed_loose_m3 = 0.0 if exhausting else max(0.0, self.placed_loose_m3 - removed)
        self.placed_tonnes = 0.0 if exhausting else max(0.0, self.placed_tonnes - take_t)
        self.placed_gold_g = 0.0 if exhausting else max(0.0, self.placed_gold_g - take_gold_g)
        self.placed_cu_t = 0.0 if exhausting else max(0.0, self.placed_cu_t - take_cu_t)
        self.placed_fe_t = 0.0 if exhausting else max(0.0, self.placed_fe_t - take_fe_t)
        self.placed_paf_t = 0.0 if exhausting else max(0.0, self.placed_paf_t - take_paf_t)
        for k, taken_d in take_domains.items():
            self.placed_domains[k] = 0.0 if exhausting else max(0.0, self.placed_domains[k] - taken_d)
        return take_t, {"Au_g": take_gold_g, "Cu_t": take_cu_t, "Fe_t": take_fe_t}, take_domains

    def reclaim(self, tonnes: float, density: float, swell: float) -> tuple[float, float]:
        """Reclaim up to ``tonnes`` from the stockpile; return (taken_t, taken_gold_g)."""
        take_t, metals, _ = self.reclaim_multi(tonnes, density, swell)
        return take_t, metals["Au_g"]
