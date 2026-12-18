"""Synthetic 3D gold block model (Phase 4 geology).

The deposit is a deterministic, seeded 3D grid of gold grades (g/t Au) below the
original ground surface, containing two ellipsoidal mineralized zones whose
grade falls off smoothly away from their centres. The un-drilled model stays
hidden on the server; players discover ore by drilling exploration holes.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

TROY_OZ_G = 31.1034768  # exact grams per troy ounce
EPS = 1e-9


def grams_to_oz(grams: float) -> float:
    """Convert grams of gold to troy ounces."""
    return float(grams) / TROY_OZ_G


@dataclass(frozen=True)
class OreZone:
    """Ellipsoidal mineralized zone in local mine coordinates."""
    name: str
    cx: float
    cy: float
    depth_m: float
    rx: float
    ry: float
    rz: float
    peak_grade_gt: float


@dataclass
class Drillhole:
    """One vertical exploration drillhole with downhole gold assay intervals."""
    id: int
    x: float
    y: float
    collar_z: float
    depth_m: float
    intervals: list[dict]

    @property
    def max_grade_gt(self) -> float:
        if not self.intervals:
            return 0.0
        return max(float(iv["grade_gt"]) for iv in self.intervals)

    @property
    def avg_grade_gt(self) -> float:
        total_len = sum(float(iv["to_m"]) - float(iv["from_m"]) for iv in self.intervals)
        if total_len <= EPS:
            return 0.0
        weighted = sum(
            (float(iv["to_m"]) - float(iv["from_m"])) * float(iv["grade_gt"])
            for iv in self.intervals
        )
        return weighted / total_len

    @property
    def best_interval(self) -> dict | None:
        if not self.intervals:
            return None
        return max(self.intervals, key=lambda iv: float(iv["grade_gt"]))

    def ore_metres(self, cutoff_gt: float) -> float:
        c = float(cutoff_gt)
        return sum(
            float(iv["to_m"]) - float(iv["from_m"])
            for iv in self.intervals
            if float(iv["grade_gt"]) >= c - EPS
        )

    def to_dict(self, cutoff_gt: float = 0.8) -> dict:
        return {
            "id": self.id,
            "x": round(self.x, 2),
            "y": round(self.y, 2),
            "collar_z": round(self.collar_z, 2),
            "depth_m": round(self.depth_m, 2),
            "max_grade_gt": round(self.max_grade_gt, 3),
            "avg_grade_gt": round(self.avg_grade_gt, 3),
            "ore_metres": round(self.ore_metres(cutoff_gt), 2),
            "intervals": [dict(iv) for iv in self.intervals],
        }


class BlockModel:
    """Seeded 3D gold grade block model (`grades_gt[kz, jy, ix]`, g/t Au)."""

    def __init__(
        self,
        width_m: float,
        length_m: float,
        ground_elevation_m: float,
        seed: int = 42,
        block_size_xy_m: float = 5.0,
        block_size_z_m: float = 5.0,
        max_depth_m: float = 100.0,
        background_grade_gt: float = 0.05,
    ):
        self.width_m = float(width_m)
        self.length_m = float(length_m)
        self.ground_elevation_m = float(ground_elevation_m)
        self.seed = int(seed)
        self.block_xy = float(block_size_xy_m)
        self.block_z = float(block_size_z_m)
        self.max_depth_m = float(max_depth_m)
        self.background_grade_gt = float(background_grade_gt)

        if self.block_xy <= 0.0 or self.block_z <= 0.0 or self.max_depth_m <= 0.0:
            raise ValueError("block sizes and max_depth_m must be positive")
        if self.background_grade_gt < 0.0:
            raise ValueError("background_grade_gt must be non-negative")

        self.nx = max(1, int(math.ceil(self.width_m / self.block_xy - EPS)))
        self.ny = max(1, int(math.ceil(self.length_m / self.block_xy - EPS)))
        self.nz = max(1, int(math.ceil(self.max_depth_m / self.block_z - EPS)))

        rng = np.random.default_rng(self.seed)
        self.zones: tuple[OreZone, ...] = self._generate_zones(rng)
        self.grades_gt: np.ndarray = self._build_grid(rng)

    @classmethod
    def from_config(cls, cfg: dict) -> "BlockModel":
        t = cfg["terrain"]
        g = cfg.get("geology", {})
        return cls(
            width_m=t["width_m"],
            length_m=t["length_m"],
            ground_elevation_m=t["ground_elevation_m"],
            seed=int(g.get("seed", 42)),
            block_size_xy_m=float(g.get("block_size_xy_m", 5.0)),
            block_size_z_m=float(g.get("block_size_z_m", 5.0)),
            max_depth_m=float(g.get("max_depth_m", 100.0)),
            background_grade_gt=float(g.get("background_grade_gt", 0.05)),
        )

    def _generate_zones(self, rng: np.random.Generator) -> tuple[OreZone, ...]:
        """Generate two separated ellipsoidal ore zones comfortably inside the map."""
        w, l = self.width_m, self.length_m
        max_d = self.max_depth_m

        # Main zone: shallow-to-moderate depth, higher peak grade (3.5-4.5 g/t)
        cx1 = float(rng.uniform(0.22 * w, 0.46 * w))
        cy1 = float(rng.uniform(0.28 * l, 0.72 * l))
        d1 = float(rng.uniform(min(15.0, 0.20 * max_d), min(28.0, 0.35 * max_d)))
        rx1 = float(rng.uniform(34.0, 46.0))
        ry1 = float(rng.uniform(28.0, 40.0))
        rz1 = float(rng.uniform(12.0, 17.0))
        peak1 = float(rng.uniform(3.5, 4.5))

        # Secondary zone: offset to the eastern half, slightly deeper (2.0-3.0 g/t)
        cx2 = float(rng.uniform(0.56 * w, 0.78 * w))
        cy2 = float(rng.uniform(0.25 * l, 0.75 * l))
        d2 = float(rng.uniform(min(25.0, 0.30 * max_d), min(45.0, 0.55 * max_d)))
        rx2 = float(rng.uniform(26.0, 36.0))
        ry2 = float(rng.uniform(24.0, 34.0))
        rz2 = float(rng.uniform(10.0, 15.0))
        peak2 = float(rng.uniform(2.0, 3.0))

        return (
            OreZone("Main zone", cx1, cy1, d1, rx1, ry1, rz1, peak1),
            OreZone("East zone", cx2, cy2, d2, rx2, ry2, rz2, peak2),
        )

    def _build_grid(self, rng: np.random.Generator) -> np.ndarray:
        xs = (np.arange(self.nx, dtype=np.float64) + 0.5) * self.block_xy
        ys = (np.arange(self.ny, dtype=np.float64) + 0.5) * self.block_xy
        ds = (np.arange(self.nz, dtype=np.float64) + 0.5) * self.block_z

        zz, yy, xx = np.meshgrid(ds, ys, xs, indexing="ij")
        mineral = np.zeros_like(xx, dtype=np.float64)
        for z in self.zones:
            r2 = (
                ((xx - z.cx) / z.rx) ** 2
                + ((yy - z.cy) / z.ry) ** 2
                + ((zz - z.depth_m) / z.rz) ** 2
            )
            contrib = z.peak_grade_gt * np.exp(-0.5 * r2)
            mineral = np.maximum(mineral, contrib)

        # Subtle seeded geological variability (±5%) so radial falloff stays clear.
        noise = np.clip(1.0 + rng.normal(0.0, 0.025, size=mineral.shape), 0.95, 1.05)
        grades = np.maximum(self.background_grade_gt, (self.background_grade_gt + mineral) * noise)
        return grades

    def grade_at(self, x: float, y: float, z: float) -> float:
        """Gold grade (g/t Au) at world coordinates (x, y, z); 0.0 outside modelled bounds."""
        xf, yf, zf = float(x), float(y), float(z)
        depth = self.ground_elevation_m - zf
        if (
            xf < -EPS
            or xf > self.width_m + EPS
            or yf < -EPS
            or yf > self.length_m + EPS
            or depth < -EPS
            or depth > self.max_depth_m + EPS
        ):
            return 0.0
        ix = min(max(int(xf / self.block_xy), 0), self.nx - 1)
        jy = min(max(int(yf / self.block_xy), 0), self.ny - 1)
        kz = min(max(int(depth / self.block_z), 0), self.nz - 1)
        return float(self.grades_gt[kz, jy, ix])

    def sample_drillhole(
        self,
        x: float,
        y: float,
        depth_m: float,
        interval_m: float | None = None,
    ) -> list[dict]:
        """Sample vertical downhole assay intervals from surface to ``depth_m``."""
        xf, yf, df = float(x), float(y), float(depth_m)
        step = self.block_z if interval_m is None else float(interval_m)
        if not (0.0 <= xf <= self.width_m and 0.0 <= yf <= self.length_m):
            raise ValueError(f"Drill collar ({xf:g}, {yf:g}) is outside the map")
        if df <= 0.0 or df > self.max_depth_m + EPS:
            raise ValueError(f"Drill depth must be between 0 and {self.max_depth_m:g} m")
        if step <= 0.0:
            raise ValueError("interval_m must be positive")

        intervals: list[dict] = []
        d0 = 0.0
        while d0 < df - EPS:
            d1 = min(d0 + step, df)
            z_mid = self.ground_elevation_m - 0.5 * (d0 + d1)
            grade = self.grade_at(xf, yf, z_mid)
            intervals.append(
                {
                    "from_m": round(d0, 2),
                    "to_m": round(d1, 2),
                    "z_mid": round(z_mid, 2),
                    "grade_gt": round(grade, 3),
                }
            )
            d0 = d1
        return intervals

    def true_summary(self, cutoff_grade_gt: float = 0.8) -> dict:
        """Internal/test summary of the hidden block model (never sent to browser/agent)."""
        ore_mask = self.grades_gt >= float(cutoff_grade_gt)
        return {
            "seed": self.seed,
            "shape": (self.nz, self.ny, self.nx),
            "max_grade_gt": float(self.grades_gt.max()),
            "ore_fraction": float(ore_mask.mean()),
            "zones": [
                {
                    "name": z.name,
                    "cx": round(z.cx, 1),
                    "cy": round(z.cy, 1),
                    "depth_m": round(z.depth_m, 1),
                    "peak_grade_gt": round(z.peak_grade_gt, 2),
                }
                for z in self.zones
            ],
        }
