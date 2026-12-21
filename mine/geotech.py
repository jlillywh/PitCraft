"""Geotechnical open-pit wall slope stability model (Culmann / Mohr-Coulomb).

Pure Python (no Django imports). Computes overall inter-ramp slope angle and
Factor of Safety (FoS) for stepped open-pit walls as a function of:
- Bench geometry (bench height, batter angle, catch berm width)
- Excavated or design wall height (depth)
- Rock mass shear strength (cohesion c in kPa, friction angle phi in deg)
  depth-weighted across the actual geological domains intersected by the pit
- Groundwater pore-pressure ratio (ru), driven by pit water & dewatering state.
"""
from __future__ import annotations

import math

from .terrain import EPS, bench_setback

GRAVITY_M_S2 = 9.81

# Realistic fractured/blasted open-pit rock-mass shear strength parameters by weathering domain
# (conservative rock-mass equivalents, much lower than intact lab core strength)
DOMAIN_STRENGTH: dict[str, dict[str, float]] = {
    "overburden": {"c_kpa": 8.0, "phi_deg": 28.0, "rqd_pct": 30.0},
    "oxide": {"c_kpa": 24.0, "phi_deg": 32.0, "rqd_pct": 55.0},
    "transition": {"c_kpa": 40.0, "phi_deg": 35.0, "rqd_pct": 72.0},
    "sulfide": {"c_kpa": 58.0, "phi_deg": 38.0, "rqd_pct": 88.0},
}


def overall_slope_angle_deg(
    bench_height_m: float,
    batter_angle_deg: float,
    berm_width_m: float,
) -> float:
    """Inter-ramp / overall stepped slope angle (degrees from horizontal)."""
    bh = float(bench_height_m)
    sb = bench_setback(bh, float(batter_angle_deg), float(berm_width_m))
    if sb <= EPS:
        return 90.0
    return math.degrees(math.atan2(bh, sb))


def culmann_fos(
    height_m: float,
    slope_angle_deg: float,
    cohesion_kpa: float,
    phi_deg: float,
    unit_weight_kn_m3: float = 26.5,
    ru: float = 0.05,
) -> float:
    """Culmann / Mohr-Coulomb planar slope Factor of Safety on critical plane beta = (alpha + phi)/2.

    Works smoothly across all angles from gentle slopes up to 90 deg vertical faces.
    Returns a float capped at 9.99 for very shallow/flat excavations.
    """
    h = max(0.5, float(height_m))
    alpha_deg = min(max(float(slope_angle_deg), 5.0), 90.0)
    phi = min(max(float(phi_deg), 5.0), 65.0)
    c = max(0.0, float(cohesion_kpa))
    gamma = max(1.0, float(unit_weight_kn_m3))
    ru_c = min(max(float(ru), 0.0), 0.65)

    def _wedge_fos(a_deg: float) -> float:
        a_rad = math.radians(a_deg)
        b_deg = min(0.5 * (a_deg + phi), a_deg - 0.5)
        b_rad = math.radians(b_deg)
        cot_b = 1.0 / math.tan(b_rad)
        cot_a = 0.0 if abs(a_deg - 90.0) <= EPS else 1.0 / math.tan(a_rad)
        w_area = 0.5 * h * h * max(cot_b - cot_a, 1e-6)
        w_kn = gamma * w_area
        p_len = h / math.sin(b_rad)
        res = c * p_len + w_kn * math.cos(b_rad) * (1.0 - ru_c) * math.tan(phi_rad)
        drv = max(w_kn * math.sin(b_rad), 1e-6)
        return res / drv

    # For slopes gentler than the friction angle (alpha <= phi + 0.5), extend continuously from the
    # Culmann boundary at (phi + 0.5) with additional frictional margin so flattening always raises FoS.
    phi_rad = math.radians(phi)
    if alpha_deg <= phi + 0.5:
        a_bound = min(89.5, phi + 0.5)
        base_fos = _wedge_fos(a_bound)
        tan_a = max(math.tan(math.radians(alpha_deg)), 1e-4)
        tan_b = max(math.tan(math.radians(a_bound)), 1e-4)
        extra_fric = max(0.0, (1.0 - ru_c) * math.tan(phi_rad) * (1.0 / tan_a - 1.0 / tan_b))
        return round(min(9.99, base_fos + extra_fric), 2)

    return round(min(9.99, _wedge_fos(alpha_deg)), 2)


def effective_wall_strength(
    depth_m: float,
    overburden_depth_m: float = 4.0,
    oxide_depth_m: float = 18.0,
    transition_depth_m: float = 26.0,
) -> tuple[float, float, str]:
    """Depth-weighted rock mass cohesion (kPa), friction angle (deg), and dominant domain."""
    d = max(0.5, float(depth_m))
    ob = min(d, max(0.0, float(overburden_depth_m)))
    ox = min(d, max(ob, float(oxide_depth_m))) - ob
    tr = min(d, max(ob + ox, float(transition_depth_m))) - (ob + ox)
    su = max(0.0, d - (ob + ox + tr))

    weights = {
        "overburden": ob / d,
        "oxide": ox / d,
        "transition": tr / d,
        "sulfide": su / d,
    }
    c_eff = sum(w * DOMAIN_STRENGTH[k]["c_kpa"] for k, w in weights.items())
    phi_eff = sum(w * DOMAIN_STRENGTH[k]["phi_deg"] for k, w in weights.items())
    dominant = max(weights.items(), key=lambda kv: kv[1])[0]
    return c_eff, phi_eff, dominant


def evaluate_pit_stability(
    *,
    depth_m: float,
    bench_height_m: float,
    batter_angle_deg: float,
    berm_width_m: float,
    density_t_m3: float = 2.7,
    overburden_depth_m: float = 4.0,
    oxide_depth_m: float = 18.0,
    transition_depth_m: float = 26.0,
    dewatering_on: bool = True,
    pit_water_m3: float = 0.0,
    pit_area_m2: float = 4800.0,
    min_safe_fos: float = 1.30,
    critical_fos: float = 1.10,
) -> dict:
    """Evaluate overall stepped pit wall slope stability and return engineering diagnostics."""
    d = max(0.5, float(depth_m))
    osa = overall_slope_angle_deg(bench_height_m, batter_angle_deg, berm_width_m)
    gamma = float(density_t_m3) * GRAVITY_M_S2
    c_eff, phi_eff, dom = effective_wall_strength(
        d,
        overburden_depth_m=overburden_depth_m,
        oxide_depth_m=oxide_depth_m,
        transition_depth_m=transition_depth_m,
    )

    # Pore pressure ratio ru: drained (~0.05) when dewatering is on, rises up to 0.40 when wet/undrained
    area = max(float(pit_area_m2), 100.0)
    water_depth_m = max(0.0, float(pit_water_m3)) / area
    if dewatering_on:
        ru = min(0.18, 0.05 + 0.04 * water_depth_m)
    else:
        ru = min(0.42, 0.22 + 0.06 * water_depth_m)

    fos_full = culmann_fos(d, osa, c_eff, phi_eff, unit_weight_kn_m3=gamma, ru=ru)
    # Also check the weathered upper slope (overburden + oxide) as a potential shallow failure mode
    d_upper = min(d, max(float(overburden_depth_m), float(oxide_depth_m)))
    c_up, phi_up, _ = effective_wall_strength(
        d_upper,
        overburden_depth_m=overburden_depth_m,
        oxide_depth_m=oxide_depth_m,
        transition_depth_m=transition_depth_m,
    )
    fos_upper = culmann_fos(d_upper, osa, c_up, phi_up, unit_weight_kn_m3=gamma, ru=ru)
    fos = min(fos_full, fos_upper)
    if fos >= float(min_safe_fos):
        status = "safe"
    elif fos >= float(critical_fos):
        status = "caution"
    else:
        status = "unstable"

    return {
        "overall_slope_deg": round(osa, 1),
        "wall_fos": fos,
        "stability_status": status,
        "pore_pressure_ru": round(ru, 2),
        "effective_cohesion_kpa": round(c_eff, 1),
        "effective_phi_deg": round(phi_eff, 1),
        "dominant_domain": dom,
        "setback_m": round(bench_setback(bench_height_m, batter_angle_deg, berm_width_m), 2),
    }
