"""Phase 17: Friendly AI Blueprint Mentor & Deterministic Engineering Rule Reviewer.

Deterministic rule checks establish the exact engineering facts (zero hallucinated numbers),
then frame each finding in friendly, plain-language student explanations ("WHY") paired with
a one-tap Blueprint fix action that runs through PitCraft's existing tools.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from .geotech import evaluate_pit_stability
from .optimize import surface_k_grid


def _rect_ore_tonnes(
    block_model,
    density: float,
    cutoff: float,
    rect: tuple[float, float, float, float],
    terrain=None,
) -> float:
    """Compute in-place payable ore tonnes in the shallow 0-30 m horizon directly beneath ``rect``."""
    x0, y0, w, l = rect
    bxy = block_model.block_xy
    bz = block_model.block_z
    ix0 = max(0, int(math.floor(x0 / bxy)))
    iy0 = max(0, int(math.floor(y0 / bxy)))
    ix1 = min(block_model.nx, int(math.ceil((x0 + w) / bxy)))
    iy1 = min(block_model.ny, int(math.ceil((y0 + l) / bxy)))
    nz_win = min(block_model.nz, max(1, int(round(30.0 / bz))))
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    k_surf = surface_k_grid(block_model, terrain, use_original=True)
    if k_surf is None:
        sub = block_model.grades_gt[:nz_win, iy0:iy1, ix0:ix1]
        n_ore = int(np.sum(sub >= cutoff))
    else:
        ks_sub = k_surf[iy0:iy1, ix0:ix1]
        kz_axis = np.arange(block_model.nz, dtype=np.int64)[:, None, None]
        in_win = (kz_axis >= ks_sub[None, :, :]) & (kz_axis < (ks_sub[None, :, :] + nz_win))
        sub = block_model.grades_gt[:, iy0:iy1, ix0:ix1]
        n_ore = int(np.sum(in_win & (sub >= cutoff)))
    return float(n_ore) * (bxy * bxy * bz * density)


def _edge_link_points(
    rect_a: tuple[float, float, float, float],
    rect_b: tuple[float, float, float, float],
) -> list[list[float]]:
    """Return clean 2-point [start, end] coordinates linking the facing edges of two rects."""
    ax, ay, aw, al = rect_a
    bx, by, bw, bl = rect_b
    acx, acy = ax + aw * 0.5, ay + al * 0.5
    bcx, bcy = bx + bw * 0.5, by + bl * 0.5
    dx, dy = bcx - acx, bcy - acy

    def _edge_pt(x0: float, y0: float, w: float, l: float, vx: float, vy: float) -> list[float]:
        cx, cy = x0 + w * 0.5, y0 + l * 0.5
        if abs(vx) < 1e-6 and abs(vy) < 1e-6:
            return [round(cx, 1), round(cy, 1)]
        tx = (w * 0.5) / abs(vx) if abs(vx) > 1e-6 else float("inf")
        ty = (l * 0.5) / abs(vy) if abs(vy) > 1e-6 else float("inf")
        t = min(tx, ty)
        return [round(cx + vx * t, 1), round(cy + vy * t, 1)]

    return [_edge_pt(ax, ay, aw, al, dx, dy), _edge_pt(bx, by, bw, bl, -dx, -dy)]


def _find_free_rect(
    world,
    width: float,
    length: float,
    *,
    preferred_xy: tuple[float, float] | None = None,
    avoid_ore: bool = False,
    extra_occupied: list[tuple[float, float, float, float]] | None = None,
) -> tuple[float, float]:
    """Find a clean non-overlapping coordinate for a suggested facility (optionally avoiding ore)."""
    sim = world.sim
    t = sim.terrain
    layout = world.layout
    occupied: list[tuple[float, float, float, float]] = list(extra_occupied or [])
    for p in layout.pits.values():
        occupied.append(p.rect)
    for d in layout.dumps.values():
        occupied.append(d.rect)
    for pl in layout.plants.values():
        occupied.append(pl.rect)
    for tsf in layout.tsfs.values():
        occupied.append(tsf.rect)
    for wp in layout.water_ponds.values():
        occupied.append(wp.rect)

    map_w = t.nx * t.cell
    map_h = t.ny * t.cell

    def _free(cx: float, cy: float) -> bool:
        if cx < 15.0 or cy < 15.0 or cx + width > map_w - 15.0 or cy + length > map_h - 15.0:
            return False
        for ox, oy, ow, ol in occupied:
            if not (cx + width + 6.0 <= ox or ox + ow + 6.0 <= cx or cy + length + 6.0 <= oy or oy + ol + 6.0 <= cy):
                return False
        return True

    candidates: list[tuple[float, float]] = []
    if preferred_xy is not None:
        candidates.append((float(preferred_xy[0]), float(preferred_xy[1])))
    for cy in (30.0, 95.0, 165.0, 240.0, 290.0, 320.0):
        for cx in (35.0, 110.0, 215.0, 310.0, 385.0):
            candidates.append((cx, cy))
    # Fine fallback scan if coarse grid is busy
    for cy in range(20, max(21, int(map_h - length - 15)), 25):
        for cx in range(20, max(21, int(map_w - width - 15)), 25):
            candidates.append((float(cx), float(cy)))

    first_free: tuple[float, float] | None = None
    bm = sim.block_model
    cutoff = float(sim.cutoff_grade_gt)
    density = float(sim.density)
    for cx, cy in candidates:
        if not _free(cx, cy):
            continue
        if first_free is None:
            first_free = (cx, cy)
        if not avoid_ore:
            return cx, cy
        if _rect_ore_tonnes(bm, density, cutoff, (cx, cy, width, length), terrain=t) < 20_000.0:
            return cx, cy
    if first_free is not None:
        return first_free
    return preferred_xy if preferred_xy is not None else (35.0, 35.0)


def _find_free_pond_rect(world, width: float = 55.0, length: float = 48.0) -> tuple[float, float]:
    """Find a clean non-overlapping coordinate for a suggested storm/evaporation pond."""
    return _find_free_rect(world, width, length)


def review_mine_blueprint(world) -> dict[str, Any]:
    """Run deterministic engineering rule checks on the current mine/blueprint and return friendly fixes."""
    with world.lock:
        sim = world.sim
        layout = world.layout
        bm = sim.block_model
        cfg = world.cfg
        cutoff = float(sim.cutoff_grade_gt)
        density = float(sim.density)
        findings: list[dict[str, Any]] = []
        reserved_rects: list[tuple[float, float, float, float]] = []

        # ── Rule 1: Non-pit facility sitting on top of economic orebody ──
        for did, d in sorted(layout.dumps.items()):
            if d.kind == "ore":
                continue
            sterilized_t = _rect_ore_tonnes(bm, density, cutoff, d.rect, terrain=sim.terrain)
            if sterilized_t >= 20_000.0:
                kind_lbl = "Topsoil Pile" if d.kind == "topsoil" else ("PAF Dump" if d.waste_class == "paf" else "Waste Dump")
                ref = f"dump:{did}"
                if sim.blueprint.has_unapproved_ref(ref):
                    fix_label = f"Remove Planned {kind_lbl} {did} from Blueprint"
                    fix_action = {"tool": "remove_blueprint_task", "args": {"facility_ref": ref}}
                else:
                    fix_label = "Show Optimal Pit Shell"
                    fix_action = {"tool": "optimize_pit_and_cutoff", "args": {"max_depth_m": 35.0, "apply_cutoff": False}}
                findings.append({
                    "id": f"dump_on_ore_{did}",
                    "severity": "warn",
                    "rule": "ore_sterilization",
                    "title": f"{kind_lbl} {did} sits over {sterilized_t/1e3:.0f} kt of payable ore",
                    "fact": f"Block model shows {sterilized_t:,.0f} t >= {cutoff:.2f} {bm.unit} in the top 30 m beneath {kind_lbl} {did}.",
                    "why": (
                        f"Dumping waste or topsoil on top of mineralized ground buries your future ore! "
                        f"In real mines, you would have to re-handle all that waste twice to mine underneath it."
                    ),
                    "fix_label": fix_label,
                    "fix_action": fix_action,
                })

        # ── Rule 2: TSF capacity vs Year-3 cumulative tailings tonnage for slurry plants ──
        slurry_tpd = sum(
            pl.throughput_tpd for pl in layout.plants.values()
            if pl.route in ("cil", "flotation", "beneficiation")
        )
        if slurry_tpd > 0.0:
            annual_tailings_t = slurry_tpd * 365.0
            year3_tailings_t = annual_tailings_t * 3.0
            tsf_dry_dens = float(cfg.get("tailings", {}).get("dry_density_t_m3", 1.40))
            annual_need_m3 = annual_tailings_t / max(0.5, tsf_dry_dens)
            year3_need_m3 = year3_tailings_t / max(0.5, tsf_dry_dens)
            tot_tsf_m3 = sum(
                max(0.0, tsf.rect[2] * tsf.rect[3] * max(0.0, tsf.dam_height_m - tsf.min_freeboard_m))
                for tsf in layout.tsfs.values()
            )
            tot_tsf_cap_t = tot_tsf_m3 * tsf_dry_dens
            if not layout.tsfs:
                tx, ty = _find_free_rect(
                    world, 115.0, 95.0, preferred_xy=(45.0, 265.0), avoid_ore=True, extra_occupied=reserved_rects,
                )
                reserved_rects.append((tx, ty, 115.0, 95.0))
                findings.append({
                    "id": "tsf_missing",
                    "severity": "crit",
                    "rule": "tsf_sizing",
                    "title": "Slurry plant has no Tailings Storage Facility (TSF)",
                    "fact": (
                        f"Your plant generates {slurry_tpd:,.0f} t/d ({year3_tailings_t/1e3:,.0f} kt over 3 years) "
                        f"of wet tailings slurry with 0 m³ of TSF storage."
                    ),
                    "why": "Without a lined TSF dam and slurry pipeline, wet mill tailings cannot be safely stored and the plant will halt.",
                    "fix_label": "Draft Starter TSF",
                    "fix_action": {"tool": "propose_tsf", "args": {"x": tx, "y": ty, "width": 115.0, "length": 95.0, "dam_height_m": 15.0}},
                })
            elif tot_tsf_m3 < year3_need_m3:
                first_tid = min(layout.tsfs)
                days_cap = (tot_tsf_m3 / max(1.0, annual_need_m3)) * 365.0
                horizon_lbl = f"~{days_cap / 365.0:.1f} yr" if days_cap >= 365.0 else f"~{days_cap:.0f} d"
                findings.append({
                    "id": f"tsf_undersized_{first_tid}",
                    "severity": "warn",
                    "rule": "tsf_sizing",
                    "title": (
                        f"TSF {first_tid} is too small for Year-3 tonnage "
                        f"({tot_tsf_cap_t/1e3:,.0f} kt / {horizon_lbl} vs {year3_tailings_t/1e3:,.0f} kt Year-3)"
                    ),
                    "fact": (
                        f"Active TSF capacity is {tot_tsf_m3:,.0f} m³ ({tot_tsf_cap_t/1e3:,.0f} kt dry tailings) "
                        f"vs {year3_need_m3:,.0f} m³ ({year3_tailings_t/1e3:,.0f} kt) needed for 3 years at {slurry_tpd:,.0f} t/d."
                    ),
                    "why": (
                        "When tailings fill up to the 2.0 m safety freeboard, PitCraft automatically throttles and halts your mill "
                        "to prevent dam overtopping! Plan a larger TSF footprint or staged embankment raises for Year-3 tonnage."
                    ),
                    "fix_label": f"Draft +3 m Raise on TSF {first_tid}",
                    "fix_action": {
                        "tool": "draft_blueprint_expansion",
                        "args": {
                            "kind": "tsf_raise",
                            "target_id": first_tid,
                            "raise_m": 3.0,
                            "approve_now": not bool(sim.blueprint.mode),
                        },
                    },
                })

        # ── Rule 3: Steep haul road grade > 10% ──
        gm = sim.route_grade_metrics()
        max_g = float(gm.get("max_route_grade_pct", 0.0))
        if max_g > sim.max_recommended_grade_pct + 0.2:
            findings.append({
                "id": "steep_haul_road",
                "severity": "warn",
                "rule": "haul_road_grade",
                "title": f"Haul road grade reaches {max_g:.1f}% (above 10% limit)",
                "fact": f"Max surface haul grade is {max_g:.1f}%, adding +{gm.get('haul_grade_penalty_pct', 0.0):.0f}% rimpull travel time penalty.",
                "why": "Real 90-tonne haul trucks slow to half speed climbing grades steeper than 10% and burn much more diesel + CO₂e!",
                "fix_label": "Auto-Route Smoother Roads",
                "fix_action": {"tool": "propose_auto_roads", "args": {}},
            })

        # ── Rule 4: 1-in-100-yr Storm Pond Storage Check (120 mm / 24 h) ──
        disturbed_m2 = sum(p.rect[2] * p.rect[3] for p in layout.pits.values()) + sum(
            d.rect[2] * d.rect[3] for d in layout.dumps.values()
        )
        if disturbed_m2 > 0.0:
            storm_runoff_m3 = disturbed_m2 * 0.120 * 0.45  # 120 mm storm * 0.45 runoff coeff
            pond_cap_m3 = sum(
                max(0.0, wp.usable_capacity_m3 - wp.volume_m3) for wp in layout.water_ponds.values()
            )
            if pond_cap_m3 < storm_runoff_m3 * 0.80:
                px, py = _find_free_rect(world, 55.0, 48.0, extra_occupied=reserved_rects)
                reserved_rects.append((px, py, 55.0, 48.0))
                findings.append({
                    "id": "storm_pond_undersized",
                    "severity": "warn",
                    "rule": "storm_hydrology",
                    "title": f"Ponds hold {pond_cap_m3:,.0f} m³ vs {storm_runoff_m3:,.0f} m³ 100-yr storm runoff",
                    "fact": f"A 1-in-100-yr storm (120 mm / 24 h) over {disturbed_m2:,.0f} m² generates ~{storm_runoff_m3:,.0f} m³ of runoff.",
                    "why": "Without enough lined Contact/Evap Pond storage, storm runoff backs up into your open pit sump and halts excavators!",
                    "fix_label": "Propose Contact Storm Pond",
                    "fix_action": {
                        "tool": "propose_water_pond",
                        "args": {"x": px, "y": py, "width": 55.0, "length": 48.0, "kind": "contact_pond", "depth_m": 4.5},
                    },
                })

        # ── Rule 5: Pit Wall Stability & Topsoil Salvage Check ──
        for pid, pit in sorted(layout.pits.items()):
            pd_cfg = cfg.get("pit_design", {})
            gt = evaluate_pit_stability(
                depth_m=pit.depth, bench_height_m=pit.bench_height,
                batter_angle_deg=pit.batter_angle_deg, berm_width_m=pit.berm_width_m,
                density_t_m3=density,
                overburden_depth_m=bm.overburden_depth_m,
                oxide_depth_m=bm.oxide_depth_m,
                transition_depth_m=bm.transition_depth_m,
                dewatering_on=sim.dewatering_on,
                pit_water_m3=sim._pit_water_share_m3(pit),
                pit_area_m2=float(pit.rect[2] * pit.rect[3]),
                min_safe_fos=float(pd_cfg.get("min_safe_fos", 1.30)),
                critical_fos=float(pd_cfg.get("critical_fos", 1.10)),
            )
            if float(gt["wall_fos"]) < 1.30:
                findings.append({
                    "id": f"pit_fos_low_{pid}",
                    "severity": "crit",
                    "rule": "geotech_fos",
                    "title": f"Pit {pid} wall Factor of Safety is {gt['wall_fos']:.2f} (< 1.30 safe limit)",
                    "fact": f"Current batter {pit.batter_angle_deg:.0f}° / berm {pit.berm_width_m:.1f} m yields FoS {gt['wall_fos']:.2f}.",
                    "why": "Steep pit walls can fail when groundwater builds up! Flattening the batter angle or widening catch berms keeps workers safe.",
                    "fix_label": f"Flatten Pit {pid} Wall (62° / 5 m berm)",
                    "fix_action": {
                        "tool": "draft_blueprint_expansion",
                        "args": {
                            "kind": "pit_redesign", "target_id": pid,
                            "depth_m": pit.depth, "batter_angle_deg": 62.0, "berm_width_m": 5.0,
                            "approve_now": not bool(sim.blueprint.mode),
                        },
                    },
                })

        if layout.pits and not any(d.kind == "topsoil" for d in layout.dumps.values()):
            tsx, tsy = _find_free_rect(
                world, 65.0, 55.0, preferred_xy=(50.0, 155.0), avoid_ore=True, extra_occupied=reserved_rects,
            )
            reserved_rects.append((tsx, tsy, 65.0, 55.0))
            findings.append({
                "id": "missing_topsoil_pile",
                "severity": "info",
                "rule": "closure_rehab",
                "title": "No Topsoil Stockpile planned for reclamation",
                "fact": "You have a pit footprint without a dedicated Topsoil Pile.",
                "why": "Saving organic topsoil before digging lets you revegetate waste dumps later and slash your environmental closure bond!",
                "fix_label": "Propose Topsoil Stockpile",
                "fix_action": {"tool": "propose_topsoil_stockpile", "args": {"x": tsx, "y": tsy, "width": 65.0, "length": 55.0, "lift_height": 5.0}},
            })

        # ── Rule 7: Material-Flow Connectivity (Haul Roads, Ore Conveyors, Slurry Pipelines) ──
        non_topsoil_dumps = [(did, d) for did, d in sorted(layout.dumps.items()) if d.kind != "topsoil"]
        if layout.pits and non_topsoil_dumps:
            missing_pairs: list[str] = []
            for pid in sorted(layout.pits):
                for did, d in non_topsoil_dumps:
                    if layout.route_between(pid, did) is None:
                        lbl = "Ore SP" if d.kind == "ore" else ("PAF Dump" if d.waste_class == "paf" else "Waste Dump")
                        missing_pairs.append(f"Pit {pid} -> {lbl} {did}")
            if missing_pairs:
                preview_pairs = ", ".join(missing_pairs[:3]) + ("..." if len(missing_pairs) > 3 else "")
                findings.append({
                    "id": "missing_haul_roads",
                    "severity": "warn",
                    "rule": "flow_connectivity",
                    "title": f"Missing Haul Road connection ({len(missing_pairs)} pair(s) unconnected)",
                    "fact": f"No haul road connects {preview_pairs}.",
                    "why": "Haul trucks can only transport rock along connected haul roads — without roads linking your pit to dumps and stockpiles, excavators sit idle after construction!",
                    "fix_label": "Auto-Route Haul Roads",
                    "fix_action": {"tool": "propose_auto_roads", "args": {}},
                })

        ore_stockpiles = [(did, d) for did, d in sorted(layout.dumps.items()) if d.kind == "ore"]
        if layout.plants and ore_stockpiles:
            linked_plants = {int(cv.get("plant_id", -1)) for cv in layout.conveyors.values()}
            for pl_id, pl in sorted(layout.plants.items()):
                if pl_id not in linked_plants:
                    # Pick closest ore stockpile for clean one-tap conveyor proposal
                    pl_cx, pl_cy = pl.rect[0] + pl.rect[2] * 0.5, pl.rect[1] + pl.rect[3] * 0.5
                    best_sid, best_sp = min(
                        ore_stockpiles,
                        key=lambda item: math.hypot(
                            (item[1].rect[0] + item[1].rect[2] * 0.5) - pl_cx,
                            (item[1].rect[1] + item[1].rect[3] * 0.5) - pl_cy,
                        ),
                    )
                    pts = _edge_link_points(best_sp.rect, pl.rect)
                    findings.append({
                        "id": f"missing_conveyor_{pl_id}",
                        "severity": "warn",
                        "rule": "flow_connectivity",
                        "title": f"Plant {pl_id} has no Ore Conveyor from Ore Stockpile {best_sid}",
                        "fact": f"Processing Plant {pl_id} ({pl.route.upper()}) has no incoming ore conveyor.",
                        "why": "PitCraft physically gates every processing plant on an Ore Conveyor from an Ore Stockpile — without one, the plant stays halted at 0 t/d after construction!",
                        "fix_label": f"Draft Ore Conveyor (SP {best_sid} -> Plant {pl_id})",
                        "fix_action": {
                            "tool": "propose_conveyor",
                            "args": {"stockpile_id": best_sid, "plant_id": pl_id, "points": pts},
                        },
                    })

        if layout.tsfs:
            linked_slurry_plants = {int(pp.get("plant_id", -1)) for pp in layout.pipelines.values()}
            for pl_id, pl in sorted(layout.plants.items()):
                if pl.route not in ("cil", "flotation", "beneficiation"):
                    continue
                if pl_id not in linked_slurry_plants:
                    pl_cx, pl_cy = pl.rect[0] + pl.rect[2] * 0.5, pl.rect[1] + pl.rect[3] * 0.5
                    best_tid, best_tsf = min(
                        sorted(layout.tsfs.items()),
                        key=lambda item: math.hypot(
                            (item[1].rect[0] + item[1].rect[2] * 0.5) - pl_cx,
                            (item[1].rect[1] + item[1].rect[3] * 0.5) - pl_cy,
                        ),
                    )
                    pts = _edge_link_points(pl.rect, best_tsf.rect)
                    findings.append({
                        "id": f"missing_pipeline_{pl_id}",
                        "severity": "warn",
                        "rule": "flow_connectivity",
                        "title": f"Plant {pl_id} has no Slurry/Reclaim Pipeline to TSF {best_tid}",
                        "fact": f"Wet slurry Plant {pl_id} ({pl.route.upper()}) is not connected to TSF {best_tid} by a pipeline.",
                        "why": "Wet mill tailings must be pumped via a twin slurry/reclaim pipeline to the TSF — without it, the mill stays halted and cannot reclaim decant water!",
                        "fix_label": f"Draft Slurry Pipeline (Plant {pl_id} -> TSF {best_tid})",
                        "fix_action": {
                            "tool": "propose_pipeline",
                            "args": {"plant_id": pl_id, "tsf_id": best_tid, "points": pts},
                        },
                    })

        # ── Rule 8: Processing Plant Route vs Deposit Commodity Compatibility ──
        compatible_routes = {
            "gold": ({"cil", "heap_leach"}, "cil"),
            "gold_copper": ({"flotation", "cil", "heap_leach"}, "flotation"),
            "copper": ({"flotation", "heap_leach"}, "flotation"),
            "iron": ({"beneficiation"}, "beneficiation"),
        }
        dep = str(bm.deposit or "gold").lower()
        ok_routes, rec_route = compatible_routes.get(dep, ({"cil", "heap_leach"}, "cil"))
        dep_lbl = str(bm.preset.get("label", dep.title()))
        for pl_id, pl in sorted(layout.plants.items()):
            if pl.route not in ok_routes:
                ref = f"plant:{pl_id}"
                if sim.blueprint.has_unapproved_ref(ref):
                    fix_lbl = f"Remove Mismatched Plant {pl_id} from Blueprint"
                    fix_act = {"tool": "remove_blueprint_task", "args": {"facility_ref": ref}}
                else:
                    px, py = _find_free_rect(
                        world, 65.0, 45.0, preferred_xy=(210.0, 290.0), avoid_ore=True, extra_occupied=reserved_rects,
                    )
                    reserved_rects.append((px, py, 65.0, 45.0))
                    fix_lbl = f"Draft Compatible {rec_route.upper()} Plant"
                    fix_act = {
                        "tool": "propose_plant",
                        "args": {"x": px, "y": py, "width": 65.0, "length": 45.0, "route": rec_route, "throughput_tpd": pl.throughput_tpd},
                    }
                findings.append({
                    "id": f"plant_route_mismatch_{pl_id}",
                    "severity": "crit",
                    "rule": "plant_route_match",
                    "title": f"Plant {pl_id} ({pl.route_spec['label']}) is incompatible with {dep_lbl}",
                    "fact": f"Plant {pl_id} uses route '{pl.route}', whereas {dep_lbl} requires {', '.join(sorted(ok_routes))}.",
                    "why": (
                        f"Each ore deposit needs the right metallurgical flowsheet — running {dep_lbl} through "
                        f"{pl.route_spec['label']} wastes plant CAPEX and fails to recover payable metal!"
                    ),
                    "fix_label": fix_lbl,
                    "fix_action": fix_act,
                })

        # Score & friendly mentor summary
        deductions = sum(25 if f["severity"] == "crit" else (12 if f["severity"] == "warn" else 5) for f in findings)
        score = max(10, 100 - deductions)
        grade = "A+" if score == 100 else ("A" if score >= 88 else ("B" if score >= 74 else "C"))
        if not findings:
            summary = "Blueprint Mentor Review: Grade A+ (100/100) — All deterministic checks passed (orebody clear, TSF & storm ponds sized, road grades <= 10%, walls safe)!"
        else:
            summary = f"Blueprint Mentor Review: Grade {grade} ({score}/100) — {len(findings)} engineering tip(s) found with one-tap fixes."

    return {
        "ok": True,
        "score": score,
        "grade": grade,
        "findings": findings,
        "summary": summary,
        "message": summary,
    }
