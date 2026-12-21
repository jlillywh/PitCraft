"""Phase 15: Student Campaign Missions with Goals, 3-Star Scoring & Unlock Progression.

Built on top of the Phase 14 Blueprint core loop and Phase 15a seeded procedural geology.
Every score is derived strictly from physically honest MineSim telemetry (zero fake numbers).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PROGRESS_PATH = ROOT / "saves" / "campaign_progress.json"


@dataclass(frozen=True)
class CampaignMission:
    id: str
    number: int
    title: str
    tagline: str
    seed_code: str
    climate_profile: str
    budget_usd: float
    blueprint_start: bool
    primary_goal_text: str
    cost_star_text: str
    time_star_text: str
    safety_star_text: str
    student_tip: str


CAMPAIGN_MISSIONS: tuple[CampaignMission, ...] = (
    CampaignMission(
        id="first_gold_pour",
        number=1,
        title="First Gold Pour Under Budget",
        tagline="Explore a compact gold core, blueprint your starter mine, and pour 250 oz Au without going broke.",
        seed_code="AU-EASY-42",
        climate_profile="steady",
        budget_usd=25_000_000.0,
        blueprint_start=True,
        primary_goal_text="Pour >= 250 oz Au with Cash Balance >= $0",
        cost_star_text="Keep Cash Balance >= $10M at completion",
        time_star_text="Reach 250 oz Au within <= 14 simulated days",
        safety_star_text="Salvage topsoil (>0 t), 0 river discharge, 0 safety holds",
        student_tip="Drill a quick grid first, lay out Pit + Topsoil Pile + Waste Dump + Ore Stockpile + Heap Leach/CIL Plant in Blueprint 2D, then click Approve & Build!",
    ),
    CampaignMission(
        id="wet_season_zero_discharge",
        number=2,
        title="Zero-Discharge Wet Season",
        tagline="Keep a monsoon copper operation running for 10 days with zero polluted water discharge.",
        seed_code="CU-EASY-108",
        climate_profile="monsoon_tropical",
        budget_usd=28_000_000.0,
        blueprint_start=True,
        primary_goal_text="Run >= 10 days, mill >= 5,000 t ore, and keep 0 m3 river discharge",
        cost_star_text="Keep Cash Balance >= $8M after building water infrastructure",
        time_star_text="Complete all goals within <= 18 simulated days",
        safety_star_text="Maintain TSF freeboard >= 2.0 m and 0 pit flood halts",
        student_tip="Size your Contact & Evaporation Ponds early, keep Pit Dewatering ON, and open the GoldSim Water Balance Diagram to watch seasonal monsoon inflows!",
    ),
    CampaignMission(
        id="fleet_throughput_challenge",
        number=3,
        title="Fleet Throughput Target",
        tagline="Design short, smooth iron-ore haul roads to hit 300+ t/h using a compact 4-truck fleet.",
        seed_code="FE-EASY-303",
        climate_profile="arid_desert",
        budget_usd=25_000_000.0,
        blueprint_start=True,
        primary_goal_text="Mine >= 30,000 t total rock at >= 300 t/h using <= 4 haul trucks",
        cost_star_text="Keep total CAPEX <= $16M",
        time_star_text="Hit the target within <= 7 simulated days",
        safety_star_text="Average truck queue < 4.5 min/load and 0 safety holds",
        student_tip="Short, low-grade haul roads keep trucks cycling fast — check the Fleet Advisor banner if trucks queue behind your excavator!",
    ),
    CampaignMission(
        id="positive_npv_closure",
        number=4,
        title="Positive-NPV Responsible Closure",
        tagline="Build a profitable gold mine, pay back investors (NPV > $0), and revegetate >= 50% of waste dumps.",
        seed_code="AU-STD-707",
        climate_profile="temperate_seasonal",
        budget_usd=25_000_000.0,
        blueprint_start=True,
        primary_goal_text="Achieve NPV (@8%) > $0, Cash >= $25M, and Rehab >= 50% of waste area",
        cost_star_text="Achieve NPV (@8%) >= $5M",
        time_star_text="Achieve profitable closure within <= 45 simulated days",
        safety_star_text="Rehabilitate >= 80% of disturbed waste area with 0 river discharge",
        student_tip="Always strip and stockpile organic topsoil first — you will re-spread it onto your finished Waste Dump via Rehabilitate Pad to shrink your Closure Bond!",
    ),
)

MISSIONS_BY_ID: dict[str, CampaignMission] = {m.id: m for m in CAMPAIGN_MISSIONS}


def load_campaign_progress(path: Path | None = None) -> dict[str, Any]:
    p = PROGRESS_PATH if path is None else path
    if not p.exists():
        return {"completed": {}, "unlocked": [CAMPAIGN_MISSIONS[0].id]}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {"completed": {}, "unlocked": [CAMPAIGN_MISSIONS[0].id]}
        unlocked = list(data.get("unlocked") or [CAMPAIGN_MISSIONS[0].id])
        if CAMPAIGN_MISSIONS[0].id not in unlocked:
            unlocked.insert(0, CAMPAIGN_MISSIONS[0].id)
        return {"completed": dict(data.get("completed") or {}), "unlocked": unlocked}
    except (OSError, ValueError):
        return {"completed": {}, "unlocked": [CAMPAIGN_MISSIONS[0].id]}


def save_campaign_progress(progress: dict[str, Any], path: Path | None = None) -> None:
    p = PROGRESS_PATH if path is None else path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(progress, indent=2), encoding="utf-8")


def list_missions_status(active_mission_id: str | None = None, path: Path | None = None) -> list[dict[str, Any]]:
    prog = load_campaign_progress(path)
    unlocked_set = set(prog.get("unlocked") or [CAMPAIGN_MISSIONS[0].id])
    completed = prog.get("completed") or {}
    out: list[dict[str, Any]] = []
    for m in CAMPAIGN_MISSIONS:
        rec = completed.get(m.id) or {}
        out.append({
            "id": m.id,
            "number": m.number,
            "title": m.title,
            "tagline": m.tagline,
            "seed_code": m.seed_code,
            "climate_profile": m.climate_profile,
            "budget_usd": m.budget_usd,
            "primary_goal_text": m.primary_goal_text,
            "cost_star_text": m.cost_star_text,
            "time_star_text": m.time_star_text,
            "safety_star_text": m.safety_star_text,
            "student_tip": m.student_tip,
            "unlocked": m.id in unlocked_set,
            "completed": bool(rec.get("completed", False)),
            "best_stars": int(rec.get("best_stars", 0)),
            "active": m.id == active_mission_id,
        })
    return out


def evaluate_mission(mission_id: str, stats: dict[str, Any], path: Path | None = None, persist: bool = True) -> dict[str, Any]:
    """Evaluate a live MineSim stats dict against a campaign mission's goals & 3-star rubric."""
    m = MISSIONS_BY_ID.get(mission_id)
    if m is None:
        return {"ok": False, "message": f"Unknown campaign mission {mission_id!r}."}

    days = float(stats.get("sim_time_s", 0.0)) / 86400.0
    cash = float(stats.get("cash_balance_usd", 0.0))
    capex = float(stats.get("capex_usd", 0.0))
    dug_t = float(stats.get("tonnes_dug", 0.0))
    ore_proc_t = float(stats.get("ore_processed_t", 0.0))
    au_oz = float(stats.get("gold_recovered_oz", 0.0))
    tph = float(stats.get("productivity_tph", 0.0))
    trucks = int(stats.get("trucks", 0))
    queue_min = float(stats.get("avg_queue_min_per_load", 0.0))
    river_m3 = float(stats.get("water_river_discharge_m3", 0.0))
    ts_t = float(stats.get("topsoil_stripped_t", 0.0))
    tsf_fb = stats.get("tsf_freeboard_m")
    npv = float(stats.get("npv_usd", 0.0))
    rehab_pct = float(stats.get("rehab_pct", 0.0))
    alerts = stats.get("feedback_alerts") or []
    has_safety_halt = any(
        a.get("id") in ("pit_bench_flooded", "pit_wall_stability_hold", "tsf_freeboard_halt")
        for a in alerts
    )

    if m.id == "first_gold_pour":
        goal_met = au_oz >= 250.0 and cash >= 0.0
        goal_why = f"Poured {au_oz:,.1f} / 250 oz Au; Cash ${cash:,.0f}."
        s_cost = goal_met and cash >= 10_000_000.0
        w_cost = f"Cash balance ${cash:,.0f} ({'>=' if s_cost else '<'} $10M target)."
        s_time = goal_met and days <= 14.0
        w_time = f"Completed on Day {days:.1f} ({'<=' if s_time else '>'} 14 days)."
        s_safe = goal_met and ts_t > 0.0 and river_m3 <= 1e-3 and not has_safety_halt
        w_safe = f"Topsoil salvaged {ts_t:,.0f} t, river discharge {river_m3:.1f} m3, safety halts: {'none' if not has_safety_halt else 'ACTIVE'}."
    elif m.id == "wet_season_zero_discharge":
        goal_met = days >= 10.0 and ore_proc_t >= 5_000.0 and river_m3 <= 1e-3
        goal_why = f"Day {days:.1f}/10, milled {ore_proc_t:,.0f}/5,000 t, river discharge {river_m3:.1f} m3."
        s_cost = goal_met and cash >= 8_000_000.0
        w_cost = f"Cash balance ${cash:,.0f} ({'>=' if s_cost else '<'} $8M target)."
        s_time = goal_met and days <= 18.0
        w_time = f"Completed on Day {days:.1f} ({'<=' if s_time else '>'} 18 days)."
        fb_ok = (tsf_fb is None) or (float(tsf_fb) >= 2.0)
        s_safe = goal_met and fb_ok and not has_safety_halt
        w_safe = f"TSF freeboard {f'{float(tsf_fb):.2f} m' if tsf_fb is not None else 'n/a'}, safety halts: {'none' if not has_safety_halt else 'ACTIVE'}."
    elif m.id == "fleet_throughput_challenge":
        goal_met = dug_t >= 30_000.0 and tph >= 300.0 and trucks <= 4
        goal_why = f"Dug {dug_t:,.0f}/30,000 t at {tph:,.0f}/300 t/h with {trucks} trucks (limit 4)."
        s_cost = goal_met and capex <= 16_000_000.0
        w_cost = f"Total CAPEX ${capex:,.0f} ({'<=' if s_cost else '>'} $16M target)."
        s_time = goal_met and days <= 7.0
        w_time = f"Completed on Day {days:.1f} ({'<=' if s_time else '>'} 7 days)."
        s_safe = goal_met and queue_min < 4.5 and not has_safety_halt
        w_safe = f"Avg truck queue {queue_min:.1f} min/load (< 4.5 min target), safety halts: {'none' if not has_safety_halt else 'ACTIVE'}."
    else:  # positive_npv_closure
        goal_met = npv > 0.0 and cash >= 25_000_000.0 and rehab_pct >= 50.0
        goal_why = f"NPV ${npv:,.0f} (> $0), Cash ${cash:,.0f} (>= $25M), Rehab {rehab_pct:.1f}% (>= 50%)."
        s_cost = goal_met and npv >= 5_000_000.0
        w_cost = f"Mine-life NPV ${npv:,.0f} ({'>=' if s_cost else '<'} $5M target)."
        s_time = goal_met and days <= 45.0
        w_time = f"Completed on Day {days:.1f} ({'<=' if s_time else '>'} 45 days)."
        s_safe = goal_met and rehab_pct >= 80.0 and river_m3 <= 1e-3 and not has_safety_halt
        w_safe = f"Rehab {rehab_pct:.1f}% (>= 80% target), discharge {river_m3:.1f} m3."

    stars = (1 if s_cost else 0) + (1 if s_time else 0) + (1 if s_safe else 0)
    unlocked_next: str | None = None
    if goal_met and persist:
        prog = load_campaign_progress(path)
        prev = prog["completed"].get(m.id) or {}
        prog["completed"][m.id] = {
            "completed": True,
            "best_stars": max(int(prev.get("best_stars", 0)), stars),
        }
        # Unlock the next mission in sequence
        idx = m.number  # 1-based -> next index in 0-based tuple
        if idx < len(CAMPAIGN_MISSIONS):
            nxt_id = CAMPAIGN_MISSIONS[idx].id
            if nxt_id not in prog["unlocked"]:
                prog["unlocked"].append(nxt_id)
                unlocked_next = nxt_id
        save_campaign_progress(prog, path)

    return {
        "ok": True,
        "mission_id": m.id,
        "number": m.number,
        "title": m.title,
        "goal_met": goal_met,
        "goal_summary": goal_why,
        "stars": stars,
        "max_stars": 3,
        "unlocked_next": unlocked_next,
        "criteria": [
            {"pillar": "Cost", "earned": s_cost, "target": m.cost_star_text, "reason": w_cost},
            {"pillar": "Time", "earned": s_time, "target": m.time_star_text, "reason": w_time},
            {"pillar": "Safety & Env", "earned": s_safe, "target": m.safety_star_text, "reason": w_safe},
        ],
        "message": (
            f"Mission {m.number} ({m.title}): {'COMPLETE' if goal_met else 'IN PROGRESS'} — "
            f"{stars}/3 stars. {goal_why}"
        ),
    }
