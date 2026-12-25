"""Phase 10 + V62 Operational Feedback & Cause -> Effect -> Fix Advisor Engine.

Extracted from ``mine/haulage.py`` (Stage V73 refactor) so alert rules,
thresholds, and structured click-to-focus targets live in one focused module
with zero simulation behavior drift.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from .terrain import EPS
from .water import storm_intensity_mm_day

if TYPE_CHECKING:
    from .haulage import MineSim


def compute_feedback_alerts(sim: "MineSim") -> list[dict]:
    """Return structured Phase 10 Cause -> Effect -> Fix operational feedback alerts."""
    alerts: list[dict] = []

    # -1. Phase 14 Blueprint & Staged Construction status banner
    bp_snap = sim.blueprint.snapshot()
    if bp_snap["unapproved_tasks"] > 0:
        alerts.append({
            "id": "blueprint_awaiting_approval",
            "severity": "info",
            "source": "2D Blueprint Plan",
            "target": "Staged Construction",
            "cause": f"{bp_snap['unapproved_tasks']} planned item(s) staged (Est. CAPEX ${bp_snap['total_capex_usd']:,.0f}, {bp_snap['remaining_hours']:.0f} h)",
            "effect": "Nothing is built until you approve the blueprint and run the simulator",
            "message": f"Blueprint has {bp_snap['unapproved_tasks']} planned item(s) awaiting approval.",
            "fix": "Click 'Approve & Build Mine' in the Blueprint bar to launch staged construction.",
        })
    elif bp_snap["active_task"] is not None:
        at = bp_snap["active_task"]
        alerts.append({
            "id": "blueprint_building_active",
            "severity": "info",
            "source": at["stage_name"],
            "target": at["label"],
            "cause": f"{at['equipment_label']} building ({at['progress'] * 100:.0f}%, {bp_snap['built_tasks']}/{bp_snap['total_tasks']} done)",
            "effect": "CAPEX burns progressively; mining unlocks automatically once Stage 1-3 finish",
            "message": f"Building {at['label']} ({at['progress'] * 100:.0f}%) — {bp_snap['remaining_hours']:.1f} h remaining.",
            "fix": "Watch 3D construction live or advance simulation time to complete build stages.",
        })

    # 0. Phase 13A Active Design Storm Surge Advisory
    if sim.active_storm is not None:
        end_s = float(sim.active_storm["start_s"]) + float(sim.active_storm["duration_s"])
        if float(sim.env.now) < end_s - EPS:
            rem_h = max(0.0, (end_s - float(sim.env.now)) / 3600.0)
            cur_mm_d = storm_intensity_mm_day(sim.active_storm, float(sim.env.now))
            alerts.append({
                "id": "storm_surge_active",
                "severity": "throttle",
                "source": sim.active_storm["label"],
                "target": "Site Water Balance",
                "cause": f"Storm surge active ({cur_mm_d:.0f} mm/day intensity, {rem_h:.1f} h remaining)",
                "effect": "Rapid inflow into Pit Sump, Water Ponds & TSF freeboard",
                "message": f"{sim.active_storm['label']} active ({cur_mm_d:.0f} mm/day, {rem_h:.1f} h left) — monitor TSF freeboard & pond storage!",
                "fix": "Open Water Balance Diagram, verify Pit Dewatering ON, or stage a TSF dam raise / Evap Pond.",
            })

    # 1. Phase 10.2 Pit Sump Flooding & Wall Stability Interlocks
    pit_chk_id = sim.active_pit_id or (next(iter(sim.mine_layout.pits)) if sim.mine_layout.pits else None)
    pit_chk = sim.pit or (sim.mine_layout.pits.get(pit_chk_id) if pit_chk_id is not None else None)
    if pit_chk is not None:
        if sim._update_pit_flood_state(pit_chk):
            depth = sim._pit_water_depth_m(pit_chk)
            flood_lim = sim._feedback_cfg("pit_flood_depth_m", 1.0)
            alerts.append({
                "id": "pit_bench_flooded",
                "severity": "halt",
                "focus": {"type": "pit", "id": int(pit_chk_id or 1)},
                "source": "Pit Sump Water",
                "target": "Pit Excavators",
                "cause": f"Pit sump depth {depth:.2f} m > {flood_lim:.1f} m limit",
                "effect": "Active bench flooded — excavation halted",
                "message": f"Pit sump depth {depth:.2f} m exceeds {flood_lim:.1f} m operating limit — active bench flooded, excavation halted.",
                "fix": "Turn Pit Dewatering ON, add a Water Pond + Pump Station, or build Diversion Channels.",
            })
        gt_hold = sim._pit_wall_stability_hold(pit_chk)
        if gt_hold is not None:
            crit = float(sim.cfg.get("pit_design", {}).get("critical_fos", 1.10))
            alerts.append({
                "id": "pit_wall_fos_hold",
                "severity": "halt",
                "focus": {"type": "pit", "id": int(pit_chk_id or 1)},
                "source": "Pit Wall Geotech",
                "target": "Pit Excavators",
                "cause": f"Wall FoS {gt_hold['wall_fos']:.2f} < {crit:.2f} (ru={gt_hold['pore_pressure_ru']:.2f})",
                "effect": "Slope stability hold — excavation halted",
                "message": (
                    f"Wall FoS {gt_hold['wall_fos']:.2f} < critical {crit:.2f} "
                    f"(pore pressure ru={gt_hold['pore_pressure_ru']:.2f}) — excavation halted for slope safety."
                ),
                "fix": "Enable Pit Dewatering to lower pore pressure or redesign pit with flatter batter / wider berms.",
            })

    # 2. Phase 10.3 TSF Freeboard Safety Interlock
    fb_halt = sim._feedback_cfg("tsf_halt_freeboard_m", 0.5)
    fb_thr = sim._feedback_cfg("tsf_throttle_freeboard_m", 2.0)
    for tid, tsf in sorted(sim.mine_layout.tsfs.items()):
        fb = tsf.freeboard_m
        if fb < fb_halt - EPS:
            alerts.append({
                "id": f"tsf_halt_{tid}",
                "severity": "halt",
                "focus": {"type": "tsf", "id": int(tid)},
                "source": f"TSF {tid}",
                "target": "Processing Plant",
                "cause": f"TSF freeboard {fb:.2f} m < {fb_halt:.1f} m critical limit",
                "effect": "Slurry discharge halted to prevent dam overtopping",
                "message": f"TSF {tid} freeboard critically low ({fb:.2f} m < {fb_halt:.1f} m) — slurry discharge halted to prevent overtopping!",
                "fix": "Pump supernatant water to an Evaporation/Contact Pond or build a second TSF.",
            })
        elif fb < fb_thr - EPS:
            alerts.append({
                "id": f"tsf_throttle_{tid}",
                "severity": "throttle",
                "focus": {"type": "tsf", "id": int(tid)},
                "source": f"TSF {tid}",
                "target": "Processing Plant",
                "cause": f"TSF freeboard {fb:.2f} m < {fb_thr:.1f} m operating limit",
                "effect": "Plant slurry throughput throttled to 50%",
                "message": f"TSF {tid} freeboard low ({fb:.2f} m < {fb_thr:.1f} m) — plant slurry throughput throttled to 50%.",
                "fix": "Add Evaporation/Contact Pond + Pump Station to draw down TSF pond level.",
            })
        if tsf.setpoint_status == "blocked" and tsf.target_freeboard_m is not None:
            alerts.append({
                "id": f"tsf_setpoint_blocked_{tid}",
                "severity": "throttle",
                "focus": {"type": "tsf", "id": int(tid)},
                "source": f"TSF {tid} Setpoint",
                "target": "Water Conveyance",
                "cause": f"TSF {tid} freeboard {fb:.2f} m below target {tsf.target_freeboard_m:.1f} m",
                "effect": "Cannot draw down TSF — no active downstream pipe/pump or receiving storage",
                "message": f"TSF {tid} drawdown setpoint ({tsf.target_freeboard_m:.1f} m FB) blocked: no downstream Water Pipe + Pump or receiving pond capacity.",
                "fix": "Build a Water Pipe + Pump Station from TSF to an Evaporation/Contact Pond, or raise TSF dam.",
            })

    eff_r_fb, eff_e_fb, storm_r_fb = sim.effective_climate_rates()
    has_diversion_fb = any(
        str(ch.get("kind", "")) == "diversion" for ch in sim.mine_layout.channels.values()
    )
    for wpid, wp_pond in sorted(sim.mine_layout.water_ponds.items()):
        if wp_pond.last_overflow_m3_day > 0.5 or (wp_pond.overflow_m3 > 1.0 and wp_pond.fill_pct >= 99.0):
            in_rate = (
                float(sim.last_water_rates.get("rain_m3_day", 0.0))
                + float(sim.last_water_rates.get("runoff_m3_day", 0.0))
                + float(sim.last_water_rates.get("gw_m3_day", 0.0))
            )
            ev_rate = float(sim.last_water_rates.get("evap_m3_day", 0.0))
            storm_tag = f" + {storm_r_fb:.0f} mm/d storm" if storm_r_fb > 0.1 else ""
            driver = (
                f"inflows ({in_rate:,.0f} m³/d rain/runoff/GW{storm_tag}) > evap ({ev_rate:,.0f} m³/d)"
                if in_rate > ev_rate + 1.0
                else f"rain {eff_r_fb:.1f} vs evap {eff_e_fb:.1f} mm/d{storm_tag}"
            )
            target_lbl = "Pit Sump / Overflow" if sim.zero_discharge else "River Discharge"
            effect_lbl = (
                "Spilling excess water back into Pit Sump / downstream storage (zero-discharge)"
                if sim.zero_discharge
                else "Discharging excess contact water off-site to river"
            )
            fix_lbl = (
                "Build a Diversion Channel (cuts site runoff 50%), add an Evaporation Pond (1.35x evap), or pump water to TSF."
                if not has_diversion_fb
                else "Add an Evaporation Pond (1.35x evap) + Water Pipe/Pump, or expand pond storage."
            )
            sev = "halt" if (not sim.zero_discharge or sim.water.overflow_to_pit_m3 > 1.0) else "throttle"
            alerts.append({
                "id": f"pond_overflow_{wpid}",
                "severity": sev,
                "focus": {"type": "water_pond", "id": int(wpid)},
                "source": f"{wp_pond.label} {wpid}",
                "target": target_lbl,
                "cause": (
                    f"{wp_pond.label} {wpid} overflowing ({wp_pond.overflow_m3:,.0f} m³ total, "
                    f"+{wp_pond.last_overflow_m3_day:,.0f} m³/d) — {driver}"
                ),
                "effect": effect_lbl,
                "message": (
                    f"{wp_pond.label} {wpid} overflowed ({wp_pond.overflow_m3:,.0f} m³): {driver}."
                ),
                "fix": fix_lbl,
            })
        elif wp_pond.fill_pct >= 85.0:
            alerts.append({
                "id": f"pond_high_{wpid}",
                "severity": "throttle",
                "focus": {"type": "water_pond", "id": int(wpid)},
                "source": f"{wp_pond.label} {wpid}",
                "target": "Site Water Balance",
                "cause": f"{wp_pond.label} {wpid} at {wp_pond.fill_pct:.0f}% capacity ({wp_pond.freeboard_m:.2f} m freeboard left)",
                "effect": "Approaching spill crest — heavy rain or pit dewatering will cause overflow",
                "message": (
                    f"{wp_pond.label} {wpid} is {wp_pond.fill_pct:.0f}% full "
                    f"({wp_pond.freeboard_m:.2f} m freeboard left)."
                ),
                "fix": (
                    "Build a Diversion Channel (−50% site runoff) or add an Evaporation Pond (1.35x evap) + Pump."
                    if not has_diversion_fb
                    else "Add an Evaporation Pond (1.35x evap) or connect a Water Pipe + Pump Station."
                ),
            })
        if wp_pond.setpoint_status == "blocked" and wp_pond.target_depth_m is not None:
            alerts.append({
                "id": f"pond_setpoint_blocked_{wpid}",
                "severity": "throttle",
                "focus": {"type": "water_pond", "id": int(wpid)},
                "source": f"{wp_pond.label} {wpid}",
                "target": "Water Conveyance",
                "cause": f"Pond depth {wp_pond.water_depth_m:.2f} m > target {wp_pond.target_depth_m:.2f} m",
                "effect": "Drawdown blocked — no active outgoing pipe/pump or downstream space",
                "message": f"{wp_pond.label} {wpid} cannot pump down to {wp_pond.target_depth_m:.2f} m (no outgoing pipe/pump or receiving capacity).",
                "fix": "Connect an outgoing Water Pipe + Pump Station to another Pond/TSF, or disable Zero-Discharge.",
            })

    # 3. Phase 10.1 Dump & Ore Stockpile Capacity Backpressure (with clean hysteresis)
    thr = sim._feedback_cfg("stockpile_throttle_pct", 0.80)
    resume_pct = max(0.80, min(0.995, sim._feedback_cfg("stockpile_resume_pct", 0.96)))
    has_upstream_hold = any(a["severity"] == "halt" for a in alerts)
    for did, d in sorted(sim.mine_layout.dumps.items()):
        if d.kind == "topsoil":
            continue
        halted = sim._pad_is_halted(did, d)
        st = "full" if halted else d.capacity_state(thr)
        raw_pct = min(100.0, d.fill_pct * 100.0)
        disp_pct = min(99.5, raw_pct) if st == "high" else raw_pct
        label = (
            f"Ore Stockpile {did}" if d.kind == "ore"
            else (f"PAF Dump {did}" if d.waste_class == "paf" else f"Waste Dump {did}")
        )
        if st == "full":
            has_upstream_hold = True
            alerts.append({
                "id": f"dump_full_{did}",
                "severity": "halt",
                "focus": {"type": "dump", "id": int(did)},
                "source": label,
                "target": "Pit Excavators",
                "cause": f"{label} full ({raw_pct:.1f}%, {d.placed_tonnes:,.0f} t)",
                "effect": f"Excavation held until reclaimed below {resume_pct * 100:.0f}%",
                "message": (
                    f"{label} full ({raw_pct:.1f}%, {d.placed_tonnes:,.0f} t) — "
                    f"excavation held until reclaimed below {resume_pct * 100:.0f}%."
                ),
                "fix": "Expand Processing Plant throughput or build another pad & haul road."
                if d.kind == "ore" else "Build an additional dump pad & haul road.",
            })
        elif st == "high":
            alerts.append({
                "id": f"dump_high_{did}",
                "severity": "throttle",
                "focus": {"type": "dump", "id": int(did)},
                "source": label,
                "target": "Pit Excavators" if d.kind == "ore" else "Haulage",
                "cause": f"{label} at {disp_pct:.1f}% capacity",
                "effect": "Pit excavators throttled to 50% loading speed" if d.kind == "ore" else "Approaching engineered lift limit",
                "message": (
                    f"{label} at {disp_pct:.1f}% capacity — throttling pit excavators to 50% loading speed."
                    if d.kind == "ore"
                    else f"{label} at {disp_pct:.1f}% capacity — approaching engineered lift limit."
                ),
                "fix": "Expand Plant (+2k t/d) or add a second Ore Stockpile."
                if d.kind == "ore" else "Plan an additional waste dump pad.",
            })

    # 4. Phase 10.4 Gold / Copper / Iron Ore-Domain Metallurgy & Mill Starvation Feedback
    low_feed_h = max(0.5, sim._feedback_cfg("mill_low_feed_hours", 4.0))
    iron_spec = sim._feedback_cfg("iron_spec_fe_pct", 52.0)
    for pid, pl in sorted(sim.mine_layout.plants.items()):
        pl_name = f"{pl.route_spec['label']} {pid}"
        if pl.last_mismatch_kind == "gold_sulfide_on_heap":
            alerts.append({
                "id": f"met_mismatch_{pid}",
                "severity": "throttle",
                "focus": {"type": "plant", "id": int(pid)},
                "source": "Ore Domain (Sulfide)",
                "target": pl_name,
                "cause": f"Refractory sulfide ore ({pl.last_mismatch_pct:.0f}%) fed to Oxide Heap Leach",
                "effect": f"Recovery collapsed to {pl.last_eff_recovery * 100:.0f}% — losing metal revenue",
                "message": f"Refractory sulfide ore ({pl.last_mismatch_pct:.0f}%) on Heap Leach collapsed recovery to {pl.last_eff_recovery * 100:.0f}%.",
                "fix": "Build a CIL/CIP Gold Mill for sulfide ore or raise cutoff above sulfide benches.",
            })
        elif pl.last_mismatch_kind == "copper_oxide_on_flotation":
            alerts.append({
                "id": f"met_mismatch_{pid}",
                "severity": "throttle",
                "focus": {"type": "plant", "id": int(pid)},
                "source": "Ore Domain (Oxide)",
                "target": pl_name,
                "cause": f"Oxidized ore ({pl.last_mismatch_pct:.0f}%) fed to Sulfide Flotation",
                "effect": f"Copper recovery dropped to {pl.last_eff_recovery * 100:.0f}% — losing Cu revenue",
                "message": f"Oxidized ore ({pl.last_mismatch_pct:.0f}%) in Flotation dropped Cu recovery to {pl.last_eff_recovery * 100:.0f}%.",
                "fix": "Process oxide cap via Heap Leach or mine deeper fresh sulfide benches.",
            })
        elif pl.last_mismatch_kind == "iron_low_grade_dilution":
            alerts.append({
                "id": f"met_mismatch_{pid}",
                "severity": "throttle",
                "focus": {"type": "plant", "id": int(pid)},
                "source": "Ore Grade (Fe)",
                "target": pl_name,
                "cause": f"Diluted iron feed ({pl.last_fe_grade_pct:.1f}% Fe < {iron_spec:.0f}% spec)",
                "effect": f"Higher tailings reject & -${pl.iron_revenue_penalty_usd:,.0f} Fe price penalty",
                "message": f"Sub-spec iron feed ({pl.last_fe_grade_pct:.1f}% Fe < {iron_spec:.0f}%) raised tailings reject and cut Fe revenue.",
                "fix": "Raise ore cutoff grade or tighten pit ore/waste selectivity.",
            })
        if pl.state == "needs_conveyor":
            alerts.append({
                "id": f"plant_needs_conveyor_{pid}",
                "severity": "halt",
                "focus": {"type": "plant", "id": int(pid)},
                "source": "Ore Conveyor Link",
                "target": pl_name,
                "cause": f"{pl_name} has no built Ore Conveyor from an Ore Stockpile",
                "effect": "Plant halted — ore cannot reach primary crusher",
                "message": f"{pl_name} waiting on Ore Conveyor link from Ore Stockpile.",
                "fix": "Draw an Ore Conveyor from an Ore Stockpile to the Plant.",
            })
        elif pl.state == "needs_pipeline":
            alerts.append({
                "id": f"plant_needs_pipeline_{pid}",
                "severity": "halt",
                "focus": {"type": "plant", "id": int(pid)},
                "source": "Slurry Pipeline Link",
                "target": pl_name,
                "cause": f"{pl_name} has no built Slurry Pipeline to a TSF",
                "effect": "Plant halted — tailings slurry cannot discharge safely",
                "message": f"{pl_name} waiting on Slurry Pipeline link to TSF.",
                "fix": "Draw a Slurry Pipeline from the Plant to a Tailings Facility (TSF).",
            })
        elif pl.state == "starved" and (sim.ore_dumped_t > EPS or sim.ore_processed_t > EPS):
            alerts.append({
                "id": f"mill_starved_{pid}",
                "severity": "halt",
                "focus": {"type": "plant", "id": int(pid)},
                "source": "ROM Stockpile",
                "target": pl_name,
                "cause": "ROM ore stockpile empty (0.0 h feed buffer)",
                "effect": "Processing plant starved — zero metal revenue while G&A continues",
                "message": f"{pl_name} starved — ROM stockpile depleted (0.0 h buffer).",
                "fix": "Add haul trucks/excavator, blast ore bench, or lower cutoff grade.",
            })
        elif pl.low_feed:
            alerts.append({
                "id": f"mill_low_feed_{pid}",
                "severity": "throttle",
                "focus": {"type": "plant", "id": int(pid)},
                "source": "ROM Stockpile",
                "target": pl_name,
                "cause": f"ROM buffer critically low ({pl.rom_buffer_hours:.1f} h < {low_feed_h:.0f} h)",
                "effect": "Mill turndown to 75% to avoid circuit crash",
                "message": f"{pl_name} in low-feed turndown (75%): ROM buffer {pl.rom_buffer_hours:.1f} h < {low_feed_h:.0f} h.",
                "fix": "Increase pit ore delivery (add trucks/excavator) or lower cutoff grade.",
            })

    # 5. Phase 10.5 Haulage & Dump-Crest Congestion + Live Fleet Advisor
    if sim.loads_dumped >= 6 and sim.env.now >= 1800.0 and not has_upstream_hold:
        avg_dump_q_s = sim.dump_queue_s / max(1, sim.loads_dumped)
        if avg_dump_q_s >= 60.0:
            alerts.append({
                "id": "dump_crest_congestion",
                "severity": "throttle",
                "focus": {"type": "dump", "id": int(sim.active_dump_id or 1)},
                "source": "Dump Crest Bays",
                "target": "Haul Fleet",
                "cause": f"Tipping bays congested ({avg_dump_q_s / 60.0:.1f} min/load wait)",
                "effect": "Trucks queueing at dump crest — lower haul productivity",
                "message": f"Dump crest tipping bays congested ({avg_dump_q_s / 60.0:.1f} min/load wait).",
                "fix": "Build an additional dump/stockpile pad or widen crest access.",
            })

        total_q_s = sum(t.queue_time_s for t in sim.trucks)
        avg_q_s = total_q_s / max(1, sim.loads_dumped)
        n_active_tr = max(1, len([t for t in sim.trucks if not t.retire]))
        avg_cycle_s = (sim.env.now * n_active_tr) / max(1, sim.loads_dumped)
        q_share = avg_q_s / max(avg_cycle_s, 1.0)
        q_warn = sim._feedback_cfg("fleet_queue_warn_pct", 0.25)
        idle_warn = sim._feedback_cfg("fleet_idle_warn_pct", 0.35)
        total_busy_s = sum(float(sl.get("busy_s", 0.0)) for sl in sim._excavator_slots)
        util = total_busy_s / max(sim.env.now * max(1, len(sim._excavator_slots)), 1.0)
        if q_share >= q_warn and avg_q_s >= 180.0:
            alerts.append({
                "id": "fleet_overtrucked",
                "severity": "info",
                "focus": {"type": "pit", "id": int(sim.active_pit_id or 1)},
                "source": "Pit Loading Bays",
                "target": "Haul Fleet",
                "cause": f"Trucks queueing {avg_q_s / 60.0:.1f} min/load ({q_share * 100:.0f}% of cycle)",
                "effect": "Over-trucked fleet idling behind excavator",
                "message": f"Fleet Advisor: trucks waiting {avg_q_s / 60.0:.1f} min/load ({q_share * 100:.0f}% of cycle).",
                "fix": "Buy an additional Excavator (+$2.5M) or upgrade Bucket (+$0.6M).",
            })
        elif util < (1.0 - idle_warn) and sim.pit is not None and not sim.pit.complete:
            idle_pct = max(0.0, (1.0 - util) * 100.0)
            alerts.append({
                "id": "fleet_undertrucked",
                "severity": "info",
                "focus": {"type": "pit", "id": int(sim.active_pit_id or 1)},
                "source": "Haul Fleet",
                "target": "Pit Excavators",
                "cause": f"Excavators idle {idle_pct:.0f}% waiting for trucks",
                "effect": "Under-utilized pit loading capacity",
                "message": f"Fleet Advisor: excavators idle {idle_pct:.0f}% waiting for haul trucks.",
                "fix": "Buy additional Haul Trucks (+$1.2M) to match excavator capacity.",
            })
    return alerts
