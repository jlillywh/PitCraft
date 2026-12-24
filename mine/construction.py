"""Phase 14: Blueprint Mode & Dependency-Ordered Staged Construction Engine.

Separates ``planned`` (2D blueprint) from ``building`` and ``built`` (as-constructed)
state for every mine facility and mid-run expansion. Existing saves, starter scenarios,
and direct builds outside Blueprint Mode default to ``built`` for 100% backwards
compatibility.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

STAGE_EARLY_WORKS = 1
STAGE_ROADS_PIPES = 2
STAGE_PAD_PREP = 3
STAGE_FACILITIES = 4
STAGE_EXPANSION = 5

STAGE_NAMES = {
    STAGE_EARLY_WORKS: "Stage 1: Early Works & Mobilization",
    STAGE_ROADS_PIPES: "Stage 2: Roads, Channels & Water Pipes",
    STAGE_PAD_PREP: "Stage 3: Pad Site-Prep & Liners",
    STAGE_FACILITIES: "Stage 4: Processing Plant, TSF & Conveyors",
    STAGE_EXPANSION: "Stage 5: Blueprint Expansion Works",
}

DEFAULT_DURATIONS_H: dict[str, float] = {
    "early_works_laydown": 8.0,
    "early_works_office": 6.0,
    "early_works_access": 8.0,
    "road": 6.0,
    "channel": 6.0,
    "water_pipe": 6.0,
    "pump": 6.0,
    "topsoil": 8.0,
    "dump": 12.0,
    "stockpile": 12.0,
    "paf_dump": 14.0,
    "water_pond": 14.0,
    "pit": 10.0,
    "conveyor": 16.0,
    "pipeline": 14.0,
    "plant": 30.0,
    "tsf": 28.0,
    # Stage 5 mid-run blueprint expansions
    "pit_pushback": 12.0,
    "pit_redesign": 8.0,
    "dump_extension": 10.0,
    "dump_lift": 8.0,
    "tsf_raise": 18.0,
    "plant_expansion": 20.0,
    "road_reroute": 6.0,
    "pipe_reroute": 5.0,
}

EQUIPMENT_LABELS: dict[str, str] = {
    "early_works_laydown": "Grader + Compactor",
    "early_works_office": "Crane + Utility Crew",
    "early_works_access": "Motor Grader + Dozer",
    "road": "Motor Grader + Roller",
    "channel": "Civil Excavator",
    "water_pipe": "Trencher + Pipe Crew",
    "pump": "Millwright + Crane",
    "topsoil": "D10 Dozer + Scraper",
    "dump": "Dozer + Compactor",
    "stockpile": "Dozer + Loader",
    "paf_dump": "Liner Crew + Dozer",
    "water_pond": "Excavator + HDPE Liner Crew",
    "pit": "Pioneer Dozer + Survey",
    "conveyor": "Structural Crane Crew",
    "pipeline": "Pipe Weld Crew",
    "plant": "Heavy Crane + EPCM Crew",
    "tsf": "Embankment Dozer + Compactor",
    "pit_pushback": "Pioneer Dozer + Drill Rig",
    "pit_redesign": "Geotech Survey + Dozer",
    "dump_extension": "Clearing Dozer + Grader",
    "dump_lift": "Dozer + Compactor",
    "tsf_raise": "Rockfill Haul + Compactor",
    "plant_expansion": "Heavy Crane + Millwright Crew",
    "road_reroute": "Motor Grader + Civil Crew",
    "pipe_reroute": "Trencher + Pipe Crew",
}


def stage_for_kind(kind: str) -> int:
    k = str(kind).lower()
    if k.startswith("early_works_"):
        return STAGE_EARLY_WORKS
    if k in ("road", "channel", "water_pipe", "pump"):
        return STAGE_ROADS_PIPES
    if k in ("topsoil", "dump", "stockpile", "paf_dump", "water_pond", "pit"):
        return STAGE_PAD_PREP
    if k in ("conveyor", "pipeline", "plant", "tsf"):
        return STAGE_FACILITIES
    return STAGE_EXPANSION


def facility_key(kind: str, target_id: int | None) -> str:
    """Canonical facility key matching frontend/backend identifiers (e.g. 'pit:1', 'dump:2')."""
    k = str(kind).lower()
    if k in ("topsoil", "stockpile", "paf_dump", "waste", "ore"):
        k = "dump"
    elif k in ("water_pond", "contact_pond", "sediment_pond", "evap_pond"):
        k = "pond"
    elif k == "haul_road":
        k = "road"
    return f"{k}:{target_id}" if target_id is not None else k


@dataclass
class ConstructionTask:
    id: int
    stage: int
    kind: str
    label: str
    target_id: int | None = None
    facility_ref: str = ""
    geometry: dict[str, Any] = field(default_factory=dict)
    depends_on: list[int] = field(default_factory=list)
    duration_s: float = 28800.0
    elapsed_s: float = 0.0
    capex_usd: float = 0.0
    capex_spent_usd: float = 0.0
    status: str = "planned"  # "planned" | "building" | "built"
    approved: bool = False
    equipment_label: str = "Civil Crew"
    payload: dict[str, Any] = field(default_factory=dict)

    @property
    def progress(self) -> float:
        if self.status == "built":
            return 1.0
        if self.duration_s <= 1e-6:
            return 1.0 if self.status == "built" else 0.0
        return max(0.0, min(1.0, self.elapsed_s / self.duration_s))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": int(self.id),
            "stage": int(self.stage),
            "stage_name": STAGE_NAMES.get(self.stage, f"Stage {self.stage}"),
            "kind": self.kind,
            "label": self.label,
            "target_id": self.target_id,
            "facility_ref": self.facility_ref,
            "geometry": self.geometry,
            "depends_on": list(self.depends_on),
            "duration_s": round(float(self.duration_s), 1),
            "elapsed_s": round(float(self.elapsed_s), 1),
            "progress": round(float(self.progress), 4),
            "capex_usd": round(float(self.capex_usd), 2),
            "capex_spent_usd": round(float(self.capex_spent_usd), 2),
            "status": self.status,
            "approved": bool(self.approved),
            "equipment_label": self.equipment_label,
            "payload": dict(self.payload),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ConstructionTask":
        return cls(
            id=int(d["id"]),
            stage=int(d.get("stage", stage_for_kind(str(d.get("kind", ""))))),
            kind=str(d["kind"]),
            label=str(d.get("label", d["kind"])),
            target_id=int(d["target_id"]) if d.get("target_id") is not None else None,
            facility_ref=str(d.get("facility_ref", "")),
            geometry=dict(d.get("geometry") or {}),
            depends_on=[int(x) for x in (d.get("depends_on") or [])],
            duration_s=float(d.get("duration_s", 28800.0)),
            elapsed_s=float(d.get("elapsed_s", 0.0)),
            capex_usd=float(d.get("capex_usd", 0.0)),
            capex_spent_usd=float(d.get("capex_spent_usd", 0.0)),
            status=str(d.get("status", "planned")),
            approved=bool(d.get("approved", False)),
            equipment_label=str(d.get("equipment_label", "Civil Crew")),
            payload=dict(d.get("payload") or {}),
        )


class BlueprintPlan:
    """Tracks planned vs building vs built mine layout and staged construction queue."""

    def __init__(self, cfg: dict | None = None):
        self.cfg = cfg or {}
        self.mode: bool = False
        self.tasks: list[ConstructionTask] = []
        self._next_id: int = 1
        self.facility_status: dict[str, str] = {}
        self.early_works: dict[str, Any] | None = None
        self.core_commissioned: bool = False
        self.saved_plan_a: dict[str, Any] | None = None

    def clear(self) -> None:
        self.tasks.clear()
        self._next_id = 1
        self.facility_status.clear()
        self.early_works = None
        self.core_commissioned = False
        self.saved_plan_a = None

    def get_status(self, ref: str) -> str:
        """Return 'planned', 'building', or 'built' (defaults to 'built' for legacy/direct builds)."""
        return self.facility_status.get(ref, "built")

    def is_built(self, ref: str) -> bool:
        return self.get_status(ref) == "built"

    def has_unbuilt_core_works(self) -> bool:
        """True if any Stage 1-3 prerequisite (early works, roads/pipes, pads) is still unbuilt."""
        return any(
            t.stage in (STAGE_EARLY_WORKS, STAGE_ROADS_PIPES, STAGE_PAD_PREP)
            and t.status != "built"
            for t in self.tasks
        )

    def has_pending_approved(self) -> bool:
        return any(t.approved and t.status != "built" for t in self.tasks)

    def has_unapproved_planned(self) -> bool:
        return any(not t.approved and t.status == "planned" for t in self.tasks)

    def has_unapproved_ref(self, ref: str) -> bool:
        return any(
            t.facility_ref == ref and not t.approved and t.status == "planned"
            for t in self.tasks
        )

    def remove_unapproved_task(
        self,
        *,
        task_id: int | None = None,
        facility_ref: str | None = None,
    ) -> ConstructionTask | None:
        """Remove an unapproved 'planned' task (by id, facility_ref, or last added).

        Never removes already-approved, building, or built tasks.
        """
        idx: int | None = None
        if task_id is not None:
            tid = int(task_id)
            for i, t in enumerate(self.tasks):
                if t.id == tid:
                    if t.approved or t.status != "planned":
                        return None
                    idx = i
                    break
        elif facility_ref:
            ref = str(facility_ref).strip().lower()
            for i in range(len(self.tasks) - 1, -1, -1):
                t = self.tasks[i]
                if t.facility_ref == ref and not t.approved and t.status == "planned":
                    idx = i
                    break
        else:
            for i in range(len(self.tasks) - 1, -1, -1):
                t = self.tasks[i]
                if not t.approved and t.status == "planned":
                    idx = i
                    break
        if idx is None:
            return None
        removed = self.tasks.pop(idx)
        if removed.facility_ref and not any(t.facility_ref == removed.facility_ref for t in self.tasks):
            self.facility_status.pop(removed.facility_ref, None)
        self._rebuild_dependencies()
        return removed

    def building_and_early_works_capex_spent_usd(self) -> float:
        """Progressive CAPEX spent on Stage 1 Early Works and in-progress Stage 2-5 builds.

        Stage 2-4 and Stage 5 tasks are counted here only while ``status == "building"`` so that
        upon completion ``compute_layout_capex`` (for layout-repriced items) or
        ``sim.earthworks_capex_usd`` (for non-repriced Stage 5 expansions) owns the permanent cost
        without ever double-counting.
        """
        total = 0.0
        for t in self.tasks:
            if t.stage == STAGE_EARLY_WORKS:
                total += float(t.capex_spent_usd)
            elif t.stage in (STAGE_ROADS_PIPES, STAGE_PAD_PREP, STAGE_FACILITIES, STAGE_EXPANSION) and t.status == "building":
                total += float(t.capex_spent_usd)
        return total

    def _duration_for(self, kind: str, length_m: float = 0.0, area_m2: float = 0.0) -> float:
        bp_cfg = self.cfg.get("blueprint", {})
        scale = float(bp_cfg.get("duration_scale", 1.0))
        base_h = float(DEFAULT_DURATIONS_H.get(kind, 10.0))
        if kind in ("road", "channel", "water_pipe", "conveyor", "pipeline") and length_m > 0:
            base_h = max(3.0, min(36.0, (length_m / 100.0) * 6.0))
        elif kind in ("dump", "stockpile", "paf_dump", "topsoil", "water_pond") and area_m2 > 0:
            base_h = max(6.0, min(36.0, 6.0 + (area_m2 / 5000.0) * 6.0))
        return max(1800.0, base_h * 3600.0 * scale)

    def add_task(
        self,
        kind: str,
        label: str,
        *,
        target_id: int | None = None,
        geometry: dict[str, Any] | None = None,
        capex_usd: float = 0.0,
        duration_s: float | None = None,
        length_m: float = 0.0,
        area_m2: float = 0.0,
        payload: dict[str, Any] | None = None,
        approved: bool = False,
        stage: int | None = None,
    ) -> ConstructionTask:
        tid = self._next_id
        self._next_id += 1
        st = stage if stage is not None else stage_for_kind(kind)
        ref = facility_key(kind, target_id) if target_id is not None and st != STAGE_EXPANSION else ""
        dur = float(duration_s) if duration_s is not None else self._duration_for(kind, length_m=length_m, area_m2=area_m2)
        task = ConstructionTask(
            id=tid,
            stage=st,
            kind=kind,
            label=label,
            target_id=target_id,
            facility_ref=ref,
            geometry=dict(geometry or {}),
            depends_on=[],
            duration_s=dur,
            elapsed_s=0.0,
            capex_usd=float(capex_usd),
            capex_spent_usd=0.0,
            status="planned",
            approved=bool(approved),
            equipment_label=EQUIPMENT_LABELS.get(kind, "Civil Crew"),
            payload=dict(payload or {}),
        )
        self.tasks.append(task)
        if ref:
            self.facility_status[ref] = "planned"
        self._rebuild_dependencies()
        return task

    def ensure_early_works(self, terrain_nx: int, terrain_ny: int, cell: float, pit_rect: tuple[float, float, float, float] | None = None) -> list[ConstructionTask]:
        """Auto-site Early Works (laydown stockyard, site office trailer, access road) before Stage 2+."""
        if self.early_works is not None:
            return []
        map_w = terrain_nx * cell
        map_h = terrain_ny * cell
        # Site early works cleanly near the south-west approach of the pit (or map SW quadrant)
        if pit_rect is not None:
            px, py, pw, pl = pit_rect
            ox = max(14.0, min(map_w - 76.0, px - 58.0))
            oy = max(14.0, min(map_h - 56.0, max(18.0, py - 42.0)))
            target_pt = [round(px, 1), round(py + pl * 0.5, 1)]
        else:
            ox, oy = 24.0, 24.0
            target_pt = [120.0, 120.0]

        laydown_rect = [round(ox, 1), round(oy, 1), 36.0, 26.0]
        office_rect = [round(ox + 40.0, 1), round(oy + 4.0, 1), 18.0, 12.0]
        access_pts = [
            [round(ox + 36.0, 1), round(oy + 13.0, 1)],
            [round((ox + 36.0 + target_pt[0]) * 0.5, 1), round((oy + 13.0 + target_pt[1]) * 0.5, 1)],
            target_pt,
        ]
        self.early_works = {
            "laydown_rect": laydown_rect,
            "office_rect": office_rect,
            "access_points": access_pts,
            "status": "planned",
        }
        created = [
            self.add_task(
                "early_works_laydown",
                "Early Works: Equipment Laydown & Stockyard",
                geometry={"rect": laydown_rect},
                capex_usd=85000.0,
                stage=STAGE_EARLY_WORKS,
            ),
            self.add_task(
                "early_works_office",
                "Early Works: Construction Trailer & Site Office",
                geometry={"rect": office_rect},
                capex_usd=65000.0,
                stage=STAGE_EARLY_WORKS,
            ),
            self.add_task(
                "early_works_access",
                "Early Works: Initial Site Access Road",
                geometry={"points": access_pts},
                capex_usd=45000.0,
                stage=STAGE_EARLY_WORKS,
            ),
        ]
        # Keep early works at the front of the task list for clear schedule display
        ew_ids = {t.id for t in created}
        self.tasks = [t for t in self.tasks if t.id in ew_ids] + [t for t in self.tasks if t.id not in ew_ids]
        self._rebuild_dependencies()
        return created

    def _rebuild_dependencies(self) -> None:
        """Enforce strict engineering dependency order: Stage 1 -> Stage 2 -> Stage 3 -> Stage 4."""
        by_stage: dict[int, list[int]] = {s: [] for s in (1, 2, 3, 4, 5)}
        for t in self.tasks:
            by_stage.setdefault(t.stage, []).append(t.id)
        for t in self.tasks:
            if t.stage == STAGE_EARLY_WORKS:
                # Access road follows laydown yard
                lay_ids = [x.id for x in self.tasks if x.kind == "early_works_laydown" and x.id != t.id]
                t.depends_on = lay_ids if t.kind == "early_works_access" else []
            elif t.stage == STAGE_ROADS_PIPES:
                t.depends_on = list(by_stage[STAGE_EARLY_WORKS])
            elif t.stage == STAGE_PAD_PREP:
                prev = by_stage[STAGE_ROADS_PIPES] or by_stage[STAGE_EARLY_WORKS]
                t.depends_on = list(prev)
            elif t.stage == STAGE_FACILITIES:
                prev = by_stage[STAGE_PAD_PREP] or by_stage[STAGE_ROADS_PIPES] or by_stage[STAGE_EARLY_WORKS]
                t.depends_on = list(prev)
            elif t.stage == STAGE_EXPANSION:
                # Stage 5 expansions wait on unbuilt Early Works AND any unbuilt Stage 1-4 task
                # for their own target facility (while running concurrently with built operations).
                deps = [x.id for x in self.tasks if x.stage == STAGE_EARLY_WORKS and x.status != "built"]
                tgt_prefix = {
                    "pit_pushback": "pit",
                    "pit_redesign": "pit",
                    "dump_extension": "dump",
                    "dump_lift": "dump",
                    "tsf_raise": "tsf",
                    "plant_expansion": "plant",
                    "road_reroute": "road",
                    "pipe_reroute": "water_pipe",
                }.get(str(t.kind).lower())
                if tgt_prefix and t.target_id is not None:
                    tgt_ref = f"{tgt_prefix}:{t.target_id}"
                    for x in self.tasks:
                        if x.stage < STAGE_EXPANSION and x.status != "built" and x.facility_ref == tgt_ref and x.id not in deps:
                            deps.append(x.id)
                t.depends_on = deps

    def approve_all(self, terrain_nx: int, terrain_ny: int, cell: float, pit_rect: tuple[float, float, float, float] | None = None) -> int:
        """Approve all planned blueprint tasks and auto-insert Early Works for greenfield builds."""
        has_greenfield = any(t.stage in (STAGE_ROADS_PIPES, STAGE_PAD_PREP, STAGE_FACILITIES) and t.status != "built" for t in self.tasks)
        if has_greenfield and self.early_works is None:
            self.ensure_early_works(terrain_nx, terrain_ny, cell, pit_rect=pit_rect)
        count = 0
        for t in self.tasks:
            if not t.approved and t.status != "built":
                t.approved = True
                count += 1
        self._rebuild_dependencies()
        return count

    def ready_tasks(self) -> list[ConstructionTask]:
        """Return approved unbuilt tasks whose dependencies are all built (ordered by stage, id)."""
        status_by_id = {t.id: t.status for t in self.tasks}
        ready: list[ConstructionTask] = []
        for t in self.tasks:
            if not t.approved or t.status == "built":
                continue
            if all(status_by_id.get(dep, "built") == "built" for dep in t.depends_on):
                ready.append(t)
        ready.sort(key=lambda x: (x.stage, x.id))
        return ready

    def step(self, dt_s: float) -> tuple[float, list[ConstructionTask]]:
        """Advance active construction task(s) by ``dt_s`` with exact leftover-time carryover.

        Runs up to 1 active core task (stages 1-4) and 1 concurrent expansion task (stage 5).
        When a task finishes mid-step, leftover seconds carry over immediately to the next ready
        task in that lane so construction schedules are invariant to step size ``dt_s``.
        """
        if dt_s <= 0.0:
            return 0.0, []

        capex_delta = 0.0
        completed: list[ConstructionTask] = []

        def _advance_lane(is_expansion: bool, budget_s: float) -> None:
            nonlocal capex_delta
            rem = float(budget_s)
            guard = 0
            while rem > 1e-6 and guard < 256:
                guard += 1
                ready = [
                    t for t in self.ready_tasks()
                    if (t.stage == STAGE_EXPANSION) == is_expansion
                ]
                if not ready:
                    break
                t = ready[0]
                if t.status == "planned":
                    t.status = "building"
                    if t.facility_ref:
                        self.facility_status[t.facility_ref] = "building"
                prev_frac = t.progress
                need_s = max(0.0, t.duration_s - t.elapsed_s)
                used_s = min(rem, need_s)
                t.elapsed_s = min(t.duration_s, t.elapsed_s + used_s)
                rem -= used_s
                new_frac = 1.0 if t.elapsed_s >= t.duration_s - 1e-6 else t.progress
                delta_usd = max(0.0, (new_frac - prev_frac) * t.capex_usd)
                t.capex_spent_usd += delta_usd
                capex_delta += delta_usd
                if t.elapsed_s >= t.duration_s - 1e-6:
                    t.status = "built"
                    t.elapsed_s = t.duration_s
                    if t.facility_ref:
                        self.facility_status[t.facility_ref] = "built"
                    completed.append(t)

        _advance_lane(False, dt_s)
        _advance_lane(True, dt_s)

        # Update early_works aggregate status
        if self.early_works is not None:
            ew = [t for t in self.tasks if t.stage == STAGE_EARLY_WORKS]
            if ew and all(t.status == "built" for t in ew):
                self.early_works["status"] = "built"
            elif any(t.status in ("building", "built") for t in ew):
                self.early_works["status"] = "building"
            else:
                self.early_works["status"] = "planned"

        if self.tasks and not self.has_unbuilt_core_works():
            self.core_commissioned = True

        return capex_delta, completed

    def snapshot(self) -> dict[str, Any]:
        total = len(self.tasks)
        built = sum(1 for t in self.tasks if t.status == "built")
        building = [t for t in self.tasks if t.status == "building"]
        planned = sum(1 for t in self.tasks if t.status == "planned")
        unapproved = sum(1 for t in self.tasks if not t.approved and t.status == "planned")
        tot_capex = sum(t.capex_usd for t in self.tasks)
        spent_capex = sum(t.capex_spent_usd for t in self.tasks)
        rem_s = sum(max(0.0, t.duration_s - t.elapsed_s) for t in self.tasks if t.status != "built")
        tot_s = sum(t.duration_s for t in self.tasks)
        active_task = building[0] if building else None
        return {
            "mode": bool(self.mode),
            "total_tasks": total,
            "built_tasks": built,
            "planned_tasks": planned,
            "unapproved_tasks": unapproved,
            "active_task": active_task.to_dict() if active_task else None,
            "overall_progress": round(
                (sum(t.elapsed_s for t in self.tasks) / tot_s) if tot_s > 1e-6 else 1.0, 4
            ),
            "total_capex_usd": round(tot_capex, 2),
            "spent_capex_usd": round(spent_capex, 2),
            "remaining_hours": round(rem_s / 3600.0, 1),
            "total_hours": round(tot_s / 3600.0, 1),
            "core_ready": not self.has_unbuilt_core_works(),
            "early_works": dict(self.early_works) if self.early_works else None,
            "facility_status": dict(self.facility_status),
            "plan_a": dict(self.saved_plan_a) if self.saved_plan_a else None,
            "tasks": [t.to_dict() for t in self.tasks],
        }

    def to_save_dict(self) -> dict[str, Any]:
        return {
            "mode": bool(self.mode),
            "next_id": int(self._next_id),
            "core_commissioned": bool(self.core_commissioned),
            "early_works": dict(self.early_works) if self.early_works else None,
            "facility_status": dict(self.facility_status),
            "saved_plan_a": dict(self.saved_plan_a) if self.saved_plan_a else None,
            "tasks": [t.to_dict() for t in self.tasks],
        }

    @classmethod
    def from_save_dict(cls, data: dict[str, Any] | None, cfg: dict | None = None) -> "BlueprintPlan":
        bp = cls(cfg=cfg)
        if not data:
            return bp
        bp.mode = bool(data.get("mode", False))
        bp._next_id = int(data.get("next_id", 1))
        bp.early_works = dict(data["early_works"]) if data.get("early_works") else None
        bp.facility_status = {str(k): str(v) for k, v in (data.get("facility_status") or {}).items()}
        bp.saved_plan_a = dict(data["saved_plan_a"]) if data.get("saved_plan_a") else None
        bp.tasks = [ConstructionTask.from_dict(td) for td in (data.get("tasks") or [])]
        if bp.tasks:
            bp._next_id = max(bp._next_id, max(t.id for t in bp.tasks) + 1)
        bp.core_commissioned = bool(
            data.get("core_commissioned", bool(bp.tasks) and not bp.has_unbuilt_core_works())
        )
        return bp
