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

    def travel_profile(
        self,
        terrain,
        v_base: float,
        k_up: float = 10.0,
        k_dn: float = 4.0,
        *,
        reverse: bool = False,
        sample_step_m: float = 5.0,
    ) -> dict:
        """Integrate grade-limited 3D travel time along the polyline over ``terrain``.

        On flat terrain (dz == 0 everywhere), returns exact ``length / v_base``.
        """
        v_b = max(0.5, float(v_base))
        total_len = self.length
        flat_time_s = total_len / v_b
        if terrain is None or total_len <= 1e-6:
            return {
                "travel_time_s": flat_time_s,
                "flat_time_s": flat_time_s,
                "grade_penalty_pct": 0.0,
                "max_grade_pct": 0.0,
                "avg_grade_pct": 0.0,
                "elev_gain_m": 0.0,
            }

        step = max(2.0, float(sample_step_m))
        n_steps = max(1, int(math.ceil(total_len / step)))
        ds = total_len / n_steps
        # Sample elevations along route (or reversed for return leg)
        s_vals = np.linspace(total_len, 0.0, n_steps + 1) if reverse else np.linspace(0.0, total_len, n_steps + 1)
        zs = [float(terrain.height_at(*self.point_at(float(s))[:2])) for s in s_vals]

        t_total = 0.0
        max_g = 0.0
        sum_abs_g = 0.0
        elev_gain = 0.0
        ku = max(0.0, float(k_up))
        kd = max(0.0, float(k_dn))
        for z0, z1 in zip(zs, zs[1:]):
            dz = z1 - z0
            if dz > 0.0:
                elev_gain += dz
            g = dz / ds
            ag = abs(g)
            if ag > max_g:
                max_g = ag
            sum_abs_g += ag
            if ag < 1e-6:
                v_seg = v_b
            elif g > 0.0:
                v_seg = v_b / (1.0 + ku * g)
            else:
                v_seg = v_b / (1.0 + kd * (-g))
            t_total += ds / max(0.5, v_seg)

        penalty_pct = ((t_total - flat_time_s) / flat_time_s * 100.0) if flat_time_s > 1e-6 else 0.0
        return {
            "travel_time_s": float(t_total),
            "flat_time_s": float(flat_time_s),
            "grade_penalty_pct": round(max(0.0, penalty_pct), 2),
            "max_grade_pct": round(max_g * 100.0, 2),
            "avg_grade_pct": round((sum_abs_g / n_steps) * 100.0, 2),
            "elev_gain_m": round(elev_gain, 2),
        }

    def to_list(self) -> list[list[float]]:
        return self.points.round(3).tolist()
