"""Phase 15: Student Campaign Missions with 3-Star Scoring, Unlock Progression & Results Breakdown.

Built on top of the Phase 14 Blueprint core loop and Phase 15a 'easy' seeded procedural geology.
Every mission evaluates live physically honest simulation telemetry (zero fake numbers) and
explains WHY the player earned each star in plain student-friendly language.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PROGRESS_PATH = ROOT / "saves" / "campaign_progress.json"


@dataclass(frozen=True)
class Mission:
    id: str
    number: int
    title: str
    subtitle: str
    seed_code: str
    climate_profile: str
    budget_usd: float
    blueprint_start: bool
    primary_goal_text: str
    student_tip: str
    goals: tuple[str, ...]


CAMPAIGN_MISSIONS: tuple[Mission, ...] = (
    Mission(
        id="m1_first_gold",
        number=1,
        title="First Gold Pour Under Budget",
        subtitle="Explore, lay out your 2D Blueprint, build, and pour 250 oz Au while keeping CAPEX under $12M.",
        seed_code="AU-EASY-101",
        climate_profile="arid_desert",
        budget_usd=20_000_000.0,
        blueprint_start=True,
        primary_goal_text="Pour >= 250 oz Au with cash >= $5M and CAPEX <= $12M.",
        student_tip="Use Explore -> Drill Grid first to find the compact high-grade core, then lay out a lean Heap Leach mine in 2D Blueprint Mode!",
        goals=(
            "Pour >= 250 oz of gold",
            "Keep total build CAPEX <= $12.0M and cash >= $5.0M",
            "Maintain safe pit walls (FoS >= 1.30) and zero river discharge",
        ),
    ),
    Mission(
        id="m2_zero_discharge_monsoon",
        number=2,
        title="Zero-Discharge Wet Season",
        subtitle="Survive 10 days of Monsoon climate + a 100-yr storm surge with zero discharge & dry pit.",
        seed_code="AU-EASY-202",
        climate_profile="monsoon_tropical",
        budget_usd=25_000_000.0,
        blueprint_start=True,
        primary_goal_text="Operate >= 10 monsoon days with 0 m³ river discharge and pit sump < 1.0 m.",
        student_tip="Size a generous Contact Water Pond + Evaporation Pond and connect a Pit Dewatering Pump before the monsoon peaks.",
        goals=(
            "Operate >= 10 sim days in Monsoon climate with 0 m³ river discharge",
            "Keep pit sump < 1.0 m (no flooding) and exact 0.0 m³ water balance",
            "Pour >= 150 oz Au while keeping wall FoS >= 1.30",
        ),
    ),
    Mission(
        id="m3_fleet_throughput",
        number=3,
        title="Hit 12,000 t/d With Your Fleet",
        subtitle="Reach 500 t/h (12,000 t/d) iron ore mining rate with <= 6 trucks and low queue congestion.",
        seed_code="FE-EASY-303",
        climate_profile="steady",
        budget_usd=25_000_000.0,
        blueprint_start=True,
        primary_goal_text="Achieve >= 500 t/h (12,000 t/d) with <= 6 trucks and <= 3.5 min/load queue.",
        student_tip="Keep haul roads short and <= 10% grade, and match a 2nd excavator or upgraded bucket to eliminate truck queueing.",
        goals=(
            "Achieve >= 500 t/h (12,000 t/d) mining productivity with <= 6 trucks",
            "Keep average truck queue wait <= 3.5 min/load",
            "Keep max haul road grade <= 10% and exact 0.0 t mass balance",
        ),
    ),
    Mission(
        id="m4_positive_npv_closure",
        number=4,
        title="Close the Mine With Positive NPV",
        subtitle="Generate positive NPV (@8%), rehabilitate >= 50% of waste dumps, and close cleanly.",
        seed_code="CU-EASY-404",
        climate_profile="temperate_seasonal",
        budget_usd=25_000_000.0,
        blueprint_start=True,
        primary_goal_text="Achieve NPV (@8%) > $0 and progressively rehabilitate >= 50% of waste dumps.",
        student_tip="Salvage organic topsoil onto a Topsoil Pile on Day 1 so you can re-spread it over waste dumps later to cut your closure bond!",
        goals=(
            "Achieve positive mine-life NPV (@8%) > $0",
            "Progressively rehabilitate >= 50% of waste dump area with salvaged topsoil",
            "Keep zero river discharge and safe pit walls (FoS >= 1.30)",
        ),
    ),
)

MISSIONS_BY_ID: dict[str, Mission] = {m.id: m for m in CAMPAIGN_MISSIONS}


def _default_progress() -> dict[str, Any]:
    return {"unlocked": [CAMPAIGN_MISSIONS[0].id], "best_stars": {}}


def load_campaign_progress(path: Path | None = None) -> dict[str, Any]:
    p = PROGRESS_PATH if path is None else path
    if not p.exists():
        return _default_progress()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        unlocked = list(data.get("unlocked") or [CAMPAIGN_MISSIONS[0].id])
        if CAMPAIGN_MISSIONS[0].id not in unlocked:
            unlocked.insert(0, CAMPAIGN_MISSIONS[0].id)
        best = {str(k): int(v) for k, v in (data.get("best_stars") or {}).items()}
        return {"unlocked": unlocked, "best_stars": best}
    except (OSError, ValueError, TypeError):
        return _default_progress()


def save_campaign_progress(prog: dict[str, Any], path: Path | None = None) -> None:
    p = PROGRESS_PATH if path is None else path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(prog, indent=2), encoding="utf-8")


def list_missions_status(active_mission_id: str | None = None, path: Path | None = None) -> list[dict[str, Any]]:
    prog = load_campaign_progress(path=path)
    unlocked = set(prog.get("unlocked") or [])
    best = prog.get("best_stars") or {}
    out: list[dict[str, Any]] = []
    for m in CAMPAIGN_MISSIONS:
        out.append({
            "id": m.id,
            "number": m.number,
            "title": m.title,
            "subtitle": m.subtitle,
            "seed_code": m.seed_code,
            "climate_profile": m.climate_profile,
            "budget_usd": m.budget_usd,
            "primary_goal": m.primary_goal_text,
            "student_tip": m.student_tip,
            "goals": list(m.goals),
            "unlocked": m.id in unlocked,
            "active": active_mission_id == m.id,
            "best_stars": int(best.get(m.id, 0)),
        })
    return out


def evaluate_mission(
    mission_id: str,
    stats: dict[str, Any],
    *,
    persist: bool = False,
    path: Path | None = None,
) -> dict[str, Any]:
    """Evaluate a campaign mission against live simulation stats and return 0-3 stars + plain-English reasons."""
    m = MISSIONS_BY_ID.get(mission_id)
    if m is None:
        raise ValueError(f"Unknown mission_id {mission_id!r}")

    sim_days = float(stats.get("sim_time_s", 0.0)) / 86400.0
    gold_oz = float(stats.get("gold_recovered_oz", 0.0))
    capex = float(stats.get("capex_usd", 0.0))
    cash = float(stats.get("cash_balance_usd", 0.0))
    raw_fos = stats.get("wall_fos")
    if raw_fos is None:
        raw_fos = stats.get("pit_wall_fos", 2.0)
    fos = float(raw_fos)
    discharge = float(stats.get("river_discharge_m3", 0.0))
    pit_depth = float(stats.get("pit_water_depth_m", 0.0))
    tph = float(stats.get("productivity_tph", 0.0))
    trucks = int(stats.get("trucks", 0))
    queue_min = float(stats.get("avg_queue_min_per_load", 0.0))
    max_grade = float(stats.get("max_route_grade_pct", 0.0))
    mass_err = abs(float(stats.get("mass_balance_error_t", 0.0)))
    water_err = abs(float(stats.get("water_balance_error_m3", 0.0)))
    npv = float(stats.get("npv_usd", 0.0))
    rehab_pct = float(stats.get("rehab_pct", 0.0))

    criteria: list[dict[str, Any]] = []
    if mission_id == "m1_first_gold":
        c1 = gold_oz >= 250.0 and cash >= 5_000_000.0
        c2 = capex <= 12_000_000.0 and sim_days <= 25.0
        c3 = fos >= 1.30 and discharge <= 0.1 and mass_err < 1e-3
        criteria = [
            {
                "star": 1, "label": "First Gold Pour & Solvency", "passed": c1,
                "actual": f"{gold_oz:.0f} oz Au, ${cash/1e6:.2f}M cash",
                "target": ">= 250 oz Au & >= $5.0M cash",
                "why": "Target met — gold revenue is flowing cleanly!" if c1 else "Keep milling ore to reach 250 oz Au while keeping >= $5M cash.",
            },
            {
                "star": 2, "label": "Capital Discipline & Speed", "passed": c2,
                "actual": f"${capex/1e6:.2f}M CAPEX, Day {sim_days:.1f}",
                "target": "<= $12.0M CAPEX & <= Day 25",
                "why": "Lean footprint — you built under budget and on schedule!" if c2 else "Avoid over-building CAPEX above $12M and hit the pour within 25 days.",
            },
            {
                "star": 3, "label": "Safety & Zero-Discharge Stewardship", "passed": c3,
                "actual": f"FoS {fos:.2f}, {discharge:.0f} m³ discharge",
                "target": "FoS >= 1.30 & 0 m³ discharge",
                "why": "Engineering excellence — stable pit walls and zero off-site discharge!" if c3 else "Keep pit walls safe (FoS >= 1.30) with zero off-site water discharge.",
            },
        ]
    elif mission_id == "m2_zero_discharge_monsoon":
        c1 = sim_days >= 10.0 and discharge <= 0.1
        c2 = pit_depth < 1.0 and water_err < 1e-2
        c3 = gold_oz >= 150.0 and fos >= 1.30
        criteria = [
            {
                "star": 1, "label": "10-Day Monsoon Zero Discharge", "passed": c1,
                "actual": f"Day {sim_days:.1f}, {discharge:.0f} m³ discharge",
                "target": ">= 10 days & 0 m³ discharge",
                "why": "Contained the wet season with zero off-site discharge!" if c1 else "Run at least 10 monsoon days while containing all runoff on site.",
            },
            {
                "star": 2, "label": "Dry Pit & Closed Water Balance", "passed": c2,
                "actual": f"Pit sump {pit_depth:.2f} m",
                "target": "Pit sump < 1.0 m",
                "why": "Dewatering pumps kept the pit dry and excavators working!" if c2 else "Turn on pit dewatering and route water to ponds so sump stays < 1.0 m.",
            },
            {
                "star": 3, "label": "Wet-Season Production & Wall Stability", "passed": c3,
                "actual": f"{gold_oz:.0f} oz Au, FoS {fos:.2f}",
                "target": ">= 150 oz Au & FoS >= 1.30",
                "why": "Kept pouring gold safely through heavy tropical rain!" if c3 else "Maintain >= 150 oz Au production and stable pit slopes (FoS >= 1.30).",
            },
        ]
    elif mission_id == "m3_fleet_throughput":
        c1 = tph >= 500.0 and 1 <= trucks <= 6
        c2 = queue_min <= 3.5 and tph > 0.0
        c3 = max_grade <= 10.0 and mass_err < 1e-3
        criteria = [
            {
                "star": 1, "label": "12,000 t/d Fleet Throughput", "passed": c1,
                "actual": f"{tph:.0f} t/h ({tph*24:,.0f} t/d) with {trucks} trucks",
                "target": ">= 500 t/h (12k t/d) & <= 6 trucks",
                "why": "High-tonnage iron haulage hitting target with a lean truck fleet!" if c1 else "Reach >= 500 t/h with <= 6 trucks (upgrade bucket or add a 2nd excavator).",
            },
            {
                "star": 2, "label": "Low Queue Congestion", "passed": c2,
                "actual": f"{queue_min:.1f} min/load queue",
                "target": "<= 3.5 min/load",
                "why": "Well-matched shovel-to-truck ratio with minimal waiting!" if c2 else "Reduce truck queuing below 3.5 min/load by matching excavators to trucks.",
            },
            {
                "star": 3, "label": "Grade-Compliant Haulage", "passed": c3,
                "actual": f"Max grade {max_grade:.1f}%",
                "target": "<= 10.0% grade & 0.0 t error",
                "why": "Smooth haul roads <= 10% grade preserve rimpull and tyres!" if c3 else "Keep surface haul road grades <= 10% for safe, efficient cycles.",
            },
        ]
    else:  # m4_positive_npv_closure
        waste_rehab = float(stats.get("waste_rehab_pct", rehab_pct))
        c1 = npv > 0.0 and waste_rehab >= 50.0
        c2 = waste_rehab >= 90.0
        c3 = discharge <= 0.1 and fos >= 1.30
        criteria = [
            {
                "star": 1, "label": "Positive NPV & Progressive Rehab", "passed": c1,
                "actual": f"NPV ${npv/1e6:.2f}M, {waste_rehab:.0f}% waste rehab",
                "target": "NPV > $0 & >= 50% waste rehab",
                "why": "Profitable lifecycle economics paired with real waste-dump reclamation!" if c1 else "Generate NPV > $0 and rehabilitate >= 50% of waste dumps with salvaged topsoil.",
            },
            {
                "star": 2, "label": "Full Site Reclamation", "passed": c2,
                "actual": f"{waste_rehab:.0f}% waste dumps rehabilitated",
                "target": ">= 90% waste dumps rehabilitated",
                "why": "Near-complete revegetation drastically cut your closure bond liability!" if c2 else "Rehabilitate >= 90% of waste/PAF dumps to earn the reclamation star.",
            },
            {
                "star": 3, "label": "Clean Environmental Handover", "passed": c3,
                "actual": f"FoS {fos:.2f}, {discharge:.0f} m³ discharge",
                "target": "FoS >= 1.30 & 0 m³ discharge",
                "why": "Responsible mine closure ready for regulatory bond release!" if c3 else "Maintain stable final pit walls (FoS >= 1.30) and zero discharge.",
            },
        ]

    completed = bool(criteria[0]["passed"])
    stars = (1 + sum(1 for c in criteria[1:] if c["passed"])) if completed else 0
    next_id = CAMPAIGN_MISSIONS[m.number].id if m.number < len(CAMPAIGN_MISSIONS) else None
    unlocked_next = None

    if persist:
        prog = load_campaign_progress(path=path)
        if stars > int(prog["best_stars"].get(mission_id, 0)):
            prog["best_stars"][mission_id] = stars
        if completed and next_id and next_id not in prog["unlocked"]:
            prog["unlocked"].append(next_id)
            unlocked_next = next_id
        save_campaign_progress(prog, path=path)

    summary = (
        f"Mission {m.number} ({m.title}): {'PASSED' if completed else 'IN PROGRESS'} ({stars}/3 stars) — "
        + "; ".join(f"{'✓' if c['passed'] else '○'} {c['label']}" for c in criteria)
    )
    return {
        "ok": True,
        "id": mission_id,
        "number": m.number,
        "title": m.title,
        "completed": completed,
        "stars": stars,
        "max_stars": 3,
        "criteria": criteria,
        "next_mission_id": next_id,
        "unlocked_next": unlocked_next,
        "summary": summary,
        "message": summary + (f" Unlocked {unlocked_next}!" if unlocked_next else ""),
    }
