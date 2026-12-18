"""Haul route: a 2-D polyline with distance-based lookup."""
from __future__ import annotations

import math

import numpy as np


class Route:
    def __init__(self, points):
        pts = np.asarray(points, dtype=np.float64)
        if pts.ndim != 2 or pts.shape[0] < 2 or pts.shape[1] != 2:
            raise ValueError("a route needs at least two (x, y) points")
        self.points = pts
        seg = np.diff(pts, axis=0)
        self.seg_len = np.hypot(seg[:, 0], seg[:, 1])
        self.cum = np.concatenate([[0.0], np.cumsum(self.seg_len)])

    @property
    def length(self) -> float:
        return float(self.cum[-1])

    @property
    def start(self) -> tuple[float, float]:
        return float(self.points[0, 0]), float(self.points[0, 1])

    @property
    def end(self) -> tuple[float, float]:
        return float(self.points[-1, 0]), float(self.points[-1, 1])

    def point_at(self, s: float) -> tuple[float, float, float]:
        """(x, y, heading) at distance s from the start; heading is radians from +x."""
        s = min(max(float(s), 0.0), self.length)
        k = int(np.searchsorted(self.cum, s, side="right") - 1)
        k = min(max(k, 0), len(self.seg_len) - 1)
        p0, p1 = self.points[k], self.points[k + 1]
        L = self.seg_len[k]
        f = 0.0 if L == 0 else (s - self.cum[k]) / L
        x, y = p0 + f * (p1 - p0)
        heading = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
        return float(x), float(y), heading

    def to_list(self) -> list[list[float]]:
        return self.points.round(3).tolist()
