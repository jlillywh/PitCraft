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
        self.heights = np.full((self.ny, self.nx), float(ground_elevation_m), dtype=np.float64)
        self.original = self.heights.copy()
        self._dirty: set[int] = set()

    @classmethod
    def from_config(cls, cfg: dict) -> "Terrain":
        t = cfg["terrain"]
        return cls(t["width_m"], t["length_m"], t["cell_size_m"], t["ground_elevation_m"])

    # --- geometry helpers -------------------------------------------------
    @property
    def cell_area(self) -> float:
        return self.cell * self.cell

    @property
    def flat(self) -> np.ndarray:
        """Writable 1-D view of the height grid."""
        return self.heights.reshape(-1)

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

    # --- change tracking for the browser ---------------------------------
    def set_flat(self, idx: int, z: float) -> None:
        self.flat[idx] = z
        self._dirty.add(int(idx))

    def pop_dirty(self) -> tuple[list[int], list[float]]:
        """Return and clear the cells changed since the last call."""
        if not self._dirty:
            return [], []
        idx = sorted(self._dirty)
        self._dirty.clear()
        z = self.flat[idx]
        return idx, [round(float(v), 3) for v in z]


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
        self._build_benches(start_xy)
        self.bench = 0
        self.ptr = 0
        self.removed_bank_m3 = 0.0

    def _build_benches(self, start_xy: tuple[float, float]) -> None:
        self.order = _order_by_distance(self.terrain, self.cells, *start_xy)
        self.surface = self.terrain.flat[self.order].copy()  # pre-mining elevation, in dig order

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
            self.bench_orders.append(b_order)
            self.bench_surfaces.append(b_surface)

        self.n_benches = len(self.bench_orders)

    def set_start(self, start_xy: tuple[float, float]) -> None:
        """Re-order dig cells from a new loading point (only before digging starts)."""
        if self.removed_bank_m3 > 0:
            return
        self._build_benches(start_xy)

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
    def complete(self) -> bool:
        return self.bench >= self.n_benches

    def bench_floor_offset(self, bench: int) -> float:
        return min((bench + 1) * self.bench_height, self.depth)

    def bench_thickness(self, bench: int) -> float:
        top = min(bench * self.bench_height, self.depth)
        return self.bench_floor_offset(bench) - top

    def current_cell(self) -> int | None:
        if self.complete:
            return None
        return int(self.bench_orders[self.bench][self.ptr])

    def floor_elevation(self) -> float:
        """Elevation of the bench currently being mined (at the current cell)."""
        if self.complete:
            last = self.n_benches - 1
            return float(self.bench_surfaces[last].min() - self.bench_floor_offset(last))
        return float(self.bench_surfaces[self.bench][self.ptr] - self.bench_floor_offset(self.bench))

    def dig(self, volume_m3: float) -> float:
        """Remove up to volume_m3 of bank material; return what was removed."""
        area = self.terrain.cell_area
        flat = self.terrain.flat
        want = float(volume_m3)
        got = 0.0
        while want - got > EPS and not self.complete:
            b_order = self.bench_orders[self.bench]
            b_surface = self.bench_surfaces[self.bench]
            k = self.ptr
            idx = int(b_order[k])
            floor = b_surface[k] - self.bench_floor_offset(self.bench)
            avail = (flat[idx] - floor) * area
            take = min(avail, want - got)
            if take > 0:
                self.terrain.set_flat(idx, flat[idx] - take / area)
                got += take
            if avail - take <= EPS:
                if flat[idx] != floor:  # snap round-off so benches finish clean, and count it
                    got += (flat[idx] - floor) * area
                    self.terrain.set_flat(idx, floor)
                self._advance()
        self.removed_bank_m3 += got
        return got

    def _advance(self) -> None:
        self.ptr += 1
        if self.ptr >= self.bench_orders[self.bench].size:
            self.ptr = 0
            self.bench += 1


class Dump:
    """A waste dump built in lifts. Material spreads outward from the tip point."""

    def __init__(self, terrain: Terrain, x: float, y: float, width: float, length: float,
                 lift_height: float, tip_xy: tuple[float, float]):
        self.terrain = terrain
        self.rect = (float(x), float(y), float(width), float(length))
        self.lift_height = float(lift_height)
        cells = terrain.cells_in_rect(x, y, width, length)
        if cells.size == 0:
            raise ValueError("dump footprint is outside the terrain")
        self.cells = cells
        self.order = _order_by_distance(terrain, cells, *tip_xy)
        self.base = terrain.flat[self.order].copy()
        self.lift = 0
        self.ptr = 0
        self.placed_loose_m3 = 0.0

    def set_tip(self, tip_xy: tuple[float, float]) -> None:
        """Re-order placement cells from a new tip point (only before dumping starts)."""
        if self.placed_loose_m3 > 0:
            return
        self.order = _order_by_distance(self.terrain, self.cells, *tip_xy)
        self.base = self.terrain.flat[self.order].copy()

    @property
    def lift_capacity_m3(self) -> float:
        return self.cells.size * self.terrain.cell_area * self.lift_height

    def current_cell(self) -> int:
        return int(self.order[self.ptr])

    def place(self, volume_m3: float) -> float:
        """Place loose material; the dump grows a new lift when one is full."""
        area = self.terrain.cell_area
        flat = self.terrain.flat
        want = float(volume_m3)
        put = 0.0
        while want - put > EPS:
            k = self.ptr
            idx = int(self.order[k])
            top = self.base[k] + (self.lift + 1) * self.lift_height
            room = (top - flat[idx]) * area
            add = min(room, want - put)
            if add > 0:
                self.terrain.set_flat(idx, flat[idx] + add / area)
                put += add
            if room - add <= EPS:
                if flat[idx] != top:
                    put += (top - flat[idx]) * area
                    self.terrain.set_flat(idx, top)
                self.ptr += 1
                if self.ptr >= self.order.size:
                    self.ptr = 0
                    self.lift += 1
        self.placed_loose_m3 += put
        return put
