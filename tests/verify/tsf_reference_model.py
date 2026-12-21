"""Stage V9 — Independent Plain-Python Reference TSF Balance Model & Plot Generator.

ZERO imports from ``mine/``. Independently integrates solids, settled beach volume,
interstitial entrained water, supernatant pond volume, pond level, and freeboard
from raw per-step boundary fluxes, plus writes publication-grade SVG comparison plots.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class ReferenceTSFState:
    area_m2: float
    base_elevation_m: float
    dam_height_m: float
    min_freeboard_m: float
    dry_density_t_m3: float
    solids_sg_t_m3: float
    slurry_solids_pct: float
    solids_t: float = 0.0
    beach_volume_m3: float = 0.0
    pond_volume_m3: float = 0.0

    @property
    def porosity(self) -> float:
        return max(0.0, 1.0 - self.dry_density_t_m3 / self.solids_sg_t_m3)

    @property
    def void_ratio(self) -> float:
        return max(0.0, self.solids_sg_t_m3 / self.dry_density_t_m3 - 1.0)

    @property
    def beach_elevation_m(self) -> float:
        return self.base_elevation_m + (self.beach_volume_m3 / self.area_m2)

    @property
    def pond_elevation_m(self) -> float:
        return self.beach_elevation_m + (self.pond_volume_m3 / self.area_m2)

    @property
    def freeboard_m(self) -> float:
        return (self.base_elevation_m + self.dam_height_m) - self.pond_elevation_m

    def step(
        self,
        *,
        d_solids_t: float,
        d_slurry_water_in_m3: float,
        d_rain_in_m3: float,
        d_runoff_in_m3: float,
        d_dewater_in_m3: float,
        d_transfer_in_m3: float,
        d_entrained_out_m3: float,
        d_evap_out_m3: float,
        d_seepage_out_m3: float,
        d_reclaim_out_m3: float,
        d_transfer_out_m3: float,
        d_overflow_out_m3: float,
        d_discharge_out_m3: float,
        dam_height_m: float,
    ) -> dict[str, float]:
        """Advance independent reference balance by one step from raw boundary fluxes."""
        self.dam_height_m = float(dam_height_m)
        # 1. Solids & settled beach volume (from first principles: V = M / rho_d)
        self.solids_t += d_solids_t
        d_beach_vol = d_solids_t / self.dry_density_t_m3
        self.beach_volume_m3 += d_beach_vol

        # 2. Independent check of slurry water & saturated pore entrainment vs solids
        c_s = self.slurry_solids_pct / 100.0
        expected_slurry_w = d_solids_t * (1.0 - c_s) / c_s
        expected_entrained = min(expected_slurry_w, d_beach_vol * self.porosity)

        # 3. Independent pond water mass balance: dS = Inflows - Outflows
        inflows = (
            d_slurry_water_in_m3
            + d_rain_in_m3
            + d_runoff_in_m3
            + d_dewater_in_m3
            + d_transfer_in_m3
        )
        outflows = (
            d_entrained_out_m3
            + d_evap_out_m3
            + d_seepage_out_m3
            + d_reclaim_out_m3
            + d_transfer_out_m3
            + d_overflow_out_m3
            + d_discharge_out_m3
        )
        self.pond_volume_m3 += (inflows - outflows)

        return {
            "ref_solids_t": self.solids_t,
            "ref_beach_vol_m3": self.beach_volume_m3,
            "ref_beach_elev_m": self.beach_elevation_m,
            "ref_pond_vol_m3": self.pond_volume_m3,
            "ref_pond_elev_m": self.pond_elevation_m,
            "ref_freeboard_m": self.freeboard_m,
            "slurry_water_formula_err_m3": abs(d_slurry_water_in_m3 - expected_slurry_w),
            "entrained_formula_err_m3": abs(d_entrained_out_m3 - expected_entrained),
        }


def write_v9_tsf_plots_svg(rows: list[dict[str, Any]], out_path: str | Path, title: str = "PitCraft V9 — TSF Robustness Verification (Sim vs. Independent Reference)") -> Path:
    """Render a crisp 3-panel SVG chart: (1) Solids/Beach, (2) Pond Volume & Level, (3) Freeboard & Raises."""
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    W, H = 1120, 760
    xs = [float(r["sim_day"]) for r in rows]
    x_min, x_max = (min(xs), max(xs)) if xs else (0.0, 1.0)
    if x_max <= x_min:
        x_max = x_min + 1.0

    def _panel(py: float, ph: float, label: str, unit: str, series: list[tuple[str, str, str, list[float]]], hline: tuple[float, str, str] | None = None) -> str:
        px, pw = 88.0, W - 130.0
        vals = [v for _, _, _, arr in series for v in arr if math.isfinite(v)]
        if hline is not None:
            vals.append(hline[0])
        y_min = min(vals) if vals else 0.0
        y_max = max(vals) if vals else 1.0
        if y_max <= y_min:
            y_max = y_min + 1.0
        pad = (y_max - y_min) * 0.12
        y_lo = min(0.0, y_min) if y_min >= 0 else y_min - pad
        y_hi = y_max + pad

        def sx(x: float) -> float:
            return px + ((x - x_min) / (x_max - x_min)) * pw

        def sy(y: float) -> float:
            return py + ph - ((y - y_lo) / (y_hi - y_lo)) * ph

        parts = [
            f'<rect x="{px:.1f}" y="{py:.1f}" width="{pw:.1f}" height="{ph:.1f}" fill="#111827" stroke="#334155" stroke-width="1" rx="4"/>',
            f'<text x="{px:.1f}" y="{py - 8:.1f}" fill="#f1f5f9" font-size="13" font-weight="700">{label} ({unit})</text>',
        ]
        # Grid & y ticks
        for k in range(5):
            frac = k / 4.0
            yv = y_lo + (y_hi - y_lo) * frac
            yy = sy(yv)
            parts.append(f'<line x1="{px:.1f}" y1="{yy:.1f}" x2="{px + pw:.1f}" y2="{yy:.1f}" stroke="#1f2937" stroke-width="1"/>')
            parts.append(f'<text x="{px - 8:.1f}" y="{yy + 4:.1f}" fill="#94a3b8" font-size="11" text-anchor="end">{yv:,.1f}</text>')
        # Optional horizontal threshold line (e.g. 2.0 m min freeboard)
        if hline is not None:
            hy = sy(hline[0])
            parts.append(f'<line x1="{px:.1f}" y1="{hy:.1f}" x2="{px + pw:.1f}" y2="{hy:.1f}" stroke="{hline[1]}" stroke-width="1.4" stroke-dasharray="6,4"/>')
            parts.append(f'<text x="{px + pw - 6:.1f}" y="{hy - 5:.1f}" fill="{hline[1]}" font-size="10.5" text-anchor="end">{hline[2]}</text>')
        # Series polylines
        for idx, (name, color, dash, arr) in enumerate(series):
            pts = " ".join(f"{sx(x):.1f},{sy(y):.1f}" for x, y in zip(xs, arr))
            da = f' stroke-dasharray="{dash}"' if dash else ""
            parts.append(f'<polyline fill="none" stroke="{color}" stroke-width="2.2"{da} points="{pts}"/>')
            ly = py - 8.0
            tx = px + pw - (len(series) - idx) * 160.0
            parts.append(f'<line x1="{tx:.1f}" y1="{ly - 4:.1f}" x2="{tx + 20:.1f}" y2="{ly - 4:.1f}" stroke="{color}" stroke-width="2.5"{da}/>')
            parts.append(f'<text x="{tx + 25:.1f}" y="{ly:.1f}" fill="#cbd5e1" font-size="11">{name}</text>')
        return "\n".join(parts)

    p1 = _panel(
        68.0, 175.0, "1. TSF Settled Tailings Solids", "kt",
        [
            ("Sim Solids (kt)", "#38bdf8", "", [float(r["sim_solids_t"]) / 1000.0 for r in rows]),
            ("Ref Solids (kt)", "#fbbf24", "5,4", [float(r["ref_solids_t"]) / 1000.0 for r in rows]),
        ],
    )
    p2 = _panel(
        295.0, 175.0, "2. TSF Supernatant Pond Volume", "m³",
        [
            ("Sim Pond (m³)", "#34d399", "", [float(r["sim_pond_vol_m3"]) for r in rows]),
            ("Ref Pond (m³)", "#f472b6", "5,4", [float(r["ref_pond_vol_m3"]) for r in rows]),
        ],
    )
    p3 = _panel(
        522.0, 175.0, "3. TSF Freeboard &amp; Dam Crest Height", "m",
        [
            ("Sim Freeboard (m)", "#60a5fa", "", [float(r["sim_freeboard_m"]) for r in rows]),
            ("Ref Freeboard (m)", "#f59e0b", "5,4", [float(r["ref_freeboard_m"]) for r in rows]),
            ("Dam Height (m)", "#a78bfa", "2,3", [float(r["dam_height_m"]) for r in rows]),
        ],
        hline=(2.0, "#ef4444", "2.0 m Min Safety Freeboard"),
    )

    max_w_err = max((abs(float(r["pond_vol_err_m3"])) for r in rows), default=0.0)
    max_s_err = max((abs(float(r["solids_err_t"])) for r in rows), default=0.0)
    max_fb_err = max((abs(float(r["freeboard_err_m"])) for r in rows), default=0.0)

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" style="background:#0b1220;font-family:system-ui,-apple-system,sans-serif">
  <text x="88" y="30" fill="#f8fafc" font-size="17" font-weight="700">{title}</text>
  <text x="88" y="48" fill="#94a3b8" font-size="11.5">Max Sim vs. Ref Error: Solids {max_s_err:.2e} t · Pond {max_w_err:.2e} m³ · Freeboard {max_fb_err:.2e} m · Horizon {x_min:.0f}–{x_max:.0f} days ({len(rows)} trace steps)</text>
  {p1}
  {p2}
  {p3}
  <text x="{W/2:.1f}" y="{H - 18}" fill="#94a3b8" font-size="12" text-anchor="middle">Simulation Time (Days) — Solid = PitCraft Sim · Dashed = Independent Plain-Python Reference Model</text>
</svg>
"""
    p.write_text(svg, encoding="utf-8")
    return p
