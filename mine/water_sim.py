"""Stage V92: Water balance stepping, closure check, and GoldSim-style water network schematic builder.

Extracted from ``mine/haulage.py`` to keep ``MineSim`` modular while preserving bit-exact 0.0 m3 closure.
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

from .terrain import EPS
from .water import CLIMATE_PROFILES

if TYPE_CHECKING:
    from .haulage import MineSim


def advance_water(sim: MineSim, dt: float) -> None:
    if dt <= EPS:
        return
    built_tsfs = [
        (tid, tsf) for tid, tsf in sorted(sim.mine_layout.tsfs.items())
        if sim.blueprint.is_built(f"tsf:{tid}")
    ]
    built_ponds = [
        (wpid, wp) for wpid, wp in sorted(sim.mine_layout.water_ponds.items())
        if sim.blueprint.is_built(f"pond:{wpid}")
    ]
    built_dumps = [
        (did, d) for did, d in sorted(sim.mine_layout.dumps.items())
        if sim.blueprint.is_built(f"dump:{did}")
    ]
    built_plants = [
        (pid_pl, pl) for pid_pl, pl in sorted(sim.mine_layout.plants.items())
        if sim.blueprint.is_built(f"plant:{pid_pl}")
    ]
    built_channels = [
        (cid, ch) for cid, ch in sorted(sim.mine_layout.channels.items())
        if sim.blueprint.is_built(f"channel:{cid}")
    ]
    built_pipes = [
        (pipe_id, wp) for pipe_id, wp in sorted(sim.mine_layout.water_pipes.items())
        if sim.blueprint.is_built(f"water_pipe:{pipe_id}")
    ]
    built_pumps = [
        pm for pmid, pm in sorted(sim.mine_layout.pumps.items())
        if sim.blueprint.is_built(f"pump:{pmid}")
    ]
    has_tsf = bool(built_tsfs)
    has_ponds = bool(built_ponds)
    has_dumps = bool(built_dumps)
    has_plants = bool(built_plants)
    all_pits = [
        p for pid, p in sorted(sim.mine_layout.pits.items())
        if sim.blueprint.is_built(f"pit:{pid}")
    ]
    excavated_pits = [p for p in all_pits if p.removed_bank_m3 > EPS]
    has_paf = (sim.water.paf_waste_unsegregated_t + sim.water.paf_waste_segregated_t) > EPS
    has_active_roads = bool(sim.active_trucks > 0 and sim.mine_layout.roads.roads)
    if not (has_tsf or has_ponds or has_dumps or has_plants or excavated_pits or has_paf or has_active_roads):
        return

    dt_days = dt / 86400.0
    t1_s = float(sim.env.now)
    t0_s = max(0.0, t1_s - dt)
    eff_rain_mm_day, eff_evap_mm_day, storm_mm_day = sim.effective_climate_rates(t0_s, t1_s)
    rain_m = (eff_rain_mm_day / 1000.0) * dt_days
    evap_m = (eff_evap_mm_day / 1000.0) * dt_days

    w_rain0 = sim.water.rainfall_m3
    w_evap0 = sim.water.evaporation_m3
    w_gw0 = sim.water.groundwater_m3
    w_runoff0 = sim.water.runoff_in_m3
    w_div0 = sim.water.diverted_runoff_m3
    w_seep0 = sim.water.seepage_m3
    w_dewater0 = sim.water.dewater_to_tsf_m3
    w_pump0 = sim.water.pump_transfer_m3
    w_river0 = sim.water.river_discharge_m3
    w_dust0 = sim.water.dust_suppression_m3

    for ch in sim.mine_layout.channels.values():
        ch["last_flow_m3_day"] = 0.0
    for wp in sim.mine_layout.water_pipes.values():
        wp["last_flow_m3_day"] = 0.0
    for pm in sim.mine_layout.pumps.values():
        pm["last_flow_m3_day"] = 0.0

    # 1. Direct rainfall, evaporation & seepage on TSFs
    for _, tsf in built_tsfs:
        rain = rain_m * tsf.area_m2
        tsf.pond_volume_m3 += rain
        tsf.flux["rain_in_m3"] += rain
        sim.water.rainfall_m3 += rain

        eff_evap_area = tsf.effective_evap_area_m2(
            sim.tsf_beach_evap_factor,
            sim.tsf_full_pool_depth_m,
        )
        evap = min(tsf.pond_volume_m3, evap_m * eff_evap_area)
        tsf.pond_volume_m3 -= evap
        tsf.flux["evap_out_m3"] += evap
        sim.water.evaporation_m3 += evap

        seep = min(tsf.pond_volume_m3, sim.tsf_seepage_m3_day * dt_days)
        tsf.pond_volume_m3 -= seep
        tsf.flux["seepage_out_m3"] += seep
        sim.water.seepage_m3 += seep

    # 2. Direct rainfall, evaporation & seepage on Water Management Ponds
    for _, wp in built_ponds:
        wp.last_overflow_m3_day = 0.0
        rain = rain_m * wp.area_m2
        wp.volume_m3 += rain
        sim.water.rainfall_m3 += rain

        evap = min(wp.volume_m3, evap_m * wp.area_m2 * float(wp.spec["evap_factor"]))
        wp.volume_m3 -= evap
        sim.water.evaporation_m3 += evap

        seep_rate = float(wp.spec.get("seepage_m3_day", 0.0))
        if seep_rate > EPS:
            seep = min(wp.volume_m3, seep_rate * dt_days)
            wp.volume_m3 -= seep
            sim.water.seepage_m3 += seep

    # 3. Direct rainfall, groundwater inflow & pit-lake evaporation on Pits
    for pit in excavated_pits:
        pit_area = float(pit.cells.size * sim.terrain.cell_area)
        pit_depth = max(0.0, float(pit.surface.mean()) - pit.floor_elevation())
        gw = sim.pit_inflow_m3_day_per_m * pit_depth * dt_days
        sim.water.pit_water_m3 += gw
        sim.water.groundwater_m3 += gw

        rain_p = rain_m * pit_area
        sim.water.pit_water_m3 += rain_p
        sim.water.rainfall_m3 += rain_p

        evap_p = min(sim.water.pit_water_m3, evap_m * pit_area)
        sim.water.pit_water_m3 -= evap_p
        sim.water.evaporation_m3 += evap_p

    # 4. Zero-discharge surface runoff from dumps, stockpiles, topsoil piles & plant pads
    has_diversion = any(ch.get("kind") == "diversion" for _, ch in built_channels)
    div_frac = sim.diversion_reduction if has_diversion else 0.0
    if rain_m > EPS and (has_dumps or has_plants):
        pad_sources: list[tuple[str, float, float]] = []
        for did, d in built_dumps:
            area = float(d.rect[2] * d.rect[3])
            c_r = sim.runoff_coeff_topsoil if d.kind == "topsoil" else sim.runoff_coeff_pad
            pad_sources.append((f"dump:{did}", area, c_r))
        for pid_pl, pl in built_plants:
            area = float(pl.rect[2] * pl.rect[3])
            pad_sources.append((f"plant:{pid_pl}", area, sim.runoff_coeff_pad))

        drainage_chans = [
            ch for _, ch in built_channels
            if ch.get("kind") == "drainage"
        ]
        for src_key, area, c_r in pad_sources:
            gross = rain_m * area * c_r
            if gross <= EPS:
                continue
            diverted = gross * div_frac
            net = gross - diverted
            sim.water.diverted_runoff_m3 += diverted
            sim.water.runoff_in_m3 += net

            rem = net
            for ch in drainage_chans:
                if ch.get("source") == src_key and ch.get("dest"):
                    cap_rem = max(0.0, float(ch["capacity_m3_day"]) * dt_days - float(ch["last_flow_m3_day"]) * dt_days)
                    spare = sim._water_node_spare(ch["dest"])
                    flow = min(rem, cap_rem, spare)
                    if flow > EPS:
                        dk, did_s = ch["dest"].split(":", 1)
                        did_i = int(did_s)
                        if dk == "pond" and did_i in sim.mine_layout.water_ponds:
                            sim.mine_layout.water_ponds[did_i].volume_m3 += flow
                        elif dk == "tsf" and did_i in sim.mine_layout.tsfs:
                            sim.mine_layout.tsfs[did_i].pond_volume_m3 += flow
                            sim.mine_layout.tsfs[did_i].flux["runoff_in_m3"] += flow
                        else:
                            sim.water.pit_water_m3 += flow
                        sim.water.channel_flow_m3 += flow
                        ch["last_flow_m3_day"] = round(float(ch["last_flow_m3_day"]) + flow / dt_days, 1)
                        rem -= flow
                    if rem <= EPS:
                        break
            if rem > EPS:
                sim._deposit_to_pond_or_pit(
                    rem, preferred_kinds=("contact_pond", "sediment_pond"), dt_days=dt_days,
                )

    # 5. Active gravity Drainage Channels between storage nodes (pond/tsf -> pond/tsf)
    for _, ch in built_channels:
        if ch.get("kind") != "drainage":
            continue
        src, dst = ch.get("source"), ch.get("dest")
        if not src or not dst or not src.startswith(("pond:", "tsf:")):
            continue
        avail = sim._water_node_avail(src)
        if avail <= EPS:
            continue
        cap = float(ch.get("capacity_m3_day", sim.default_channel_m3_day)) * dt_days
        moved = sim._water_node_transfer(src, dst, min(avail * 0.5, cap))
        if moved > EPS:
            sim.water.channel_flow_m3 += moved
            ch["last_flow_m3_day"] = round(float(ch["last_flow_m3_day"]) + moved / dt_days, 1)

    # 6. Pressurized Water Pipes & Pump Stations (respects Phase 11.1 operator water-level setpoints!)
    pumped_from_node: dict[str, float] = {}
    for pipe_id, wp in built_pipes:
        src, dst = wp.get("source"), wp.get("dest")
        if not src or not dst:
            continue
        attached_pumps = [
            pm for pm in built_pumps
            if pm.get("active", True) and (pm.get("pipe_id") == pipe_id or (src and pm.get("node") == src))
        ]
        if attached_pumps:
            rate_m3_day = sum(float(pm.get("capacity_m3_day", sim.default_pump_m3_day)) for pm in attached_pumps)
        elif src.startswith("pit:"):
            rate_m3_day = sim.dewatering_capacity_m3_day if sim.dewatering_on else 0.0
        else:
            rate_m3_day = float(wp.get("capacity_m3_day", sim.default_pump_m3_day)) * 0.35
        if rate_m3_day <= EPS:
            continue
        want_move = rate_m3_day * dt_days
        sk, sid_s = src.split(":", 1) if ":" in src else ("", "")
        sid_i = int(sid_s) if sid_s.isdigit() else -1
        if sk == "pond" and sid_i in sim.mine_layout.water_ponds:
            src_p = sim.mine_layout.water_ponds[sid_i]
            if src_p.target_depth_m is not None:
                excess = max(0.0, (src_p.water_depth_m - src_p.target_depth_m) * src_p.area_m2)
                want_move = min(want_move, excess)
        elif sk == "tsf" and sid_i in sim.mine_layout.tsfs:
            src_t = sim.mine_layout.tsfs[sid_i]
            if src_t.target_freeboard_m is not None:
                excess = max(0.0, min(src_t.pond_volume_m3, (src_t.target_freeboard_m - src_t.freeboard_m) * src_t.area_m2))
                want_move = min(want_move, excess)
        if want_move <= EPS:
            continue
        moved = sim._water_node_transfer(src, dst, want_move)
        if moved > EPS:
            sim.water.pump_transfer_m3 += moved
            pumped_from_node[src] = pumped_from_node.get(src, 0.0) + moved
            flow_day = moved / dt_days
            wp["last_flow_m3_day"] = round(flow_day, 1)
            if attached_pumps:
                per_p = flow_day / len(attached_pumps)
                for pm in attached_pumps:
                    pm["last_flow_m3_day"] = round(float(pm["last_flow_m3_day"]) + per_p, 1)

    # 6b. Phase 11.1 Active Water-Level Setpoint Status & Permitted Discharge Drawdown
    for pid_wp, wp_pond in built_ponds:
        if wp_pond.target_depth_m is None:
            wp_pond.setpoint_status = "none"
            continue
        key = f"pond:{pid_wp}"
        excess = max(0.0, (wp_pond.water_depth_m - wp_pond.target_depth_m) * wp_pond.area_m2)
        moved_out = pumped_from_node.get(key, 0.0)
        if excess > EPS and not sim.zero_discharge:
            p_pumps = [pm for pm in built_pumps if pm.get("active", True) and pm.get("node") == key]
            if p_pumps:
                cap_m3 = sum(float(pm.get("capacity_m3_day", sim.default_pump_m3_day)) for pm in p_pumps) * dt_days
                dis = min(excess, cap_m3)
                if dis > EPS:
                    wp_pond.volume_m3 -= dis
                    sim.water.river_discharge_m3 += dis
                    moved_out += dis
                    excess -= dis
                    per_p = (dis / dt_days) / len(p_pumps)
                    for pm in p_pumps:
                        pm["last_flow_m3_day"] = round(float(pm["last_flow_m3_day"]) + per_p, 1)
        if excess <= 1.0:
            wp_pond.setpoint_status = "holding"
        elif moved_out > EPS:
            wp_pond.setpoint_status = "pumping"
        else:
            wp_pond.setpoint_status = "blocked"

    for tid, tsf in built_tsfs:
        if tsf.target_freeboard_m is None:
            tsf.setpoint_status = "none"
            continue
        key = f"tsf:{tid}"
        excess = max(0.0, min(tsf.pond_volume_m3, (tsf.target_freeboard_m - tsf.freeboard_m) * tsf.area_m2))
        moved_out = pumped_from_node.get(key, 0.0)
        if excess > EPS and not sim.zero_discharge:
            t_pumps = [pm for pm in built_pumps if pm.get("active", True) and pm.get("node") == key]
            if t_pumps:
                cap_m3 = sum(float(pm.get("capacity_m3_day", sim.default_pump_m3_day)) for pm in t_pumps) * dt_days
                dis = min(excess, cap_m3)
                if dis > EPS:
                    tsf.pond_volume_m3 -= dis
                    tsf.flux["discharge_out_m3"] += dis
                    sim.water.river_discharge_m3 += dis
                    moved_out += dis
                    excess -= dis
                    per_p = (dis / dt_days) / len(t_pumps)
                    for pm in t_pumps:
                        pm["last_flow_m3_day"] = round(float(pm["last_flow_m3_day"]) + per_p, 1)
        if excess <= 1.0:
            tsf.setpoint_status = "holding"
        elif moved_out > EPS:
            tsf.setpoint_status = "pumping"
        else:
            tsf.setpoint_status = "blocked"

    # 6c. Phase 11.3 Staged TSF Embankment Raise Construction
    for _, tsf in built_tsfs:
        tsf.advance_embankment_raise(dt)

    # 7. Automatic pit sump dewatering (when dewatering is ON)
    if sim.dewatering_on and sim.water.pit_water_m3 > EPS:
        pit_pumps = [
            pm for pm in built_pumps
            if pm.get("active", True) and str(pm.get("node") or "").startswith("pit:")
        ]
        extra_cap = sum(float(pm.get("capacity_m3_day", 0.0)) for pm in pit_pumps)
        pump_cap = (sim.dewatering_capacity_m3_day + extra_cap) * dt_days
        want = min(sim.water.pit_water_m3, pump_cap)
        if want > EPS:
            rem = want
            for kind in ("evap_pond", "contact_pond", "sediment_pond"):
                for _, wp_pond in built_ponds:
                    if wp_pond.kind != kind:
                        continue
                    spare = max(0.0, wp_pond.usable_capacity_m3 - wp_pond.volume_m3)
                    take = min(rem, spare)
                    if take > EPS:
                        sim.water.pit_water_m3 -= take
                        wp_pond.volume_m3 += take
                        sim.water.pump_transfer_m3 += take
                        rem -= take
                    if rem <= EPS:
                        break
                if rem <= EPS:
                    break
            if rem > EPS:
                tsf = built_tsfs[0][1] if built_tsfs else None
                if tsf is not None:
                    spare_tsf = max(0.0, tsf.max_pond_volume_m3 - tsf.pond_volume_m3)
                    take = min(rem, spare_tsf) if sim.zero_discharge else rem
                    if take > EPS:
                        sim.water.pit_water_m3 -= take
                        tsf.pond_volume_m3 += take
                        tsf.flux["dewater_in_m3"] += take
                        sim.water.dewater_to_tsf_m3 += take
                        rem -= take
                elif not sim.zero_discharge:
                    sim.water.pit_water_m3 -= rem
                    sim.water.river_discharge_m3 += rem
                    rem = 0.0

    # 8. Freeboard enforcement on Water Ponds and TSFs
    for pid_wp, wp_pond in built_ponds:
        excess = wp_pond.volume_m3 - wp_pond.usable_capacity_m3
        if excess > EPS:
            wp_pond.volume_m3 -= excess
            wp_pond.overflow_m3 += excess
            if dt_days > EPS:
                wp_pond.last_overflow_m3_day += excess / dt_days
            if sim.zero_discharge:
                sim._deposit_to_pond_or_pit(
                    excess,
                    preferred_kinds=("evap_pond", "contact_pond", "sediment_pond"),
                    exclude_pond_id=pid_wp,
                    allow_tsf=True,
                )
            else:
                sim.water.river_discharge_m3 += excess

    for _, tsf in built_tsfs:
        excess = tsf.pond_volume_m3 - tsf.max_pond_volume_m3
        if excess > EPS:
            tsf.pond_volume_m3 -= excess
            if sim.zero_discharge:
                tsf.flux["overflow_out_m3"] += excess
                sim._deposit_to_pond_or_pit(
                    excess,
                    preferred_kinds=("evap_pond", "contact_pond", "sediment_pond"),
                    allow_tsf=False,
                )
            else:
                tsf.flux["discharge_out_m3"] += excess
                sim.water.river_discharge_m3 += excess

    # 8b. V107: WT1 Haul-Road Dust-Suppression Water Cart Drawdown (suspended during heavy rain >= 10 mm/day)
    dust_rate_per_km = float(getattr(sim, "dust_suppression_m3_per_km_day", 0.0))
    if has_active_roads and dust_rate_per_km > EPS and eff_rain_mm_day < 10.0 - EPS:
        rn = sim.mine_layout.roads
        road_len_m = 0.0
        for rid, nids in rn.roads.items():
            if not sim.blueprint.is_built(f"road:{rid}"):
                continue
            for a_id, b_id in zip(nids, nids[1:]):
                if a_id in rn.nodes and b_id in rn.nodes:
                    ax, ay = rn.nodes[a_id]
                    bx, by = rn.nodes[b_id]
                    road_len_m += math.hypot(bx - ax, by - ay)
        if road_len_m > EPS:
            want_dust = (road_len_m / 1000.0) * dust_rate_per_km * dt_days
            rem_dust = want_dust
            # Draw from Contact / Sediment / Evap ponds first (site contact-water reuse)
            for kind in ("contact_pond", "sediment_pond", "evap_pond"):
                for _, wp_pond in built_ponds:
                    if wp_pond.kind != kind:
                        continue
                    take = min(rem_dust, max(0.0, wp_pond.volume_m3))
                    if take > EPS:
                        wp_pond.volume_m3 -= take
                        rem_dust -= take
                    if rem_dust <= EPS:
                        break
                if rem_dust <= EPS:
                    break
            # Next draw from Pit Sump water
            if rem_dust > EPS and sim.water.pit_water_m3 > EPS:
                take = min(rem_dust, sim.water.pit_water_m3)
                sim.water.pit_water_m3 -= take
                rem_dust -= take
            # Next draw from TSF supernatant pond
            if rem_dust > EPS:
                for _, tsf in built_tsfs:
                    take = min(rem_dust, max(0.0, tsf.pond_volume_m3))
                    if take > EPS:
                        tsf.pond_volume_m3 -= take
                        tsf.flux["transfer_out_m3"] += take
                        rem_dust -= take
                    if rem_dust <= EPS:
                        break
            # Any remaining shortfall comes from Fresh Make-up water
            if rem_dust > EPS:
                sim.water.makeup_m3 += rem_dust
                rem_dust = 0.0
            # Road dust-suppression spray evaporates directly into the atmosphere
            sim.water.evaporation_m3 += want_dust
            sim.water.dust_suppression_m3 += want_dust

    # 9. Acid Rock Drainage (ARD) generation from exposed PAF waste & lime neutralization
    if has_paf:
        rain_factor = max(0.1, eff_rain_mm_day / 2.5)
        unseg_acid = sim.water.paf_waste_unsegregated_t * sim.ard_rate_kg_t_day * rain_factor * dt_days
        seg_acid = (
            sim.water.paf_waste_segregated_t
            * sim.ard_rate_kg_t_day
            * (1.0 - sim.paf_cover_efficiency)
            * rain_factor
            * dt_days
        )
        acid = unseg_acid + seg_acid
        if acid > EPS:
            sim.water.ard_acidity_kg += acid
            if sim.ard_treatment_on:
                sim.water.ard_neutralized_kg += acid
                sim.water.lime_consumed_kg += acid * sim.lime_stoich_ratio
            else:
                sim.water.ard_untreated_kg += acid

    if dt_days > EPS:
        sim.last_water_rates.update({
            "eff_rain_mm_day": round(eff_rain_mm_day, 2),
            "eff_evap_mm_day": round(eff_evap_mm_day, 2),
            "storm_mm_day": round(storm_mm_day, 2),
            "rain_m3_day": round((sim.water.rainfall_m3 - w_rain0) / dt_days, 1),
            "evap_m3_day": round((sim.water.evaporation_m3 - w_evap0) / dt_days, 1),
            "gw_m3_day": round((sim.water.groundwater_m3 - w_gw0) / dt_days, 1),
            "runoff_m3_day": round((sim.water.runoff_in_m3 - w_runoff0) / dt_days, 1),
            "diverted_m3_day": round((sim.water.diverted_runoff_m3 - w_div0) / dt_days, 1),
            "seepage_m3_day": round((sim.water.seepage_m3 - w_seep0) / dt_days, 1),
            "dewater_m3_day": round((sim.water.dewater_to_tsf_m3 - w_dewater0) / dt_days, 1),
            "pump_m3_day": round((sim.water.pump_transfer_m3 - w_pump0) / dt_days, 1),
            "river_m3_day": round((sim.water.river_discharge_m3 - w_river0) / dt_days, 1),
            "dust_m3_day": round((sim.water.dust_suppression_m3 - w_dust0) / dt_days, 1),
        })

    if sim.active_storm is not None:
        end_s = float(sim.active_storm["start_s"]) + float(sim.active_storm["duration_s"])
        if t1_s >= end_s - EPS:
            sim.active_storm = None


def compute_water_balance(sim: MineSim) -> dict:
    tsf_pond = sum(t.pond_volume_m3 for t in sim.mine_layout.tsfs.values())
    tsf_solids = sum(t.solids_t for t in sim.mine_layout.tsfs.values())
    water_ponds = sum(wp.volume_m3 for wp in sim.mine_layout.water_ponds.values())
    return sim.water.check(
        tsf_pond,
        tsf_solids,
        sim.tailings_solids_t,
        waste_dumped_t=sim.waste_dumped_t,
        water_ponds_m3=water_ponds,
    )


def build_water_network_state(sim: MineSim) -> dict:
    """Phase 13A: GoldSim-style node-link water balance schematic data with live rates & closure."""
    wb = compute_water_balance(sim)
    rates = sim.last_water_rates
    eff_r, eff_e, storm_r = sim.effective_climate_rates()
    now_s = float(sim.env.now)
    day_of_year = (now_s / 86400.0) % 365.0
    month_idx = int((day_of_year / 365.0) * 12.0) % 12
    storm = sim.active_storm
    storm_rem_h = 0.0
    storm_active = False
    if storm is not None:
        end_s = float(storm["start_s"]) + float(storm["duration_s"])
        if now_s < end_s - EPS:
            storm_active = True
            storm_rem_h = round(max(0.0, (end_s - now_s) / 3600.0), 1)

    if sim.climate_profile == "steady":
        m_rain = [round(sim.rainfall_mm_day, 2)] * 12
        m_evap = [round(sim.evaporation_mm_day, 2)] * 12
    elif sim.climate_profile == "custom" and sim.custom_monthly_rain and sim.custom_monthly_evap:
        m_rain = [round(v, 2) for v in sim.custom_monthly_rain]
        m_evap = [round(v, 2) for v in sim.custom_monthly_evap]
    else:
        spec = CLIMATE_PROFILES.get(sim.climate_profile, CLIMATE_PROFILES["steady"])
        m_rain = list(spec["monthly_rain_mm_day"] or [sim.rainfall_mm_day] * 12)
        m_evap = list(spec["monthly_evap_mm_day"] or [sim.evaporation_mm_day] * 12)

    nodes: list[dict] = []
    pit_for_geo = sim.pit or (next(iter(sim.mine_layout.pits.values())) if sim.mine_layout.pits else None)
    pit_id = sim.active_pit_id or (min(sim.mine_layout.pits) if sim.mine_layout.pits else None)
    if pit_for_geo is not None:
        p_area = max(100.0, float(pit_for_geo.rect[2] * pit_for_geo.rect[3]))
        p_water = sim._pit_water_share_m3(pit_for_geo)
        p_depth = p_water / p_area
        flood_lim = sim._feedback_cfg("pit_flood_depth_m", 1.0)
        p_cap = flood_lim * p_area
        p_status = "crit" if p_depth >= flood_lim else ("warn" if p_depth >= flood_lim * 0.5 else "ok")
        nodes.append({
            "id": f"pit:{pit_id}",
            "kind": "pit",
            "target_id": pit_id,
            "label": f"Pit {pit_id} Sump",
            "storage_m3": round(p_water, 1),
            "capacity_m3": round(p_cap, 1),
            "fill_pct": round(min(100.0, (p_depth / max(flood_lim, EPS)) * 100.0), 1),
            "depth_m": round(p_depth, 2),
            "freeboard_m": None,
            "target_m": None,
            "setpoint_status": "on" if sim.dewatering_on else "off",
            "status": p_status,
        })

    for wpid, wp in sorted(sim.mine_layout.water_ponds.items()):
        pct = wp.fill_pct
        st = (
            "crit"
            if (wp.last_overflow_m3_day > 0.5 or wp.freeboard_m < wp.min_freeboard_m * 0.5)
            else ("warn" if pct >= 80.0 else "ok")
        )
        nodes.append({
            "id": f"pond:{wpid}",
            "kind": "water_pond",
            "pond_kind": wp.kind,
            "target_id": wpid,
            "label": f"{wp.label.replace(' Water ', ' ')} {wpid}",
            "storage_m3": round(wp.volume_m3, 1),
            "capacity_m3": round(wp.usable_capacity_m3, 1),
            "fill_pct": round(pct, 1),
            "depth_m": round(wp.water_depth_m, 2),
            "freeboard_m": round(wp.freeboard_m, 2),
            "overflow_m3": round(wp.overflow_m3, 1),
            "last_overflow_m3_day": round(wp.last_overflow_m3_day, 1),
            "target_m": None if wp.target_depth_m is None else round(wp.target_depth_m, 2),
            "setpoint_status": wp.setpoint_status,
            "status": st,
        })

    fb_halt = sim._feedback_cfg("tsf_halt_freeboard_m", 0.5)
    fb_thr = sim._feedback_cfg("tsf_throttle_freeboard_m", 2.0)
    for tid, tsf in sorted(sim.mine_layout.tsfs.items()):
        cap = max(1.0, tsf.max_pond_volume_m3)
        pct = min(100.0, (tsf.pond_volume_m3 / cap) * 100.0)
        st = "crit" if tsf.freeboard_m < fb_halt else ("warn" if tsf.freeboard_m < fb_thr else "ok")
        nodes.append({
            "id": f"tsf:{tid}",
            "kind": "tsf",
            "target_id": tid,
            "label": f"TSF {tid}",
            "storage_m3": round(tsf.pond_volume_m3, 1),
            "capacity_m3": round(cap, 1),
            "fill_pct": round(pct, 1),
            "depth_m": round(tsf.pond_depth_m, 2),
            "freeboard_m": round(tsf.freeboard_m, 2),
            "target_m": None if tsf.target_freeboard_m is None else round(tsf.target_freeboard_m, 2),
            "setpoint_status": tsf.setpoint_status,
            "status": st,
        })

    for plid, pl in sorted(sim.mine_layout.plants.items()):
        st = "ok" if pl.state == "running" else ("crit" if "halt" in pl.state else "warn")
        nodes.append({
            "id": f"plant:{plid}",
            "kind": "plant",
            "target_id": plid,
            "label": f"Plant {plid} ({pl.route_spec['label']})",
            "storage_m3": 0.0,
            "capacity_m3": 0.0,
            "fill_pct": 0.0,
            "depth_m": None,
            "freeboard_m": None,
            "target_m": None,
            "setpoint_status": pl.state,
            "status": st,
        })

    links: list[dict] = [
        {"id": "rain", "from": "atmosphere", "to": "site", "label": "Rainfall", "flow_m3_day": float(rates.get("rain_m3_day", 0.0)), "cumulative_m3": round(wb["rainfall_m3"], 1), "kind": "inflow"},
        {"id": "runoff", "from": "catchment", "to": "ponds", "label": "Pad Runoff", "flow_m3_day": float(rates.get("runoff_m3_day", 0.0)), "cumulative_m3": round(wb["runoff_in_m3"], 1), "kind": "inflow"},
        {"id": "gw", "from": "groundwater", "to": f"pit:{pit_id}" if pit_id else "site", "label": "Groundwater", "flow_m3_day": float(rates.get("gw_m3_day", 0.0)), "cumulative_m3": round(wb["groundwater_m3"], 1), "kind": "inflow"},
        {"id": "makeup", "from": "makeup_source", "to": "plant", "label": "Fresh Makeup", "flow_m3_day": float(rates.get("makeup_m3_day", 0.0)), "cumulative_m3": round(wb["makeup_m3"], 1), "kind": "inflow"},
        {"id": "slurry", "from": "plant", "to": "tsf", "label": "Slurry Water", "flow_m3_day": float(rates.get("slurry_m3_day", 0.0)), "cumulative_m3": round(wb["reclaim_m3"] + wb["makeup_m3"], 1), "kind": "internal"},
        {"id": "reclaim", "from": "tsf", "to": "plant", "label": "TSF Reclaim", "flow_m3_day": float(rates.get("reclaim_m3_day", 0.0)), "cumulative_m3": round(wb["reclaim_m3"], 1), "kind": "internal"},
        {"id": "dewater", "from": "pit", "to": "ponds", "label": "Pit Dewatering", "flow_m3_day": float(rates.get("pump_m3_day", 0.0)) + float(rates.get("dewater_m3_day", 0.0)), "cumulative_m3": round(wb["pump_transfer_m3"] + wb["dewater_to_tsf_m3"], 1), "kind": "internal"},
        {"id": "evap", "from": "site", "to": "atmosphere", "label": "Evaporation", "flow_m3_day": float(rates.get("evap_m3_day", 0.0)), "cumulative_m3": round(wb["evaporation_m3"], 1), "kind": "outflow"},
        {"id": "seepage", "from": "tsf", "to": "groundwater", "label": "Basal Seepage", "flow_m3_day": float(rates.get("seepage_m3_day", 0.0)), "cumulative_m3": round(wb["seepage_m3"], 1), "kind": "outflow"},
        {"id": "entrained", "from": "tsf", "to": "beach_pores", "label": "Beach Entrained", "flow_m3_day": float(rates.get("entrained_m3_day", 0.0)), "cumulative_m3": round(wb["entrained_m3"], 1), "kind": "outflow"},
        {"id": "dust", "from": "site", "to": "atmosphere", "label": "WT1 Dust Cart", "flow_m3_day": float(rates.get("dust_m3_day", 0.0)), "cumulative_m3": round(wb["dust_suppression_m3"], 1), "kind": "outflow"},
        {"id": "river", "from": "site", "to": "river", "label": "River Discharge", "flow_m3_day": float(rates.get("river_m3_day", 0.0)), "cumulative_m3": round(wb["river_discharge_m3"], 1), "kind": "outflow"},
    ]

    for pipe_id, wp_pipe in sorted(sim.mine_layout.water_pipes.items()):
        links.append({
            "id": f"water_pipe:{pipe_id}",
            "from": str(wp_pipe.get("source") or "site"),
            "to": str(wp_pipe.get("dest") or "site"),
            "label": f"Water Pipe {pipe_id}",
            "flow_m3_day": float(wp_pipe.get("last_flow_m3_day", 0.0)),
            "cumulative_m3": round(wb["pump_transfer_m3"], 1),
            "kind": "pipe",
        })

    for ch_id, ch in sorted(sim.mine_layout.channels.items()):
        links.append({
            "id": f"channel:{ch_id}",
            "from": str(ch.get("source") or "catchment"),
            "to": str(ch.get("dest") or "ponds"),
            "label": f"{str(ch.get('kind', 'channel')).title()} Ch {ch_id}",
            "flow_m3_day": float(ch.get("last_flow_m3_day", 0.0)),
            "cumulative_m3": round(wb["channel_flow_m3"], 1),
            "kind": "channel",
        })

    return {
        "climate": {
            "profile": sim.climate_profile,
            "label": CLIMATE_PROFILES.get(sim.climate_profile, CLIMATE_PROFILES["steady"])["label"],
            "day_of_year": round(day_of_year, 1),
            "month_index": month_idx,
            "eff_rain_mm_day": round(eff_r, 2),
            "eff_evap_mm_day": round(eff_e, 2),
            "storm_active": storm_active,
            "storm_label": storm["label"] if storm_active and storm else None,
            "storm_remaining_h": storm_rem_h,
            "storm_mm_day": round(storm_r, 1),
            "monthly_rain": m_rain,
            "monthly_evap": m_evap,
        },
        "nodes": nodes,
        "links": links,
        "totals": {
            "inflows_m3": round(wb["inflows_m3"], 1),
            "outflows_m3": round(wb["outflows_m3"], 1),
            "storage_m3": round(wb["storage_m3"], 1),
            "diverted_runoff_m3": round(wb["diverted_runoff_m3"], 1),
            "water_balance_error_m3": wb["water_balance_error_m3"],
            "zero_discharge": sim.zero_discharge,
        },
    }
