"""Stage V93: Blueprint Mode, Stage 5 expansions, rerouting, Plan Compare, Campaign Missions & Mentor tools.

Extracted from ``mine/tools.py`` and re-exported there to keep ``mine/tools.py`` maintainable.
"""
from __future__ import annotations

import math

from .construction import STAGE_EXPANSION
from .plant import estimate_road_capex_usd, estimate_water_pipe_capex_usd
from .terrain import Pit
from .world import World


def set_blueprint_mode(world: World, enabled: bool = True) -> dict:
    """Phase 14: Toggle 2D Blueprint Planning Mode (facilities placed as planned until approved)."""
    with world.lock:
        world.sim.blueprint.mode = bool(enabled)
        snap = world.sim.blueprint.snapshot()
    state_lbl = "ON (2D Blueprint Planning — builds stage as planned footprints)" if snap["mode"] else "OFF (3D Operations View)"
    return {
        "ok": True,
        "mode": snap["mode"],
        "blueprint": snap,
        "message": f"Blueprint Mode {state_lbl}. {snap['unapproved_tasks']} planned item(s) awaiting approval.",
    }


def blueprint_summary(world: World) -> dict:
    """Phase 14: Return current 2D Blueprint & Staged Construction schedule, progress, and CAPEX."""
    with world.lock:
        snap = world.sim.blueprint.snapshot()
    return {
        "ok": True,
        "blueprint": snap,
        "message": (
            f"Blueprint ({'2D ON' if snap['mode'] else '3D'}): {snap['built_tasks']}/{snap['total_tasks']} built, "
            f"{snap['unapproved_tasks']} awaiting approval, est. CAPEX ${snap['total_capex_usd']:,.0f}, "
            f"{snap['remaining_hours']:.1f} h remaining."
        ),
    }


def approve_blueprint(world: World, start_sim: bool = True) -> dict:
    """Phase 14: Lock planned blueprint, auto-insert Stage 1 Early Works, and launch staged construction."""
    with world.lock:
        bp = world.sim.blueprint
        t = world.sim.terrain
        pit_rect = next(iter(world.layout.pits.values())).rect if world.layout.pits else None
        approved_n = bp.approve_all(t.nx, t.ny, t.cell, pit_rect=pit_rect)
        bp.mode = False
        if bp.has_pending_approved():
            world.sim.ensure_construction_process()
            if start_sim:
                world.running = True
        snap = bp.snapshot()
    return {
        "ok": True,
        "approved_count": approved_n,
        "blueprint": snap,
        "message": (
            f"Blueprint approved ({approved_n} task(s) scheduled, {snap['total_tasks']} total, "
            f"est. {snap['remaining_hours']:.1f} h / ${snap['total_capex_usd']:,.0f} CAPEX). "
            "Staged construction launched in dependency order (Early Works -> Roads/Pipes -> Pads -> Facilities)."
        ),
    }


def remove_blueprint_task(
    world: World,
    task_id: int | None = None,
    facility_ref: str | None = None,
) -> dict:
    """Undo/remove an unapproved 'planned' Blueprint item or expansion draft (never deletes built works)."""
    from . import tools as _tools

    with world.lock:
        bp = world.sim.blueprint
        removed = bp.remove_unapproved_task(task_id=task_id, facility_ref=facility_ref)
        if removed is None:
            return {
                "ok": False,
                "message": "No matching unapproved planned Blueprint task to remove (built or approved works cannot be undone).",
            }

        layout = world.layout
        sim = world.sim
        tid = removed.target_id
        if removed.stage != STAGE_EXPANSION and tid is not None:
            k = str(removed.kind).lower()
            if k == "pit":
                layout.pits.pop(tid, None)
                layout.loading_points.pop(tid, None)
                if sim.active_pit_id == tid:
                    sim.active_pit_id = None
                    sim.pit = None
                    sim.route = None
                    sim.route_ore = None
                    sim.route_paf = None
            elif k in ("dump", "stockpile", "paf_dump", "topsoil", "waste", "ore"):
                layout.dumps.pop(tid, None)
                layout.tip_points.pop(tid, None)
                if sim.active_dump_id == tid:
                    sim.active_dump_id = None
                    sim.dump = None
                    sim.route = None
                if sim.active_stockpile_id == tid:
                    sim.active_stockpile_id = None
                    sim.stockpile = None
                    sim.route_ore = None
                if sim.active_paf_dump_id == tid:
                    sim.active_paf_dump_id = None
                    sim.paf_dump = None
                    sim.route_paf = None
            elif k == "plant":
                layout.plants.pop(tid, None)
            elif k == "tsf":
                layout.tsfs.pop(tid, None)
            elif k == "road":
                layout.roads.remove_road(tid)
                bounds = _tools._map_bounds(world)
                max_dist = _tools._access_m(world)
                offset = _tools._loading_offset_m(world)
                for pid, pit in layout.pits.items():
                    lp = _tools._access_point_for_rect(layout.roads, pit.rect, max_dist, offset, bounds)
                    if lp is None:
                        layout.loading_points.pop(pid, None)
                    else:
                        layout.loading_points[pid] = lp
                for did, dmp in layout.dumps.items():
                    tp = _tools._access_point_for_rect(layout.roads, dmp.rect, max_dist, offset, bounds)
                    if tp is None:
                        layout.tip_points.pop(did, None)
                    else:
                        layout.tip_points[did] = tp
            elif k == "conveyor":
                layout.conveyors.pop(tid, None)
            elif k == "pipeline":
                layout.pipelines.pop(tid, None)
            elif k in ("water_pond", "contact_pond", "sediment_pond", "evap_pond"):
                layout.water_ponds.pop(tid, None)
            elif k == "channel":
                layout.channels.pop(tid, None)
            elif k == "water_pipe":
                layout.water_pipes.pop(tid, None)
            elif k == "pump":
                layout.pumps.pop(tid, None)

            exp_kinds_by_parent = {
                "pit": {"pit_pushback", "pit_redesign"},
                "dump": {"dump_extension", "dump_lift"},
                "stockpile": {"dump_extension", "dump_lift"},
                "paf_dump": {"dump_extension", "dump_lift"},
                "topsoil": {"dump_extension", "dump_lift"},
                "waste": {"dump_extension", "dump_lift"},
                "ore": {"dump_extension", "dump_lift"},
                "tsf": {"tsf_raise"},
                "plant": {"plant_expansion"},
                "road": {"road_reroute"},
                "water_pipe": {"pipe_reroute"},
            }.get(k, set())
            if exp_kinds_by_parent:
                orphan_ids = [
                    t.id for t in bp.tasks
                    if t.stage == STAGE_EXPANSION and not t.approved and t.status == "planned"
                    and t.target_id == tid and str(t.kind).lower() in exp_kinds_by_parent
                ]
                for oid in orphan_ids:
                    bp.remove_unapproved_task(task_id=oid)

        sim.record_cashflow_point(force=True)
        snap = bp.snapshot()

    return {
        "ok": True,
        "removed_task": removed.to_dict(),
        "blueprint": snap,
        "message": f"Removed planned Blueprint item: {removed.label}. {snap['unapproved_tasks']} planned item(s) remaining.",
    }


def draft_blueprint_expansion(
    world: World,
    kind: str,
    target_id: int = 1,
    depth_m: float | None = None,
    batter_angle_deg: float | None = None,
    berm_width_m: float | None = None,
    direction: str = "north",
    expand_m: float = 20.0,
    extra_lifts: int = 1,
    raise_m: float = 3.0,
    add_tpd: float = 2000.0,
    approve_now: bool = False,
) -> dict:
    """Phase 14: Draft a mid-run mine expansion into the Blueprint queue (with cost/schedule preview)."""
    from . import tools as _tools

    k_in = str(kind or "").strip().lower()
    prev_kind = (
        "dump_footprint" if k_in == "dump_extension"
        else ("dump_capacity" if k_in == "dump_lift" else ("plant_expansion" if k_in == "plant_expand" else k_in))
    )
    prev = _tools.preview_modification(
        world,
        kind=prev_kind,
        target_id=target_id,
        depth_m=depth_m,
        batter_angle_deg=batter_angle_deg,
        berm_width_m=berm_width_m,
        direction=direction,
        expand_m=expand_m,
        extra_lifts=extra_lifts,
        raise_m=raise_m,
        add_tpd=add_tpd,
    )
    if not prev.get("ok"):
        return prev

    task_kind = (
        "dump_extension" if prev_kind == "dump_footprint"
        else ("dump_lift" if prev_kind == "dump_capacity" else prev_kind)
    )
    capex = float(prev.get("capex_usd", 0.0) or 0.0)
    payload: dict = {}
    geom: dict = {}
    with world.lock:
        if task_kind == "pit_pushback":
            payload = {"direction": str(direction).lower(), "expand_m": float(expand_m)}
            pit = world.layout.pits.get(int(target_id))
            if pit is not None:
                _, strip = Pit.compute_lateral_rect(pit.rect, direction, expand_m)
                geom["rect"] = [round(v, 2) for v in strip]
            label = f"Pit {target_id} Phase 2 Pushback ({direction} +{expand_m:g} m)"
        elif task_kind == "pit_redesign":
            payload = {
                "depth_m": depth_m,
                "batter_angle_deg": batter_angle_deg,
                "berm_width_m": berm_width_m,
            }
            pit = world.layout.pits.get(int(target_id))
            if pit is not None:
                geom["rect"] = list(pit.rect)
            label = f"Pit {target_id} Slope/Depth Redesign"
        elif task_kind == "dump_extension":
            d = world.layout.dumps.get(int(target_id))
            payload = {
                "direction": str(direction).lower(),
                "expand_m": float(expand_m),
                "repriced_in_layout": bool(d is not None and d.waste_class == "paf"),
            }
            if d is not None:
                _, strip = Pit.compute_lateral_rect(d.rect, direction, expand_m)
                geom["rect"] = [round(v, 2) for v in strip]
            label = f"Pad {target_id} Footprint Extension ({direction} +{expand_m:g} m)"
        elif task_kind == "dump_lift":
            payload = {"extra_lifts": int(extra_lifts)}
            d = world.layout.dumps.get(int(target_id))
            if d is not None:
                geom["rect"] = list(d.rect)
            label = f"Pad {target_id} +{int(extra_lifts)} Lift Capacity"
        elif task_kind == "tsf_raise":
            payload = {"raise_m": float(raise_m)}
            tsf = world.layout.tsfs.get(int(target_id))
            if tsf is not None:
                geom["rect"] = list(tsf.rect)
            label = f"TSF {target_id} +{float(raise_m):g} m Embankment Raise"
        elif task_kind == "plant_expansion":
            delta = float(add_tpd)
            payload = {"add_tpd": delta, "repriced_in_layout": True}
            pl_obj = world.layout.plants.get(int(target_id))
            if pl_obj is not None:
                geom["rect"] = list(pl_obj.rect)
            label = f"Plant {target_id} Mill Expansion (+{delta:,.0f} t/d)"
        else:
            return {"ok": False, "message": f"Unsupported blueprint expansion kind: {kind!r}."}

        bp = world.sim.blueprint
        task = bp.add_task(
            task_kind,
            label,
            target_id=int(target_id),
            geometry=geom,
            capex_usd=capex,
            payload=payload,
            approved=bool(approve_now),
        )
        if approve_now:
            world.sim.ensure_construction_process()
        snap = bp.snapshot()

    status_txt = "approved & building progressively" if approve_now else "drafted in Blueprint (awaiting approval)"
    return {
        "ok": True,
        "task": task.to_dict(),
        "preview": prev,
        "blueprint": snap,
        "message": (
            f"Blueprint Expansion {status_txt}: {label} — {prev.get('summary', '')} "
            f"(build time {task.duration_s / 3600.0:.0f} h)."
        ),
    }


def reroute_haul_road(
    world: World,
    road_id: int,
    points: list[list[float]],
    staged_blueprint: bool = True,
) -> dict:
    """Phase 13D + Phase 14: Reroute an existing haul road (staged through Blueprint flow by default)."""
    from . import tools as _tools

    if not isinstance(points, list) or len(points) < 2:
        return {"ok": False, "message": "Provide at least 2 [x, y] waypoints."}
    pts: list[tuple[float, float]] = []
    for p in points:
        if not isinstance(p, (list, tuple)) or len(p) < 2:
            return {"ok": False, "message": "Each waypoint must be a [x, y] pair."}
        try:
            x, y = float(p[0]), float(p[1])
        except (TypeError, ValueError):
            return {"ok": False, "message": "Waypoints must be numeric [x, y] pairs."}
        if not (math.isfinite(x) and math.isfinite(y)):
            return {"ok": False, "message": "Waypoints must be finite numbers."}
        pts.append((x, y))
    with world.lock:
        layout = world.layout
        rn = layout.roads
        rid = int(road_id)
        if rid not in rn.roads:
            return {"ok": False, "message": f"Unknown haul road {rid}."}
        bounds = _tools._map_bounds(world)
        for x, y in pts:
            if not (0.0 <= x <= bounds[0] and 0.0 <= y <= bounds[1]):
                return {"ok": False, "message": f"Waypoint ({x:.1f}, {y:.1f}) is outside map bounds."}
        for pid, pit in layout.pits.items():
            for a, b in zip(pts, pts[1:]):
                if _tools._segment_crosses_rect(a, b, pit.rect):
                    return {"ok": False, "message": f"Rerouted haul road crosses pit {pid} footprint."}

        old_nids = rn.roads[rid]
        old_len = sum(
            math.hypot(rn.nodes[b][0] - rn.nodes[a][0], rn.nodes[b][1] - rn.nodes[a][1])
            for a, b in zip(old_nids, old_nids[1:])
            if a in rn.nodes and b in rn.nodes
        )
        new_len = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
        delta_len = max(0.0, new_len - old_len)
        capex_delta = estimate_road_capex_usd(world.cfg, delta_len)

        if staged_blueprint:
            task = world.sim.blueprint.add_task(
                "road_reroute",
                f"Reroute Haul Road {rid} ({new_len:.0f} m)",
                target_id=rid,
                geometry={"points": [[round(x, 2), round(y, 2)] for x, y in pts]},
                capex_usd=capex_delta,
                length_m=new_len,
                payload={"points": [[round(x, 2), round(y, 2)] for x, y in pts]},
                approved=False,
            )
            return {
                "ok": True,
                "staged": True,
                "road_id": rid,
                "length_m": round(new_len, 1),
                "capex_delta_usd": round(capex_delta, 2),
                "task": task.to_dict(),
                "blueprint": world.sim.blueprint.snapshot(),
                "message": (
                    f"Haul Road {rid} reroute drafted in Blueprint ({new_len:.0f} m, CAPEX delta ${capex_delta:,.0f}, "
                    f"build time {task.duration_s / 3600.0:.0f} h — approve to build)."
                ),
            }

        other_polylines = [
            (other_id, [rn.nodes[n] for n in nids if n in rn.nodes])
            for other_id, nids in sorted(rn.roads.items())
            if other_id != rid
        ]
        from .roads import RoadNetwork
        new_rn = RoadNetwork(snap_m=rn.snap_m)
        for _, poly in other_polylines:
            if len(poly) >= 2:
                new_rn.add_road(poly)
        new_rid = new_rn.add_road(pts)
        layout.roads = new_rn
        _tools._refresh_access_points(world)
        new_route = world.sim._resolve_route()
        if new_route is not None:
            world.sim.route = new_route
        world.sim.record_cashflow_point(force=True)
        gm = world.sim.route_grade_metrics()
    return {
        "ok": True,
        "staged": False,
        "road_id": new_rid,
        "length_m": round(new_len, 1),
        "capex_delta_usd": round(capex_delta, 2),
        **gm,
        "message": (
            f"Rerouted haul road {rid} -> {new_rid} ({new_len:.0f} m, max grade {gm['max_route_grade_pct']:.1f}%, "
            f"CAPEX delta ${capex_delta:,.0f})."
        ),
    }


def reroute_water_pipe(
    world: World,
    pipe_id: int,
    points: list[list[float]],
    staged_blueprint: bool = True,
) -> dict:
    """Phase 13D + Phase 14: Reroute an existing water transfer pipe (staged through Blueprint flow by default)."""
    from . import tools as _tools

    if not isinstance(points, list) or len(points) < 2:
        return {"ok": False, "message": "Provide at least 2 [x, y] waypoints."}
    pts: list[list[float]] = []
    for p in points:
        if not isinstance(p, (list, tuple)) or len(p) < 2:
            return {"ok": False, "message": "Each waypoint must be a [x, y] pair."}
        try:
            x, y = float(p[0]), float(p[1])
        except (TypeError, ValueError):
            return {"ok": False, "message": "Waypoints must be numeric [x, y] pairs."}
        if not (math.isfinite(x) and math.isfinite(y)):
            return {"ok": False, "message": "Waypoints must be finite numbers."}
        pts.append([round(x, 2), round(y, 2)])
    with world.lock:
        bounds = _tools._map_bounds(world)
        for x, y in pts:
            if not (0.0 <= x <= bounds[0] and 0.0 <= y <= bounds[1]):
                return {"ok": False, "message": f"Waypoint ({x:.1f}, {y:.1f}) is outside map bounds."}
        wp = world.layout.water_pipes.get(int(pipe_id))
        if wp is None:
            return {"ok": False, "message": f"Unknown water pipe {pipe_id}."}
        old_len = float(wp.get("length_m", 0.0))
        new_len = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
        delta_len = max(0.0, new_len - old_len)
        capex_delta = estimate_water_pipe_capex_usd(world.cfg, delta_len)

        if staged_blueprint:
            task = world.sim.blueprint.add_task(
                "pipe_reroute",
                f"Reroute Water Pipe {pipe_id} ({new_len:.0f} m)",
                target_id=int(pipe_id),
                geometry={"points": pts},
                capex_usd=capex_delta,
                length_m=new_len,
                payload={"points": pts},
                approved=False,
            )
            return {
                "ok": True,
                "staged": True,
                "pipe_id": int(pipe_id),
                "length_m": round(new_len, 1),
                "capex_delta_usd": round(capex_delta, 2),
                "task": task.to_dict(),
                "blueprint": world.sim.blueprint.snapshot(),
                "message": (
                    f"Water Pipe {pipe_id} reroute drafted in Blueprint ({new_len:.0f} m, CAPEX delta ${capex_delta:,.0f}, "
                    f"build time {task.duration_s / 3600.0:.0f} h — approve to build)."
                ),
            }

        wp["points"] = pts
        wp["length_m"] = round(new_len, 1)
        world.sim.record_cashflow_point(force=True)
    return {
        "ok": True,
        "staged": False,
        "pipe_id": int(pipe_id),
        "length_m": round(new_len, 1),
        "capex_delta_usd": round(capex_delta, 2),
        "message": f"Rerouted water pipe {pipe_id} ({new_len:.0f} m, CAPEX delta ${capex_delta:,.0f}).",
    }


def list_campaign_missions(world: World) -> dict:
    """Phase 15: List all 4 student campaign missions with unlock status, goals, and best star scores."""
    from .missions import list_missions_status
    with world.lock:
        active_id = getattr(world.sim, "active_mission_id", None)
    missions = list_missions_status(active_mission_id=active_id)
    summary = "; ".join(
        f"M{m['number']} {m['title']} ({'ACTIVE' if m['active'] else ('UNLOCKED' if m['unlocked'] else 'LOCKED')}, {m['best_stars']}/3*)"
        for m in missions
    )
    return {"ok": True, "missions": missions, "active_mission_id": active_id, "message": f"Campaign Missions: {summary}"}


def start_campaign_mission(world: World, mission_id: str, force_unlock: bool = False) -> dict:
    """Phase 15: Launch a student campaign mission with its seeded geology, climate, budget, and Blueprint Mode."""
    from .geology import DEPOSIT_PRESETS, decode_seed_code
    from .missions import MISSIONS_BY_ID, load_campaign_progress

    mid = str(mission_id or "").strip().lower()
    m = MISSIONS_BY_ID.get(mid)
    if m is None:
        return {"ok": False, "message": f"Unknown mission {mission_id!r}. Choose from: {', '.join(MISSIONS_BY_ID)}"}
    prog = load_campaign_progress()
    if not force_unlock and mid not in set(prog.get("unlocked") or []):
        return {"ok": False, "message": f"Mission {m.number} ({m.title}) is locked. Complete the previous mission first!"}

    parsed = decode_seed_code(m.seed_code)
    preset = DEPOSIT_PRESETS[parsed["deposit"]]
    world.reset({
        "scenario": {"start": "bare"},
        "geology": {
            "deposit": parsed["deposit"],
            "difficulty": parsed["difficulty"],
            "seed": parsed["seed"],
            "cutoff_grade_gt": float(preset["default_cutoff"]),
        },
        "plant": {"route": str(preset["default_route"])},
        "economics": {"investor_budget_usd": float(m.budget_usd)},
    })
    with world.lock:
        world.sim.set_climate_profile(m.climate_profile)
        world.sim.zero_discharge = True
        world.sim.blueprint.mode = bool(m.blueprint_start)
        world.sim.active_mission_id = m.id
        world.sim.active_scenario = f"mission:{m.id}"
        world.sim.record_cashflow_point(force=True)
    return {
        "ok": True,
        "reset": True,
        "mission_id": m.id,
        "number": m.number,
        "title": m.title,
        "seed_code": m.seed_code,
        "primary_goal": m.primary_goal_text,
        "student_tip": m.student_tip,
        "message": (
            f"Started Mission {m.number}: {m.title} ({m.seed_code}, {m.climate_profile}, "
            f"Budget ${m.budget_usd / 1e6:.0f}M, 2D Blueprint Mode ON). Goal: {m.primary_goal_text}"
        ),
    }


def evaluate_campaign_mission(world: World) -> dict:
    """Phase 15: Score the active campaign mission (3-star Cost/Time/Safety rubric) and unlock next mission on completion."""
    from .missions import evaluate_mission
    with world.lock:
        mid = getattr(world.sim, "active_mission_id", None)
        if not mid:
            return {"ok": False, "message": "No active campaign mission. Start one with start_campaign_mission."}
        st = world.sim.stats()
    return evaluate_mission(mid, st, persist=True)


def set_geology_seed(
    world: World,
    seed: int | None = None,
    difficulty: str | None = None,
    deposit: str | None = None,
    seed_code: str | None = None,
) -> dict:
    """Phase 15a: Reset the 3D orebody using a reproducible seed, difficulty ('easy'|'standard'|'hard'), or shareable seed_code."""
    from .geology import DEPOSIT_PRESETS, decode_seed_code, encode_seed_code

    cur_geo = world.cfg.get("geology", {})
    dep = str(deposit or cur_geo.get("deposit", "gold")).strip().lower()
    diff = str(difficulty or cur_geo.get("difficulty", "standard")).strip().lower()
    sd = int(cur_geo.get("seed", 42)) if seed is None else int(seed)

    if seed_code:
        try:
            parsed = decode_seed_code(seed_code)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
        dep = parsed["deposit"]
        diff = parsed["difficulty"]
        sd = parsed["seed"]

    try:
        code = encode_seed_code(dep, diff, sd)
    except ValueError as e:
        return {"ok": False, "message": str(e)}

    preset = DEPOSIT_PRESETS[dep]
    world.reset({
        "geology": {
            "deposit": dep,
            "difficulty": diff,
            "seed": sd,
            "cutoff_grade_gt": float(preset["default_cutoff"]),
        },
        "plant": {"route": str(preset["default_route"])},
    })
    bm = world.sim.block_model
    return {
        "ok": True,
        "reset": True,
        "seed": bm.seed,
        "difficulty": bm.difficulty,
        "deposit": bm.deposit,
        "seed_code": bm.seed_code,
        "zones": len(bm.zones),
        "message": (
            f"Generated {bm.preset['label']} orebody ({bm.difficulty} difficulty, seed code {code}, "
            f"{len(bm.zones)} mineralized zone(s)). Drill exploration holes to discover it!"
        ),
    }


def review_blueprint(world: World) -> dict:
    """Phase 17: Friendly AI Blueprint Mentor deterministic engineering review with student WHY & one-tap fixes."""
    from .mentor import review_mine_blueprint
    return review_mine_blueprint(world)


def _compute_blueprint_plan_metrics(world: World, label: str = "Current Plan") -> dict:
    """Compute side-by-side Blueprint Plan KPIs (CAPEX, build hours, strip ratio, Mentor grade/score)."""
    from .mentor import review_mine_blueprint
    mentor = review_mine_blueprint(world)
    with world.lock:
        sim = world.sim
        bp = sim.blueprint.snapshot()
        layout = world.layout
        bm = sim.block_model
        cutoff = float(sim.cutoff_grade_gt)
        ore_cells = 0
        waste_cells = 0
        for pit in layout.pits.values():
            px, py, pw, pl = pit.rect
            step = max(5.0, min(pw, pl) / 8.0)
            z_top = float(sim.terrain.height_at(px + pw * 0.5, py + pl * 0.5))
            n_z = max(1, int(round(pit.depth / 5.0)))
            x = px + step * 0.5
            while x < px + pw:
                y = py + step * 0.5
                while y < py + pl:
                    for kz in range(n_z):
                        z = z_top - (kz + 0.5) * 5.0
                        g_map = bm.element_grades_at(x, y, z)
                        g = g_map["Cu"] if bm.deposit == "copper" else (g_map["Fe"] if bm.deposit == "iron" else g_map["Au"])
                        if g >= cutoff:
                            ore_cells += 1
                        else:
                            waste_cells += 1
                    y += step
                x += step
        strip_ratio = round(waste_cells / max(1, ore_cells), 2) if (ore_cells + waste_cells) > 0 else None
        return {
            "name": str(label),
            "total_tasks": int(bp["total_tasks"]),
            "unapproved_tasks": int(bp["unapproved_tasks"]),
            "total_capex_usd": round(float(bp["total_capex_usd"]), 2),
            "remaining_hours": round(float(bp["remaining_hours"]), 1),
            "est_strip_ratio": strip_ratio,
            "mentor_grade": str(mentor.get("grade", "A")),
            "mentor_score": int(mentor.get("score", 100)),
            "findings_count": len(mentor.get("findings", [])),
            "facilities": {
                "pits": len(layout.pits),
                "dumps": len(layout.dumps),
                "plants": len(layout.plants),
                "tsfs": len(layout.tsfs),
                "ponds": len(layout.water_ponds),
                "roads": len(layout.roads.roads),
            },
        }


def compare_scenarios(world: World, sim_hours: float = 24.0) -> dict:
    """V77: Benchmark all 3 starter commodity scenarios identically for `sim_hours`."""
    from .scenarios import compare_starter_scenarios
    return compare_starter_scenarios(world.cfg, sim_hours=float(sim_hours))


def snapshot_blueprint_plan(world: World, name: str = "Plan A") -> dict:
    """V61: Snapshot the current Blueprint draft as Plan A for side-by-side comparison."""
    snap = _compute_blueprint_plan_metrics(world, label=str(name or "Plan A").strip()[:40] or "Plan A")
    with world.lock:
        world.sim.blueprint.saved_plan_a = snap
    return {
        "ok": True,
        "plan_a": snap,
        "message": (
            f"Saved {snap['name']}: Est. CAPEX ${snap['total_capex_usd']:,.0f}, "
            f"{snap['remaining_hours']:.1f} h build, Mentor {snap['mentor_grade']} ({snap['mentor_score']}/100)."
        ),
    }


def compare_blueprint_plans(world: World) -> dict:
    """V61: Compare saved Plan A against the current Blueprint draft (Plan B)."""
    plan_b = _compute_blueprint_plan_metrics(world, label="Plan B (Current)")
    with world.lock:
        plan_a = dict(world.sim.blueprint.saved_plan_a) if world.sim.blueprint.saved_plan_a else None
    if plan_a is None:
        return {
            "ok": True,
            "has_plan_a": False,
            "plan_a": None,
            "plan_b": plan_b,
            "deltas": None,
            "recommendation": "Click 'Save as Plan A' to snapshot your current Blueprint draft, then adjust your layout to compare Plan B side by side.",
            "message": "No Plan A saved yet — snapshot your current Blueprint draft first.",
        }
    capex_delta = round(float(plan_b["total_capex_usd"]) - float(plan_a["total_capex_usd"]), 2)
    hours_delta = round(float(plan_b["remaining_hours"]) - float(plan_a["remaining_hours"]), 1)
    score_delta = int(plan_b["mentor_score"]) - int(plan_a["mentor_score"])
    sr_a, sr_b = plan_a.get("est_strip_ratio"), plan_b.get("est_strip_ratio")
    sr_delta = round(float(sr_b) - float(sr_a), 2) if (sr_a is not None and sr_b is not None) else None

    if score_delta >= 5 and capex_delta <= 500_000:
        rec = f"Plan B improves Mentor score (+{score_delta} pts) with manageable CAPEX change (${capex_delta:+,.0f})."
    elif capex_delta < -100_000 and score_delta >= 0:
        rec = f"Plan B saves ${abs(capex_delta):,.0f} CAPEX while maintaining or improving Mentor score ({score_delta:+d} pts)."
    elif score_delta < -5:
        rec = f"Plan A scores higher with AI Mentor ({plan_a['mentor_score']} vs {plan_b['mentor_score']}); review findings before switching."
    elif capex_delta > 250_000 and score_delta <= 0:
        rec = f"Plan A is cheaper by ${capex_delta:,.0f} with equal or better Mentor grade ({plan_a['mentor_grade']})."
    else:
        rec = "Plan A and Plan B are closely matched — compare strip ratio, build hours, and haul distances."
    return {
        "ok": True,
        "has_plan_a": True,
        "plan_a": plan_a,
        "plan_b": plan_b,
        "deltas": {
            "capex_delta_usd": capex_delta,
            "hours_delta": hours_delta,
            "score_delta": score_delta,
            "strip_ratio_delta": sr_delta,
            "tasks_delta": int(plan_b["total_tasks"]) - int(plan_a["total_tasks"]),
        },
        "recommendation": rec,
        "message": f"Plan A vs Plan B: CAPEX {capex_delta:+,.0f}, Build {hours_delta:+.1f} h, Mentor {score_delta:+d} pts. {rec}",
    }
