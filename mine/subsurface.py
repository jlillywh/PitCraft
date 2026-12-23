"""Subsurface 3D orebody modelling, drillhole interpolation, and payload export.

Pure Python + NumPy (no Django imports). Supports two subsurface views:
- ``"true"``: ground-truth 3D ``BlockModel`` masked to rock still in place
  (carved dynamically as pits excavate downward).
- ``"drilled"``: 3D anisotropic Inverse Distance Weighting (IDW^2) resource
  model estimated strictly from exploration drillholes (zero leakage of
  un-drilled blocks).
"""
from __future__ import annotations

import base64

import numpy as np

from .geology import (
    DOMAIN_NAMES,
    DOMAIN_SULFIDE,
    EPS,
    BlockModel,
    Drillhole,
    grams_to_oz,
)
from .terrain import Terrain


def in_place_block_mask(block_model: BlockModel, terrain: Terrain) -> np.ndarray:
    """Boolean mask ``(nz, ny, nx)``: True where block center is at or below current terrain."""
    nz, ny, nx = block_model.nz, block_model.ny, block_model.nx
    cell = float(terrain.cell)
    bxy = float(block_model.block_xy)

    # Compute mean surface elevation over each horizontal block footprint
    ix_coords = np.arange(nx, dtype=np.float64)
    jy_coords = np.arange(ny, dtype=np.float64)

    # Fast exact footprint averaging when block_xy is an integer multiple of cell size
    ratio = bxy / cell
    if abs(ratio - round(ratio)) < 1e-6 and int(round(ratio)) >= 1:
        step = int(round(ratio))
        h_ny, h_nx = terrain.heights.shape
        if h_ny == ny * step and h_nx == nx * step:
            surf_z = terrain.heights.reshape(ny, step, nx, step).mean(axis=(1, 3))
        else:
            cx_i = np.clip(((ix_coords + 0.5) * ratio).astype(np.int64), 0, h_nx - 1)
            cy_j = np.clip(((jy_coords + 0.5) * ratio).astype(np.int64), 0, h_ny - 1)
            surf_z = terrain.heights[np.ix_(cy_j, cx_i)]
    else:
        h_ny, h_nx = terrain.heights.shape
        cx_i = np.clip(((ix_coords + 0.5) * bxy / cell).astype(np.int64), 0, h_nx - 1)
        cy_j = np.clip(((jy_coords + 0.5) * bxy / cell).astype(np.int64), 0, h_ny - 1)
        surf_z = terrain.heights[np.ix_(cy_j, cx_i)]

    z_mids = block_model.ground_elevation_m - (np.arange(nz, dtype=np.float64) + 0.5) * block_model.block_z
    # A block is still in place if its center lies at or below the current excavated surface
    return z_mids[:, None, None] <= (surf_z[None, :, :] + EPS)


def interpolate_drillholes_idw(
    block_model: BlockModel,
    drillholes: list[Drillhole],
    power: float = 2.0,
    search_radius_m: float = 95.0,
    anisotropy_z: float = 2.5,
    cu_eq_factor: float = 0.0,
    max_samples: int = 12,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Estimate 3D grade, domain, PAF, and support mask strictly from drillholes via anisotropic IDW.

    Caps each block's neighborhood to the ``max_samples`` nearest drill samples inside
    ``search_radius_m`` (standard JORC/NI 43-101 IDW practice) so dense infill drilling
    converges cleanly toward true local grades without over-smoothing from distant barren holes.

    Returns ``(grade_grid, domain_grid, paf_grid, support_mask)`` each of shape ``(nz, ny, nx)``.
    Blocks further than ``search_radius_m`` (anisotropic distance) from all drill samples
    receive ``grade = 0.0`` and ``support_mask = False`` so estimates stay localized around
    drilled ground.
    """
    nz, ny, nx = block_model.nz, block_model.ny, block_model.nx
    grade_out = np.zeros((nz, ny, nx), dtype=np.float32)
    domain_out = np.zeros((nz, ny, nx), dtype=np.uint8)
    paf_out = np.zeros((nz, ny, nx), dtype=np.uint8)
    support_out = np.zeros((nz, ny, nx), dtype=bool)

    if not drillholes:
        return grade_out, domain_out, paf_out, support_out

    dom_to_idx = {name: i for i, name in enumerate(DOMAIN_NAMES)}
    sx_list: list[float] = []
    sy_list: list[float] = []
    sd_list: list[float] = []
    sg_list: list[float] = []
    sdom_list: list[int] = []
    spaf_list: list[float] = []

    for dh in drillholes:
        for iv in dh.intervals:
            sx_list.append(float(dh.x))
            sy_list.append(float(dh.y))
            if "z_mid" in iv:
                sd_val = float(block_model.ground_elevation_m) - float(iv["z_mid"])
            else:
                sd_val = float(block_model.ground_elevation_m) - (
                    float(dh.collar_z) - 0.5 * (float(iv["from_m"]) + float(iv["to_m"]))
                )
            sd_list.append(sd_val)
            if block_model.deposit == "gold_copper" and cu_eq_factor > 0.0:
                g_val = float(iv.get("au_gt", iv.get("grade_gt", 0.0))) + float(iv.get("cu_pct", 0.0)) * cu_eq_factor
            else:
                g_val = float(iv.get("grade_gt", 0.0))
            sg_list.append(g_val)
            sdom_list.append(dom_to_idx.get(str(iv.get("domain", "overburden")), 0))
            spaf_list.append(1.0 if bool(iv.get("paf", False)) else 0.0)

    if not sx_list:
        return grade_out, domain_out, paf_out, support_out

    sx = np.asarray(sx_list, dtype=np.float32)
    sy = np.asarray(sy_list, dtype=np.float32)
    sd = np.asarray(sd_list, dtype=np.float32)
    sg = np.asarray(sg_list, dtype=np.float32)
    sdom = np.asarray(sdom_list, dtype=np.uint8)
    spaf = np.asarray(spaf_list, dtype=np.float32)

    xs = ((np.arange(nx, dtype=np.float32) + 0.5) * np.float32(block_model.block_xy))
    ys = ((np.arange(ny, dtype=np.float32) + 0.5) * np.float32(block_model.block_xy))
    ds = ((np.arange(nz, dtype=np.float32) + 0.5) * np.float32(block_model.block_z))
    yy, xx = np.meshgrid(ys, xs, indexing="ij")
    xx_flat = xx.reshape(-1)  # (ny*nx,)
    yy_flat = yy.reshape(-1)

    # Precompute horizontal squared distance from every column to every sample
    dx = xx_flat[:, None] - sx[None, :]
    dy = yy_flat[:, None] - sy[None, :]
    r2_xy = dx * dx + dy * dy  # (ny*nx, n_samples)

    r_max2 = np.float32(search_radius_m * search_radius_m)
    az2 = np.float32(anisotropy_z * anisotropy_z)
    half_pow = np.float32(0.5 * power)
    soft_eps2 = np.float32(1.0)  # 1 m^2 smoothing prevents division by zero at sample centers

    # Evaluate slice-by-slice in kz to keep peak memory small and fast
    for kz in range(nz):
        dd = np.float32(ds[kz]) - sd[None, :]
        r2 = r2_xy + az2 * (dd * dd)
        within = r2 <= r_max2
        has_support = within.any(axis=1)
        if not has_support.any():
            continue

        r2_sub = r2[has_support]
        k = max(1, int(max_samples)) if max_samples else 0
        if k > 0 and r2_sub.shape[1] > k:
            # Cap search neighborhood to k nearest samples (O(N) via argpartition)
            idx_k = np.argpartition(r2_sub, k, axis=1)[:, :k]
            r2_k = np.take_along_axis(r2_sub, idx_k, axis=1)
            within_k = r2_k <= r_max2
            if abs(power - 2.0) < 1e-6:
                w = np.where(within_k, np.float32(1.0) / (r2_k + soft_eps2), np.float32(0.0))
            else:
                w = np.where(within_k, np.power(r2_k + soft_eps2, -half_pow), np.float32(0.0))
            w_sum = np.maximum(w.sum(axis=1), np.float32(1e-12))
            g_est = (w * sg[idx_k]).sum(axis=1) / w_sum
            paf_est = (w * spaf[idx_k]).sum(axis=1) / w_sum
            nearest_local = np.argmin(r2_k, axis=1)
            nearest_idx = idx_k[np.arange(idx_k.shape[0]), nearest_local]
        else:
            within_sub = within[has_support]
            # IDW weights (zero outside search radius)
            if abs(power - 2.0) < 1e-6:
                w = np.where(within_sub, np.float32(1.0) / (r2_sub + soft_eps2), np.float32(0.0))
            else:
                w = np.where(within_sub, np.power(r2_sub + soft_eps2, -half_pow), np.float32(0.0))

            w_sum = np.maximum(w.sum(axis=1), np.float32(1e-12))
            g_est = (w @ sg) / w_sum
            paf_est = (w @ spaf) / w_sum
            nearest_idx = np.argmin(r2_sub, axis=1)
        dom_est = sdom[nearest_idx]

        g_slice = np.zeros(ny * nx, dtype=np.float32)
        d_slice = np.zeros(ny * nx, dtype=np.uint8)
        p_slice = np.zeros(ny * nx, dtype=np.uint8)
        g_slice[has_support] = g_est
        d_slice[has_support] = dom_est
        p_slice[has_support] = (paf_est >= 0.5).astype(np.uint8)

        grade_out[kz] = g_slice.reshape(ny, nx)
        domain_out[kz] = d_slice.reshape(ny, nx)
        paf_out[kz] = p_slice.reshape(ny, nx)
        support_out[kz] = has_support.reshape(ny, nx)

    return grade_out, domain_out, paf_out, support_out


def _effective_true_grade_grid(sim) -> np.ndarray:
    """Return primary (or AuEq for gold_copper) grade grid from ``sim.block_model``."""
    bm: BlockModel = sim.block_model
    if bm.deposit == "gold_copper":
        # Match haulage.py gold-equivalent formula (Au g/t + Cu% * cu_price_per_pct / au_price_per_g)
        au_price_g = max(float(getattr(sim, "gold_price_usd_oz", 2600.0)) / 31.1034768, 1e-6)
        cu_price_t = float(getattr(sim, "copper_price_usd_t", 9000.0))
        cu_eq_factor = (cu_price_t * 0.01) / au_price_g
        return (bm.grades["Au"] + bm.grades["Cu"] * cu_eq_factor).astype(np.float32)
    return bm.grades_gt.astype(np.float32)


def build_orebody_payload(
    sim,
    source: str = "drilled",
    cutoff: float | None = None,
    include_mined: bool = False,
    min_holes: int | None = None,
) -> dict:
    """Build compact 3D subsurface orebody payload for browser Three.js visualization.

    Defaults to ``source="drilled"`` (3D IDW estimated strictly from exploration drillholes),
    gated by ``min_holes`` (from ``[drilling].min_holes_for_3d``, default 4). When fewer than
    ``min_holes`` have been drilled, returns ``ready=False`` and zeroed grids so the viewer
    shows only the underground drillhole sticks and strata until sufficient drilling is done.

    Returns grid metadata, in-place grade-tonnage resource summary, and base64-encoded
    flat typed arrays in C-order ``(nz, ny, nx)``:
    - ``grade_b64``: little-endian ``float32`` (0.0 for already-mined blocks when ``include_mined=False``)
    - ``domain_b64``: ``uint8`` domain code (0=overburden, 1=oxide, 2=transition, 3=sulfide)
    - ``flags_b64``: ``uint8`` bitmask (`bit 0` = in-place unmined, `bit 1` = PAF, `bit 2` = drill-supported)
    """
    src = str(source or "drilled").strip().lower()
    if src not in ("true", "drilled"):
        raise ValueError(f"Unknown orebody source {source!r}; use 'drilled' or 'true'.")

    bm: BlockModel = sim.block_model
    terrain: Terrain = sim.terrain
    in_place = in_place_block_mask(bm, terrain)
    co = float(sim.cutoff_grade_gt if cutoff is None else cutoff)

    cfg_dr = getattr(sim, "cfg", {}).get("drilling", {}) if hasattr(sim, "cfg") else {}
    min_h = max(1, int(cfg_dr.get("min_holes_for_3d", 4) if min_holes is None else min_holes))

    dh_map = getattr(getattr(sim, "mine_layout", None), "drillholes", None)
    if isinstance(dh_map, dict):
        drillholes = list(dh_map.values())
    elif dh_map is not None:
        drillholes = list(dh_map)
    else:
        drillholes = []

    n_holes = len(drillholes)
    au_price_g = max(float(getattr(sim, "gold_price_usd_oz", 2600.0)) / 31.1034768, 1e-6)
    cu_price_t = float(getattr(sim, "copper_price_usd_t", 9000.0))
    cu_eq_factor = (cu_price_t * 0.01) / au_price_g if bm.deposit == "gold_copper" else 0.0

    if src == "drilled":
        ready = n_holes >= min_h
        holes_needed = max(0, min_h - n_holes)
        if not ready:
            raw_grade = np.zeros(bm.domains.shape, dtype=np.float32)
            dom_grid = np.zeros(bm.domains.shape, dtype=np.uint8)
            paf_grid = np.zeros(bm.domains.shape, dtype=np.uint8)
            support = np.zeros(bm.domains.shape, dtype=bool)
            resource_class = "Insufficient data"
        else:
            raw_grade, dom_grid, paf_grid, support = interpolate_drillholes_idw(
                bm, drillholes, cu_eq_factor=cu_eq_factor
            )
            if n_holes >= 16:
                resource_class = "Measured (dense grid)"
            elif n_holes >= 9:
                resource_class = "Indicated (infill drilling)"
            else:
                resource_class = "Inferred (early exploration)"
    else:
        ready = True
        holes_needed = 0
        resource_class = "Ground truth (spoiler)"
        raw_grade = _effective_true_grade_grid(sim)
        dom_grid = bm.domains.astype(np.uint8)
        paf_grid = (
            (bm.domains == DOMAIN_SULFIDE).astype(np.uint8)
            if bm.paf_sulfide
            else np.zeros_like(dom_grid, dtype=np.uint8)
        )
        support = np.ones_like(in_place, dtype=bool)

    active_mask = support if include_mined else (in_place & support)
    grade_grid = np.where(active_mask, raw_grade, np.float32(0.0)).astype("<f4")

    flags = np.zeros(bm.domains.shape, dtype=np.uint8)
    flags |= in_place.astype(np.uint8)
    flags |= (paf_grid.astype(np.uint8) << 1)
    flags |= (support.astype(np.uint8) << 2)

    # Compute in-place resource summary at the requested cutoff
    block_vol_m3 = float(bm.block_xy * bm.block_xy * bm.block_z)
    block_tonnes = block_vol_m3 * float(sim.density)
    ore_mask = active_mask & (grade_grid >= co - EPS)
    ore_blocks = int(ore_mask.sum())
    ore_tonnes = ore_blocks * block_tonnes
    avg_grade = float(grade_grid[ore_mask].mean()) if ore_blocks > 0 else 0.0
    paf_ore_blocks = int((ore_mask & (paf_grid > 0)).sum())
    paf_pct = (100.0 * paf_ore_blocks / ore_blocks) if ore_blocks > 0 else 0.0

    # Contained primary metal in place
    if bm.primary_element == "Au":
        metal_val = grams_to_oz(ore_tonnes * avg_grade)
        metal_unit = "oz Au" if bm.deposit == "gold" else "oz AuEq"
    elif bm.primary_element == "Cu":
        metal_val = ore_tonnes * (avg_grade / 100.0)
        metal_unit = "t Cu"
    else:
        metal_val = ore_tonnes * (avg_grade / 100.0)
        metal_unit = "t Fe"

    domain_tonnes = {
        name: round(int((ore_mask & (dom_grid == idx)).sum()) * block_tonnes, 1)
        for idx, name in enumerate(DOMAIN_NAMES)
    }

    max_grade = float(grade_grid.max()) if grade_grid.size else 0.0
    if max_grade <= 0.0:
        # Keep sensible slider range even before any drillholes are placed
        max_grade = float(bm.preset["default_cutoff"]) * 4.0

    return {
        "source": src,
        "include_mined": bool(include_mined),
        "deposit": bm.deposit,
        "deposit_label": bm.preset["label"],
        "primary_element": bm.primary_element,
        "unit": "g/t AuEq" if bm.deposit == "gold_copper" else bm.unit,
        "cutoff": round(co, 3),
        "max_grade": round(max_grade, 3),
        "drillhole_count": n_holes,
        "min_holes_for_3d": min_h,
        "ready": bool(ready),
        "holes_needed": holes_needed,
        "resource_class": resource_class,
        "nx": bm.nx,
        "ny": bm.ny,
        "nz": bm.nz,
        "block_xy": bm.block_xy,
        "block_z": bm.block_z,
        "width_m": bm.width_m,
        "length_m": bm.length_m,
        "max_depth_m": bm.max_depth_m,
        "ground_elevation_m": bm.ground_elevation_m,
        "z_ref": float(terrain.original.min()),
        "density_t_m3": float(sim.density),
        "block_tonnes": round(block_tonnes, 2),
        "summary": {
            "in_place_blocks": ore_blocks,
            "in_place_tonnes": round(ore_tonnes, 1),
            "in_place_avg_grade": round(avg_grade, 3),
            "in_place_metal": round(metal_val, 1),
            "metal_unit": metal_unit,
            "paf_pct": round(paf_pct, 1),
            "domain_tonnes": domain_tonnes,
            "total_in_place_blocks": int(in_place.sum()),
            "mined_blocks": int((~in_place).sum()),
        },
        "grade_b64": base64.b64encode(grade_grid.tobytes()).decode("ascii"),
        "domain_b64": base64.b64encode(dom_grid.tobytes()).decode("ascii"),
        "flags_b64": base64.b64encode(flags.tobytes()).decode("ascii"),
    }
