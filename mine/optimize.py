"""Phase 16a: Optimised Pit Shells (Nested Floating-Cone / Pseudoflow Approx) & Lane-Style Cut-Off Grade.

Fast (< 50 ms), physically honest 3D block-model optimisation built for both students
(plain-language visual shells + "why" explanations) and Engineer View (RF nested shells,
strip ratio, marginal breakeven vs Lane-optimal NPV cutoff curve).
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from .geology import TROY_OZ_G, BlockModel
from .plant import PROCESSING_ROUTES


def _economic_params(cfg: dict, block_model: BlockModel) -> dict[str, float]:
    ec = cfg.get("economics", {})
    mat = cfg.get("material", {})
    bl = cfg.get("blasting", {})
    pl = cfg.get("plant", {})
    pd = cfg.get("pit_design", {})

    density = float(mat.get("bank_density_t_m3", 2.7))
    pf = float(bl.get("powder_factor_kg_t", 0.25))
    route = str(pl.get("route", block_model.preset.get("default_route", "cil"))).lower()
    rspec = PROCESSING_ROUTES.get(route, PROCESSING_ROUTES["cil"])
    recovery = float(rspec["default_recovery"] if route != "cil" else pl.get("recovery", rspec["default_recovery"]))
    proc_cost = float(rspec.get("cost_usd_t", ec.get("processing_cost_usd_t", 18.0)))
    mine_cost = (
        float(ec.get("mining_cost_usd_t", 3.20))
        + pf * float(ec.get("explosives_cost_usd_kg", 1.50))
        + float(ec.get("haul_cost_usd_tkm", 0.35)) * 0.35  # ~350 m nominal haul
    )
    tpd = max(500.0, float(pl.get("throughput_tpd", 4000.0)))
    ga_day = float(ec.get("ga_cost_usd_day", 15000.0))
    discount = float(cfg.get("closure", {}).get("discount_rate_annual", 0.08))

    return {
        "density": density,
        "route": route,
        "recovery": recovery,
        "proc_cost_t": proc_cost,
        "mine_cost_t": mine_cost,
        "tpd": tpd,
        "ga_day": ga_day,
        "discount": discount,
        "au_price_g": float(ec.get("gold_price_usd_oz", 2600.0)) / TROY_OZ_G,
        "cu_price_t": float(ec.get("copper_price_usd_t", 9000.0)),
        "fe_price_t": float(ec.get("iron_price_usd_t", 110.0)),
        "bench_h": float(cfg.get("pit", {}).get("bench_height_m", 5.0)),
        "batter_deg": float(pd.get("batter_angle_deg", 70.0)),
        "berm_m": float(pd.get("berm_width_m", 4.0)),
    }


def _block_revenue_per_t(block_model: BlockModel, p: dict[str, float], rf: float = 1.0) -> np.ndarray:
    """Gross recoverable revenue ($/t) per block if processed at revenue factor ``rf``."""
    rec = p["recovery"]
    dep = block_model.deposit
    if dep == "gold":
        return block_model.grades["Au"] * rec * p["au_price_g"] * rf
    if dep == "gold_copper":
        rev_au = block_model.grades["Au"] * rec * p["au_price_g"] * rf
        rev_cu = (block_model.grades["Cu"] / 100.0) * min(0.90, rec) * p["cu_price_t"] * rf
        return rev_au + rev_cu
    if dep == "copper":
        return (block_model.grades["Cu"] / 100.0) * rec * p["cu_price_t"] * rf
    # Iron ore: only payable when above ~45% Fe
    fe = block_model.grades["Fe"]
    return np.where(fe >= 45.0, (fe / 62.0) * rec * p["fe_price_t"] * rf, 0.0)


def surface_k_grid(block_model: BlockModel, terrain=None, *, use_original: bool = False) -> np.ndarray | None:
    """Return ``(ny, nx)`` first in-place ``kz`` block index beneath ``terrain`` (or ``None`` if flat/omitted).

    Matches ``subsurface.in_place_block_mask`` exactly when ``use_original=False``: block ``(kz, jy, ix)``
    has center elevation ``ground_elevation_m - (kz + 0.5) * block_z <= surf_z[jy, ix]`` iff
    ``kz >= k_surf[jy, ix]``. Pass ``use_original=True`` to query natural pre-earthworks ground
    (e.g. beneath a graded pad or stacked waste dump).
    """
    if terrain is None:
        return None
    nx, ny, nz = block_model.nx, block_model.ny, block_model.nz
    bxy = float(block_model.block_xy)
    bz = float(block_model.block_z)
    cell = float(terrain.cell)
    h_grid = terrain.original if use_original else terrain.heights
    h_ny, h_nx = h_grid.shape
    ratio = bxy / cell
    if abs(ratio - round(ratio)) < 1e-6 and int(round(ratio)) >= 1:
        step = int(round(ratio))
        if h_ny == ny * step and h_nx == nx * step:
            surf_z = h_grid.reshape(ny, step, nx, step).mean(axis=(1, 3))
        else:
            cx_i = np.clip(((np.arange(nx, dtype=np.float64) + 0.5) * ratio).astype(np.int64), 0, h_nx - 1)
            cy_j = np.clip(((np.arange(ny, dtype=np.float64) + 0.5) * ratio).astype(np.int64), 0, h_ny - 1)
            surf_z = h_grid[np.ix_(cy_j, cx_i)]
    else:
        cx_i = np.clip(((np.arange(nx, dtype=np.float64) + 0.5) * bxy / cell).astype(np.int64), 0, h_nx - 1)
        cy_j = np.clip(((np.arange(ny, dtype=np.float64) + 0.5) * bxy / cell).astype(np.int64), 0, h_ny - 1)
        surf_z = h_grid[np.ix_(cy_j, cx_i)]

    k_first = np.ceil((float(block_model.ground_elevation_m) - surf_z) / bz - 0.5 - 1e-6).astype(np.int64)
    k_first = np.clip(k_first, 0, nz)
    return k_first if int(k_first.max()) > 0 else None


def _evaluate_pit_shell(
    block_model: BlockModel,
    p: dict[str, float],
    *,
    ix0: int,
    iy0: int,
    nx_w: int,
    ny_l: int,
    nz_d: int,
    cutoff: float,
    rf: float = 1.0,
    k_surf: np.ndarray | None = None,
    rev_per_t: np.ndarray | None = None,
) -> dict[str, Any]:
    """Evaluate a sloped-wall pit shell over local benches [0..nz_d) beneath ground surface."""
    bxy = block_model.block_xy
    bz = block_model.block_z
    block_t = bxy * bxy * bz * p["density"]
    setback_m = p["bench_h"] / math.tan(math.radians(max(45.0, min(88.0, p["batter_deg"])))) + p["berm_m"]
    setback_cells = setback_m / bxy

    if rev_per_t is None:
        rev_per_t = _block_revenue_per_t(block_model, p, rf=rf)
    primary = block_model.grades_gt

    ore_t = 0.0
    waste_t = 0.0
    grade_t_sum = 0.0
    rev_usd = 0.0
    cost_usd = 0.0

    use_dem = k_surf is not None
    n_loop = nz_d if use_dem else min(nz_d, block_model.nz)

    for k_local in range(n_loop):
        inset = int(round(k_local * setback_cells))
        x_a = ix0 + inset
        x_b = ix0 + nx_w - inset
        y_a = iy0 + inset
        y_b = iy0 + ny_l - inset
        if x_b <= x_a or y_b <= y_a:
            break
        if use_dem:
            kz_grid = k_surf[y_a:y_b, x_a:x_b] + k_local
            valid = kz_grid < block_model.nz
            if not np.any(valid):
                continue
            kz_safe = np.minimum(kz_grid, block_model.nz - 1)
            yy_idx = np.arange(y_a, y_b)[:, None]
            xx_idx = np.arange(x_a, x_b)[None, :]
            g_slice = primary[kz_safe, yy_idx, xx_idx]
            r_slice = rev_per_t[kz_safe, yy_idx, xx_idx]
            is_ore = valid & (g_slice >= cutoff) & (r_slice > p["proc_cost_t"])
            n_tot = int(np.sum(valid))
        else:
            g_slice = primary[k_local, y_a:y_b, x_a:x_b]
            r_slice = rev_per_t[k_local, y_a:y_b, x_a:x_b]
            is_ore = (g_slice >= cutoff) & (r_slice > p["proc_cost_t"])
            n_tot = int(g_slice.size)
        n_ore = int(np.sum(is_ore))
        n_waste = n_tot - n_ore

        ore_t += n_ore * block_t
        waste_t += n_waste * block_t
        if n_ore > 0:
            grade_t_sum += float(np.sum(g_slice[is_ore])) * block_t
            rev_usd += float(np.sum(r_slice[is_ore])) * block_t
        cost_usd += n_tot * block_t * p["mine_cost_t"] + n_ore * block_t * p["proc_cost_t"]

    net_usd = rev_usd - cost_usd
    sr = (waste_t / ore_t) if ore_t > 1e-6 else 99.9
    avg_grade = (grade_t_sum / ore_t) if ore_t > 1e-6 else 0.0
    return {
        "rect": [round(ix0 * bxy, 1), round(iy0 * bxy, 1), round(nx_w * bxy, 1), round(ny_l * bxy, 1)],
        "depth_m": round(nz_d * bz, 1),
        "ore_tonnes": round(ore_t, 0),
        "waste_tonnes": round(waste_t, 0),
        "strip_ratio": round(sr, 2),
        "avg_grade": round(avg_grade, 3),
        "revenue_usd": round(rev_usd, 0),
        "cost_usd": round(cost_usd, 0),
        "net_value_usd": round(net_usd, 0),
    }


def optimize_pit_shell(
    block_model: BlockModel,
    cfg: dict,
    *,
    cutoff_gt: float | None = None,
    max_depth_m: float = 40.0,
    terrain=None,
) -> dict[str, Any]:
    """Find optimal ultimate pit shell + nested starter shells (RF 0.65, 1.0) on the 3D BlockModel."""
    p = _economic_params(cfg, block_model)
    cutoff = float(block_model.preset["default_cutoff"] if cutoff_gt is None else cutoff_gt)
    bxy = block_model.block_xy
    bz = block_model.block_z
    max_nz = max(2, min(block_model.nz, int(round(float(max_depth_m) / bz))))
    k_surf = surface_k_grid(block_model, terrain)

    # Locate the peak in-place mineralized core in XY to center the fast nested floating-cone search
    rev_full = _block_revenue_per_t(block_model, p, rf=1.0)
    net_pos = np.maximum(0.0, rev_full - p["proc_cost_t"] - p["mine_cost_t"])
    if k_surf is None:
        col_val = np.sum(net_pos[:max_nz], axis=0)
    else:
        kz_axis = np.arange(block_model.nz, dtype=np.int64)[:, None, None]
        in_window = (kz_axis >= k_surf[None, :, :]) & (kz_axis < (k_surf[None, :, :] + max_nz))
        col_val = np.sum(np.where(in_window, net_pos, 0.0), axis=0)
    if float(col_val.max()) <= 0.0:
        cx_i, cy_i = block_model.nx // 2, block_model.ny // 2
    else:
        cy_i, cx_i = np.unravel_index(int(np.argmax(col_val)), col_val.shape)
        cx_i, cy_i = int(cx_i), int(cy_i)

    def _best_for_rf(rf: float) -> dict[str, Any]:
        best: dict[str, Any] | None = None
        rev_rf = rev_full if abs(rf - 1.0) < 1e-9 else _block_revenue_per_t(block_model, p, rf=rf)
        # Search candidate footprint widths, lengths, depths & small center offsets around the ore core
        for w_m in (70.0, 90.0, 110.0, 130.0):
            for l_m in (60.0, 80.0, 100.0, 120.0):
                nx_w = max(8, min(block_model.nx - 4, int(round(w_m / bxy))))
                ny_l = max(8, min(block_model.ny - 4, int(round(l_m / bxy))))
                for dx_c in (-3, 0, 3):
                    for dy_c in (-3, 0, 3):
                        ix0 = max(2, min(block_model.nx - nx_w - 2, cx_i - nx_w // 2 + dx_c))
                        iy0 = max(2, min(block_model.ny - ny_l - 2, cy_i - ny_l // 2 + dy_c))
                        for nz_d in range(3, max_nz + 1, 1):
                            ev = _evaluate_pit_shell(
                                block_model, p, ix0=ix0, iy0=iy0, nx_w=nx_w, ny_l=ny_l, nz_d=nz_d,
                                cutoff=cutoff, rf=rf, k_surf=k_surf, rev_per_t=rev_rf,
                            )
                            if best is None or ev["net_value_usd"] > best["net_value_usd"]:
                                best = ev
        assert best is not None
        best["revenue_factor"] = rf
        return best

    starter = _best_for_rf(0.65)
    ultimate = _best_for_rf(1.0)
    r = ultimate["rect"]
    why = (
        f"Optimal ultimate pit is {r[2]:.0f}x{r[3]:.0f} m to {ultimate['depth_m']:.0f} m depth "
        f"(est. ${ultimate['net_value_usd']/1e6:.2f}M net value, {ultimate['ore_tonnes']/1e3:.0f} kt ore @ "
        f"{ultimate['avg_grade']:.2f} {block_model.unit}, SR {ultimate['strip_ratio']:.2f}:1). "
        f"Start with the smaller RF 0.65 starter shell ({starter['rect'][2]:.0f}x{starter['rect'][3]:.0f} m x "
        f"{starter['depth_m']:.0f} m) for faster payback, then expand via Blueprint pushback!"
    )
    return {
        "deposit": block_model.deposit,
        "unit": block_model.unit,
        "cutoff_used": round(cutoff, 3),
        "starter_shell": starter,
        "ultimate_shell": ultimate,
        "student_why": why,
    }


def optimize_cutoff_grade(
    block_model: BlockModel,
    cfg: dict,
    *,
    pit_rect: tuple[float, float, float, float] | None = None,
    depth_m: float = 25.0,
    terrain=None,
) -> dict[str, Any]:
    """Lane-style cut-off grade optimisation sweeping candidate cutoffs to maximize discounted NPV (@8%)."""
    p = _economic_params(cfg, block_model)
    base_c = float(block_model.preset["default_cutoff"])
    bxy = block_model.block_xy
    bz = block_model.block_z
    k_surf = surface_k_grid(block_model, terrain)

    if pit_rect is None:
        sh = optimize_pit_shell(
            block_model, cfg, cutoff_gt=base_c, max_depth_m=max(25.0, depth_m), terrain=terrain
        )["ultimate_shell"]
        pit_rect = tuple(sh["rect"])
        depth_m = float(sh["depth_m"])

    ix0 = max(0, int(round(pit_rect[0] / bxy)))
    iy0 = max(0, int(round(pit_rect[1] / bxy)))
    nx_w = max(4, min(block_model.nx - ix0, int(round(pit_rect[2] / bxy))))
    ny_l = max(4, min(block_model.ny - iy0, int(round(pit_rect[3] / bxy))))
    nz_d = max(2, min(block_model.nz, int(round(depth_m / bz))))
    rev_1 = _block_revenue_per_t(block_model, p, rf=1.0)

    multipliers = (0.4, 0.6, 0.8, 1.0, 1.25, 1.5, 1.8, 2.2)
    curve: list[dict[str, Any]] = []
    best_pt: dict[str, Any] | None = None
    r_ann = p["discount"]

    for mult in multipliers:
        c_val = round(base_c * mult, 3)
        ev = _evaluate_pit_shell(
            block_model, p, ix0=ix0, iy0=iy0, nx_w=nx_w, ny_l=ny_l, nz_d=nz_d,
            cutoff=c_val, rf=1.0, k_surf=k_surf, rev_per_t=rev_1,
        )
        ore_t = ev["ore_tonnes"]
        life_days = max(1.0, ore_t / p["tpd"]) if ore_t > 0 else 0.0
        ga_total = life_days * p["ga_day"]
        undisc_cf = ev["net_value_usd"] - ga_total
        # Continuous discounting over mine life T_yr: PV factor = (1 - e^{-rT}) / (rT)
        t_yr = life_days / 365.0
        pv_fac = ((1.0 - math.exp(-r_ann * t_yr)) / (r_ann * t_yr)) if (r_ann * t_yr > 1e-4) else 1.0
        npv_usd = undisc_cf * pv_fac
        pt = {
            "cutoff": c_val,
            "ore_tonnes": ev["ore_tonnes"],
            "waste_tonnes": ev["waste_tonnes"],
            "strip_ratio": ev["strip_ratio"],
            "avg_grade": ev["avg_grade"],
            "mine_life_days": round(life_days, 1),
            "npv_usd": round(npv_usd, 0),
        }
        curve.append(pt)
        if best_pt is None or pt["npv_usd"] > best_pt["npv_usd"]:
            best_pt = pt

    assert best_pt is not None
    why = (
        f"Lane-optimal cutoff is {best_pt['cutoff']:.2f} {block_model.unit} "
        f"(est. NPV ${best_pt['npv_usd']/1e6:.2f}M over {best_pt['mine_life_days']:.0f} days @ "
        f"{best_pt['avg_grade']:.2f} {block_model.unit}). Raising cutoff sends higher-grade rock to the mill "
        f"earlier (boosting NPV), while going too high throws away profitable ore!"
    )
    return {
        "deposit": block_model.deposit,
        "unit": block_model.unit,
        "optimal_cutoff": best_pt["cutoff"],
        "optimal_npv_usd": best_pt["npv_usd"],
        "optimal_grade": best_pt["avg_grade"],
        "optimal_life_days": best_pt["mine_life_days"],
        "curve": curve,
        "student_why": why,
    }
