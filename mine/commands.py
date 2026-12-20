"""Typed commands for Phase 1.

Each command maps to a small "tool" function that acts on the World. Phase 2
will expose the same functions to the Anthropic agent as tool calls, so the
text parser here is only a thin front end.
"""
from __future__ import annotations

import shlex

from .world import World

HELP = """Commands:
  start | pause                 run or pause the simulation
  speed N                       simulated seconds per real second (e.g. speed 20)
  advance | skip N [s|min|h|d|w]  leap forward N units of sim time (default minutes)
  trucks N                      set the fleet size
  add truck [N] | remove truck [N]
  pit here W L [D]              propose a pit centred on the last clicked point
  dump here W L [LIFT]          propose a waste dump centred on the last clicked point
  paf dump here W L [LIFT]      propose an engineered PAF waste dump centred on the last click
  stockpile here W L [LIFT]     propose an ore stockpile centred on the last clicked point
  plant here [W L] [ROUTE]      propose a plant (cil|heap_leach|flotation|beneficiation)
  plant rate TPD                set processing plant throughput (tonnes/day)
  tsf here [W L [H]]            propose a Tailings Storage Facility centred on the last clicked point
  conveyor [SP PLANT]           propose an Ore Conveyor from Ore Stockpile to Plant
  pipeline [PLANT TSF]          propose a Slurry & Reclaim Pipeline from Plant to TSF
  buy excavator|truck [N]       purchase capital equipment from cash balance
  upgrade bucket|plant [TPD]    invest in excavator bucket/hydraulics or plant expansion
  dewater on|off                toggle pit dewatering pumps
  zero_discharge on|off         toggle zero-discharge site runoff containment
  climate RAIN EVAP             set rainfall and evaporation (mm/day)
  pond here W L [KIND]          propose a water pond (contact_pond|sediment_pond|evap_pond)
  ard treat on|off              toggle hydrated-lime ARD neutralization treatment
  water                         show site-wide water and tailings balance
  dev MESSAGE                   relay a note/feature request directly to your developer coding agent
  dem flat|sample|PATH          load flat terrain, sample valley DEM, or a DEM file; resets
  deposit gold|gold_copper|copper|iron  switch mineral deposit preset; resets
  save [NAME]                   save the current mine project (default name: project)
  load NAME                     load a saved mine project
  saves                         list saved mine projects
  road                          propose a haul road through all clicked points
  confirm | cancel              build or discard the pending proposal
  assign PIT DUMP [SP] [PAF]    assign excavator to pit, waste dump, optional stockpile & PAF dump
  cutoff GRADE                  set gold cutoff grade in g/t Au (e.g. cutoff 0.8)
  economics                     show gold revenue, operating costs and net cashflow
  blast [VOLUME]                blast next in-situ rock (bank m3; default 20,000)
  blast strip                   blast current-bench cells between the last two clicked points
  autoblast on|off              toggle automatic blasting when blasted rock runs out
  drill [DEPTH]                 drill an exploration hole at the last clicked point (default 50 m)
  drill all [DEPTH]             drill exploration holes at all clicked points
  drill grid [SPACING] [DEPTH]  drill a grid between the last two clicked points (default 40 m)
  pit W L [D]                   resize the pit (m); keeps its east edge at the loading point; resets
  depth D                       change pit depth (m); resets
  reset                         start the scenario again
  status                        show the numbers
  help                          this list

Or type plain English to ask the AI agent (e.g. "build a pit here, 100 by 80 m, 20 m deep")."""


# --- tool functions (Phase 2 agent will call these) ------------------------
def start(world: World) -> str:
    world.running = True
    return "Running."


def pause(world: World) -> str:
    world.running = False
    return "Paused."


def set_speed(world: World, speed: float) -> str:
    return f"Speed set to {world.set_speed(speed):g}x."


def set_fleet(world: World, count: int) -> str:
    count = int(count)
    if count < 0 or count > 50:
        return "Fleet size must be between 0 and 50."
    with world.lock:
        sim = world.sim
        if count > 0 and not sim.ready:
            return "No active haulage loop yet. Assign an excavator to a pit and dump connected by a road first."
        while sim.active_trucks < count:
            sim.add_truck()
        while sim.active_trucks > count:
            sim.remove_truck()
    return f"Fleet set to {count} trucks (retiring trucks leave after their current cycle)."


def add_trucks(world: World, n: int = 1) -> str:
    return set_fleet(world, world.sim.active_trucks + int(n))


def remove_trucks(world: World, n: int = 1) -> str:
    return set_fleet(world, max(0, world.sim.active_trucks - int(n)))


def resize_pit(world: World, width: float, length: float, depth: float | None = None) -> str:
    """Resize the pit, keeping the middle of its east edge 5 m west of the loading point."""
    width, length = float(width), float(length)
    if not (5 <= width <= 400 and 5 <= length <= 400):
        return "Pit width and length must be between 5 and 400 m."
    lx, ly = world.cfg["haul_route"]["points_m"][0]
    pit = {"x_m": lx - 5.0 - width, "y_m": ly - length / 2.0, "width_m": width, "length_m": length}
    if depth is not None:
        pit["depth_m"] = float(depth)
    if pit["x_m"] < 0 or pit["y_m"] < 0 or pit["y_m"] + length > world.cfg["terrain"]["length_m"]:
        return "That pit would run off the map."
    world.reset({"pit": pit})
    return f"New pit {width:g} m x {length:g} m x {world.cfg['pit']['depth_m']:g} m deep. Scenario reset."


def set_depth(world: World, depth: float) -> str:
    depth = float(depth)
    if not 1 <= depth <= 100:
        return "Depth must be between 1 and 100 m."
    world.reset({"pit": {"depth_m": depth}})
    return f"Pit depth set to {depth:g} m. Scenario reset."


def reset(world: World) -> str:
    world.reset()
    return "Scenario reset."


def restart(world: World) -> str:
    from . import tools as mine_tools

    return mine_tools.restart_simulation(world)["message"]


def advance(world: World, amount: float, unit: str = "min") -> str:
    mult = {
        "s": 1, "sec": 1, "secs": 1,
        "m": 60, "min": 60, "mins": 60,
        "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
        "d": 86400, "day": 86400, "days": 86400,
        "w": 7 * 86400, "week": 7 * 86400, "weeks": 7 * 86400,
    }.get(unit.lower())
    if mult is None:
        return f"Unknown time unit '{unit}'. Use s, min, h, d or w."
    secs = float(amount) * mult
    if not 0 < secs <= 30 * 24 * 3600:
        return "Advance between 1 s and 30 days."
    dug_before = world.sim.dug_t
    world.advance(secs)
    s = world.sim.stats()
    dug_delta = s["tonnes_dug"] - dug_before
    t_now = float(s["sim_time_s"])
    day = int(t_now // 86400) + 1
    hh = int((t_now % 86400) // 3600)
    mm = int((t_now % 3600) // 60)
    clock_str = f"Day {day} {hh:02d}:{mm:02d}"
    if dug_delta > 0.5:
        return f"Advanced {amount:g} {unit} (+{dug_delta:,.0f} t dug, pit {s['pit_progress']:.1%}, now {clock_str})."
    return f"Advanced {amount:g} {unit} (now {clock_str})."


def status(world: World) -> str:
    s = world.sim.stats()
    h = s["sim_time_s"] / 3600
    ore_part = ""
    if s["ore_dumped_t"] > 0:
        ore_part = f" | ore {s['ore_dumped_t']:,.0f} t @ {s['ore_grade_gt']:.2f} g/t ({s['ore_gold_oz']:,.1f} oz)"
    return (f"t = {h:.2f} h | dug {s['tonnes_dug']:,.0f} t | dumped {s['tonnes_dumped']:,.0f} t "
            f"in {s['loads']} loads | {s['productivity_tph']:,.0f} t/h | "
            f"excavator {s['excavator_utilisation']:.0%} | pit {s['pit_progress']:.1%} "
            f"(bench {s['pit_bench']}/{s['pit_benches']}) | "
            f"blasted {s['blasted_in_place_m3']:,.0f} m3 | explosives {s['explosives_kg']:,.0f} kg"
            f"{ore_part} | trucks {s['trucks']}")


# --- text parser ------------------------------------------------------------
def _num(tok: str) -> float:
    return float(tok.rstrip("mx"))


def _is_num(tok: str) -> bool:
    try:
        _num(tok)
        return True
    except ValueError:
        return False


def _click_xy(pt) -> tuple[float, float]:
    if isinstance(pt, dict):
        return float(pt["x"]), float(pt["y"])
    return float(pt[0]), float(pt[1])


def _resolve_blast_pit_id(
    world: World,
    strip_rect: tuple[float, float, float, float] | None = None,
) -> tuple[int | None, str | None]:
    if world.sim.active_pit_id is not None:
        return world.sim.active_pit_id, None
    pits = world.layout.pits
    if not pits:
        return None, "No pit built yet."
    if len(pits) == 1:
        return next(iter(pits)), None
    if strip_rect is not None:
        rx, ry, rw, rl = strip_rect
        matches = [
            pid for pid, pit in sorted(pits.items())
            if rx < pit.rect[0] + pit.rect[2] and rx + rw > pit.rect[0]
            and ry < pit.rect[1] + pit.rect[3] and ry + rl > pit.rect[1]
        ]
        if len(matches) == 1:
            return matches[0], None
    return None, "Multiple pits exist; assign an excavator first to select the active pit."


def run_command(world: World, text: str) -> str:
    from . import tools

    try:
        toks = shlex.split(text.strip().lower())
    except ValueError:
        return f"Unknown command '{text.strip()}'. Type help."
    if not toks:
        return ""
    cmd, args = toks[0], toks[1:]
    try:
        if cmd in ("help", "?"):
            return HELP
        if cmd in ("start", "run", "go", "resume", "play"):
            return start(world)
        if cmd in ("pause", "stop"):
            return pause(world)
        if cmd == "speed" and args:
            return set_speed(world, _num(args[0]))
        if cmd in ("advance", "skip") and args:
            return advance(world, _num(args[0]), args[1] if len(args) > 1 else "min")
        if cmd in ("trucks", "fleet") and args:
            return set_fleet(world, int(_num(args[0])))
        if cmd == "add" and args and args[0].startswith("truck"):
            return add_trucks(world, int(_num(args[1])) if len(args) > 1 else 1)
        if cmd == "remove" and args and args[0].startswith("truck"):
            return remove_trucks(world, int(_num(args[1])) if len(args) > 1 else 1)
        if (
            cmd == "pit"
            and args
            and args[0] == "here"
            and len(args) in (3, 4)
            and all(_is_num(a) for a in args[1:])
        ):
            if not world.clicks:
                return "No clicked point yet. Click on the map first."
            cx, cy = _click_xy(world.clicks[-1])
            w, l = _num(args[1]), _num(args[2])
            d = _num(args[3]) if len(args) > 3 else float(world.cfg["pit"]["depth_m"])
            return tools.propose_pit(world, cx=cx, cy=cy, width=w, length=l, depth=d)["message"]
        if (
            cmd == "dump"
            and args
            and args[0] == "here"
            and len(args) in (3, 4)
            and all(_is_num(a) for a in args[1:])
        ):
            if not world.clicks:
                return "No clicked point yet. Click on the map first."
            cx, cy = _click_xy(world.clicks[-1])
            w, l = _num(args[1]), _num(args[2])
            lh = _num(args[3]) if len(args) > 3 else None
            return tools.propose_dump(world, cx=cx, cy=cy, width=w, length=l, lift_height=lh)["message"]
        if (
            cmd == "stockpile"
            and args
            and args[0] == "here"
            and len(args) in (3, 4)
            and all(_is_num(a) for a in args[1:])
        ):
            if not world.clicks:
                return "No clicked point yet. Click on the map first."
            cx, cy = _click_xy(world.clicks[-1])
            w, l = _num(args[1]), _num(args[2])
            lh = _num(args[3]) if len(args) > 3 else None
            return tools.propose_stockpile(world, cx=cx, cy=cy, width=w, length=l, lift_height=lh)["message"]
        if cmd == "plant" and args and args[0] == "here" and len(args) in (1, 2, 3, 4):
            if not world.clicks:
                return "No clicked point yet. Click on the map first."
            cx, cy = _click_xy(world.clicks[-1])
            rest = args[1:]
            w = l = route = None
            if len(rest) == 1 and not _is_num(rest[0]):
                route = rest[0]
            elif len(rest) == 2 and all(_is_num(a) for a in rest):
                w, l = _num(rest[0]), _num(rest[1])
            elif len(rest) == 3 and _is_num(rest[0]) and _is_num(rest[1]) and not _is_num(rest[2]):
                w, l, route = _num(rest[0]), _num(rest[1]), rest[2]
            elif len(rest) != 0:
                return "Bad arguments for 'plant here'. Use: plant here [W L] [cil|heap_leach|flotation|beneficiation]."
            return tools.propose_plant(world, cx=cx, cy=cy, width=w, length=l, route=route)["message"]
        if cmd == "plant" and len(args) == 2 and args[0] == "rate" and _is_num(args[1]):
            return tools.set_plant_rate(world, _num(args[1]))["message"]
        if cmd in ("economics", "econ") and not args:
            return tools.economics_summary(world)["message"]
        if cmd == "budget" and len(args) == 1 and _is_num(args[0]):
            return tools.set_budget(world, _num(args[0]), add=False)["message"]
        if cmd == "invest" and len(args) == 1 and _is_num(args[0]):
            return tools.set_budget(world, _num(args[0]), add=True)["message"]
        if cmd == "tsf" and args and args[0] == "here" and len(args) in (1, 3, 4) and all(_is_num(a) for a in args[1:]):
            if not world.clicks:
                return "No clicked point yet. Click on the map first."
            cx, cy = _click_xy(world.clicks[-1])
            w = _num(args[1]) if len(args) >= 3 else None
            l = _num(args[2]) if len(args) >= 3 else None
            dh = _num(args[3]) if len(args) == 4 else None
            return tools.propose_tsf(world, cx=cx, cy=cy, width=w, length=l, dam_height_m=dh)["message"]
        if cmd == "dewater":
            if len(args) == 1 and args[0] in ("on", "off"):
                return tools.set_dewatering(world, args[0] == "on")["message"]
            return "Bad arguments for 'dewater'. Use: dewater on|off."
        if cmd == "water" and not args:
            return tools.water_balance_summary(world)["message"]
        if cmd == "dev" and args:
            raw_msg = text.strip()[3:].strip()
            return tools.message_developer(world, raw_msg, category="note")["message"]
        if cmd == "dem" and len(args) == 1:
            return tools.load_dem(world, args[0])["message"]
        if cmd == "deposit" and len(args) == 1:
            return tools.set_deposit(world, args[0])["message"]
        if cmd == "save" and len(args) <= 1:
            from . import save as save_mod

            name = args[0] if args else "project"
            info = save_mod.save_project(world, name)
            kb = info["size_bytes"] / 1024.0
            return f"Saved project '{info['name']}' ({kb:.1f} KB)."
        if cmd == "load" and len(args) == 1:
            from . import save as save_mod

            try:
                info = save_mod.load_project(world, args[0])
            except FileNotFoundError as e:
                return str(e)
            h = info["sim_time_s"] / 3600.0
            return f"Loaded project '{info['name']}' (t = {h:.2f} h, paused)."
        if cmd == "saves" and not args:
            from . import save as save_mod

            items = save_mod.list_projects()
            if not items:
                return "No saved projects yet. Use 'save NAME' to save."
            parts = [f"{it['name']} ({it['pits']} pits, {it['dumps']} dumps, t={it['sim_time_s']/3600:.1f} h)" for it in items]
            return "Saved projects: " + "; ".join(parts)
        if cmd == "pit" and len(args) >= 2 and args[0] != "here":
            return resize_pit(world, _num(args[0]), _num(args[1]), _num(args[2]) if len(args) > 2 else None)
        if cmd == "road" and not args:
            points = [_click_xy(p) for p in world.clicks]
            return tools.propose_haul_road(world, points)["message"]
        if cmd == "confirm" and not args:
            return tools.confirm_build(world)["message"]
        if cmd == "cancel" and not args:
            return tools.cancel_build(world)["message"]
        if (
            cmd == "paf"
            and len(args) in (4, 5)
            and args[0] == "dump"
            and args[1] == "here"
            and all(_is_num(a) for a in args[2:])
        ):
            if not world.clicks:
                return "No clicked point yet. Click on the map first."
            cx, cy = _click_xy(world.clicks[-1])
            w, l = _num(args[2]), _num(args[3])
            lh = _num(args[4]) if len(args) > 4 else None
            return tools.propose_paf_dump(world, cx=cx, cy=cy, width=w, length=l, lift_height=lh)["message"]
        if cmd == "ard" and len(args) == 2 and args[0] == "treat" and args[1] in ("on", "off"):
            return tools.set_ard_treatment(world, args[1] == "on")["message"]
        if (
            cmd == "topsoil"
            and args
            and args[0] == "here"
            and len(args) in (3, 4)
            and all(_is_num(a) for a in args[1:])
        ):
            if not world.clicks:
                return "No clicked point yet. Click on the map first."
            cx, cy = _click_xy(world.clicks[-1])
            w, l = _num(args[1]), _num(args[2])
            lh = _num(args[3]) if len(args) > 3 else None
            return tools.propose_topsoil_stockpile(world, cx=cx, cy=cy, width=w, length=l, lift_height=lh)["message"]
        if cmd == "strip" and args and args[0] in ("topsoil", "overburden"):
            sub = args[0]
            rest = args[1:]
            if len(rest) > 2 or not all(_is_num(a) for a in rest):
                return f"Bad arguments for 'strip {sub}'. Use: strip {sub} [PIT_ID] [DEST_ID]."
            pid = int(_num(rest[0])) if len(rest) >= 1 else None
            did = int(_num(rest[1])) if len(rest) >= 2 else None
            if sub == "topsoil":
                return tools.strip_topsoil(world, pit_id=pid, topsoil_id=did)["message"]
            return tools.strip_overburden(world, pit_id=pid, dump_id=did)["message"]
        if cmd == "conveyor":
            if not args:
                pts = [list(p) for p in world.clicks] if len(world.clicks) >= 2 else None
                return tools.propose_conveyor(world, points=pts)["message"]
            if len(args) == 2 and _is_num(args[0]) and _is_num(args[1]):
                return tools.propose_conveyor(world, stockpile_id=int(_num(args[0])), plant_id=int(_num(args[1])))["message"]
            return "Bad arguments for 'conveyor'. Use: conveyor [STOCKPILE_ID PLANT_ID]."
        if cmd in ("pipeline", "pipe"):
            if not args:
                pts = [list(p) for p in world.clicks] if len(world.clicks) >= 2 else None
                return tools.propose_pipeline(world, points=pts)["message"]
            if len(args) == 2 and _is_num(args[0]) and _is_num(args[1]):
                return tools.propose_pipeline(world, plant_id=int(_num(args[0])), tsf_id=int(_num(args[1])))["message"]
            return "Bad arguments for 'pipeline'. Use: pipeline [PLANT_ID TSF_ID]."
        if cmd == "buy" and args:
            kind = args[0]
            count = int(_num(args[1])) if len(args) >= 2 and _is_num(args[1]) else 1
            return tools.buy_equipment(world, kind, count=count)["message"]
        if cmd == "upgrade" and args:
            kind = args[0]
            add_tpd = _num(args[1]) if len(args) >= 2 and _is_num(args[1]) else 2000.0
            return tools.buy_upgrade(world, kind, add_tpd=add_tpd)["message"]
        if cmd in ("zero_discharge", "zerodischarge") and len(args) == 1 and args[0] in ("on", "off"):
            return tools.set_climate(world, zero_discharge=(args[0] == "on"))["message"]
        if cmd == "climate" and len(args) == 2 and _is_num(args[0]) and _is_num(args[1]):
            return tools.set_climate(world, rainfall_mm_day=_num(args[0]), evaporation_mm_day=_num(args[1]))["message"]
        if cmd == "pond" and args and args[0] == "here" and len(args) in (3, 4) and _is_num(args[1]) and _is_num(args[2]):
            if not world.clicks:
                return "No clicked point yet. Click on the map first."
            cx, cy = _click_xy(world.clicks[-1])
            pkind = args[3] if len(args) == 4 else "contact_pond"
            return tools.propose_water_pond(world, cx=cx, cy=cy, width=_num(args[1]), length=_num(args[2]), kind=pkind)["message"]
        if cmd == "assign" and len(args) in (2, 3, 4):
            if not (_is_num(args[0]) and _is_num(args[1])):
                return "Bad arguments for 'assign'. Use: assign PIT DUMP [STOCKPILE|none] [PAF_DUMP]."
            sid = None
            paf_id = None
            if len(args) >= 3 and args[2] not in ("none", "-"):
                sid = int(_num(args[2]))
            if len(args) == 4 and args[3] not in ("none", "-"):
                paf_id = int(_num(args[3]))
            return tools.assign_excavator(
                world, int(_num(args[0])), int(_num(args[1])), stockpile_id=sid, paf_dump_id=paf_id
            )["message"]
        if cmd == "cutoff" and len(args) == 1 and _is_num(args[0]):
            return tools.set_cutoff(world, _num(args[0]))["message"]
        if cmd == "blast" and not args:
            pid, err = _resolve_blast_pit_id(world)
            if err is not None:
                return err
            return tools.blast(world, pid)["message"]
        if cmd == "blast" and len(args) == 1 and _is_num(args[0]):
            pid, err = _resolve_blast_pit_id(world)
            if err is not None:
                return err
            return tools.blast(world, pid, volume_m3=_num(args[0]))["message"]
        if cmd == "blast" and args == ["strip"]:
            if len(world.clicks) < 2:
                return "Need at least two clicked points (opposite corners of the strip)."
            x1, y1 = _click_xy(world.clicks[-2])
            x2, y2 = _click_xy(world.clicks[-1])
            rx, ry = min(x1, x2), min(y1, y2)
            rw, rl = abs(x2 - x1), abs(y2 - y1)
            pid, err = _resolve_blast_pit_id(world, strip_rect=(rx, ry, rw, rl))
            if err is not None:
                return err
            return tools.blast_strip(world, pid, x=rx, y=ry, width=rw, length=rl)["message"]
        if cmd == "autoblast":
            if len(args) == 1 and args[0] in ("on", "off"):
                return tools.set_auto_blast(world, args[0] == "on")["message"]
            return "Bad arguments for 'autoblast'. Use: autoblast on|off."
        if cmd == "drill":
            if not args or (len(args) == 1 and _is_num(args[0])):
                if not world.clicks:
                    return "No clicked point yet. Click on the map first."
                px, py = _click_xy(world.clicks[-1])
                depth = _num(args[0]) if args else None
                return tools.drill(world, x=px, y=py, depth_m=depth)["message"]
            if args[0] == "all" and len(args) in (1, 2) and (len(args) == 1 or _is_num(args[1])):
                if not world.clicks:
                    return "No clicked points yet. Click on the map first."
                depth = _num(args[1]) if len(args) == 2 else None
                lines = []
                for pt in list(world.clicks):
                    px, py = _click_xy(pt)
                    lines.append(tools.drill(world, x=px, y=py, depth_m=depth)["message"])
                return "\n".join(lines)
            if args[0] == "grid" and len(args) in (1, 2, 3) and all(_is_num(a) for a in args[1:]):
                if len(world.clicks) < 2:
                    return "Need at least two clicked points (opposite corners of the drill grid)."
                x1, y1 = _click_xy(world.clicks[-2])
                x2, y2 = _click_xy(world.clicks[-1])
                rx, ry = min(x1, x2), min(y1, y2)
                rw, rl = abs(x2 - x1), abs(y2 - y1)
                spacing = _num(args[1]) if len(args) >= 2 else None
                depth = _num(args[2]) if len(args) >= 3 else None
                return tools.drill_grid(
                    world, x=rx, y=ry, width=rw, length=rl, spacing_m=spacing, depth_m=depth
                )["message"]
        if cmd == "depth" and args:
            return set_depth(world, _num(args[0]))
        if cmd in ("autoroute", "autoroads") or (cmd == "auto" and args and args[0].lower() in ("road", "roads")):
            from . import tools as mine_tools

            return mine_tools.propose_auto_roads(world)["message"]
        if cmd == "reset":
            return reset(world)
        if cmd in ("restart", "rewind"):
            return restart(world)
        if cmd == "status":
            return status(world)
    except (ValueError, IndexError):
        return f"Bad arguments for '{cmd}'. Type help."
    return f"Unknown command '{text.strip()}'. Type help."
