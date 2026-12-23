"""Self-contained Mine Engineering Report generator (Markdown, pure Python).

Produces a clean, deterministic engineering summary across PitCraft's 3 core pillars
(Material Management, Water & Tailings Balance, Economics & Carbon) plus geotechnical
wall stability and Blueprint Mentor diagnostics — suitable for university lab reports
or civil/mining engineering review.
"""
from __future__ import annotations

from .mentor import review_mine_blueprint
from .missions import MISSIONS_BY_ID, evaluate_mission


def build_engineering_report_md(world) -> str:
    """Render a deterministic Markdown engineering report for the current World."""
    with world.lock:
        sim = world.sim
        layout = world.layout
        bm = sim.block_model
        st = sim.stats()
        mb = sim.mass_balance()
        wb = sim.water_balance()
        ec = sim.economics()
        bp = sim.blueprint.snapshot()
        active_mission_id = sim.active_mission_id
        pond_overflow_m3 = sum(float(wp.overflow_m3) for wp in layout.water_ponds.values())

    mentor = review_mine_blueprint(world)
    sim_days = float(st.get("sim_time_s", 0.0)) / 86400.0
    irr_val = st.get("irr_pct")
    irr_str = f"{float(irr_val):.1f}%" if irr_val is not None else "N/A"
    payback = st.get("payback_days")
    pb_str = f"{float(payback):.1f} days" if payback is not None else "N/A"

    lines = [
        "# PitCraft Mine Engineering Report",
        "",
        "## 1. Site & Scenario Summary",
        f"- **Deposit:** {bm.preset['label']} (`{bm.deposit}`, seed `{bm.seed_code}`, `{bm.difficulty}`)",
        f"- **Simulation Clock:** Day {sim_days:.2f} (`{float(st.get('sim_time_s', 0.0)):.0f} s`)",
        f"- **Climate Regime:** `{st.get('climate_profile', 'steady')}` (Zero-Discharge: `{bool(getattr(sim, 'zero_discharge', True))}`)",
        f"- **Active Layout:** {len(layout.pits)} pit(s), {len(layout.dumps)} dump/stockpile(s), {len(layout.plants)} plant(s), {len(layout.tsfs)} TSF(s), {len(layout.water_ponds)} pond(s)",
        f"- **Fleet & Dispatch:** {int(st.get('excavators', 1))} excavator(s), {int(st.get('trucks', 0))} truck(s), mode `{st.get('dispatch_mode', 'fixed')}`",
        "",
        "## 2. Pillar 1 — Material, Mining & Processing",
        "| Metric | Value |",
        "|---|---|",
        f"| Total Rock Excavated | {float(st.get('tonnes_dug', 0.0)):,.1f} t |",
        f"| Payable Ore Mined | {float(st.get('ore_dug_t', 0.0)):,.1f} t |",
        f"| Waste Rock Mined | {float(st.get('waste_dug_t', 0.0)):,.1f} t |",
        f"| Topsoil Salvaged | {float(st.get('topsoil_stripped_t', 0.0)):,.1f} t |",
        f"| Ore Processed | {float(st.get('ore_processed_t', 0.0)):,.1f} t |",
        f"| Gold Recovered | {float(ec.get('gold_recovered_oz', 0.0)):,.2f} oz Au |",
        f"| Copper Recovered | {float(ec.get('cu_recovered_t', 0.0)):,.2f} t Cu |",
        f"| Iron Product Recovered | {float(ec.get('fe_recovered_t', 0.0)):,.1f} t Fe |",
        f"| Mass Balance Residual | {float(mb.get('error_t', 0.0)):.6f} t |",
        "",
        "## 3. Pillar 2 — Site Water & Tailings Balance",
        "| Metric | Value |",
        "|---|---|",
        f"| Total Inflows (Make-up + Rain + GW + Runoff) | {float(wb.get('inflows_m3', 0.0)):,.2f} m³ |",
        f"| Total Outflows (Evap + Seepage + Entrained + Discharge) | {float(wb.get('outflows_m3', 0.0)):,.2f} m³ |",
        f"| Total Site Storage (TSF + Ponds + Pit Sump) | {float(wb.get('storage_m3', 0.0)):,.2f} m³ |",
        f"| TSF Reclaim Recycled to Plant | {float(wb.get('reclaim_m3', 0.0)):,.2f} m³ |",
        f"| Off-Site River Discharge | {float(wb.get('river_discharge_m3', 0.0)):,.2f} m³ |",
        *(
            [f"| Pond Overflow (Cumulative) | {pond_overflow_m3:,.2f} m³ |"]
            if pond_overflow_m3 > 0.1 else []
        ),
        f"| Tailings Solids Stored | {float(wb.get('tsf_solids_t', 0.0)):,.1f} t (err {float(wb.get('solids_balance_error_t', 0.0)):.6f} t) |",
        f"| ARD Hydrated Lime Dosed | {float(wb.get('lime_consumed_kg', 0.0)):,.1f} kg Ca(OH)₂ |",
        f"| Water Balance Residual | {float(wb.get('water_balance_error_m3', 0.0)):.6f} m³ |",
        "",
        "## 4. Pillar 3 — Economics, Closure & Carbon",
        "| Metric | Value |",
        "|---|---|",
        f"| Investor Budget | ${float(ec.get('investor_budget_usd', 0.0)):,.2f} |",
        f"| Total Revenue | ${float(ec.get('revenue_usd', 0.0)):,.2f} |",
        f"| Total Operating Cost (OPEX) | ${float(ec.get('total_cost_usd', 0.0)):,.2f} |",
        f"| Total Capital Cost (CAPEX) | ${float(ec.get('capex_usd', 0.0)):,.2f} |",
        f"| Live Cash Balance | ${float(ec.get('cash_balance_usd', 0.0)):,.2f} |",
        f"| Mine-Life NPV (@8%) / IRR / Payback | ${float(st.get('npv_usd', 0.0)):,.2f} / {irr_str} / {pb_str} |",
        f"| Waste Dump Rehabilitation / Closure Bond | {float(st.get('waste_rehab_pct', 0.0)):.1f}% / ${float(st.get('closure_bond_usd', 0.0)):,.2f} |",
        f"| Scope 1+2 Carbon Emissions | {float(st.get('total_co2_t', 0.0)):,.2f} t CO₂e (Diesel {float(st.get('diesel_total_l', 0.0)):,.0f} L, Elec {float(st.get('plant_kwh', 0.0)):,.0f} kWh, {st.get('carbon_rating', 'A')}) |",
    ]
    wall_fos = st.get("wall_fos")
    fos_str = f"{float(wall_fos):.2f}" if wall_fos is not None else "N/A"
    lines.extend([
        "",
        "## 5. Geotechnical & Blueprint Mentor Review",
        f"- **Pit Wall Stability:** FoS `{fos_str}` (`{st.get('stability_status', 'safe')}`)",
        f"- **Blueprint Mentor Grade:** `{mentor['grade']}` ({mentor['score']}/100)",
    ])
    if mentor["findings"]:
        for f in mentor["findings"]:
            lines.append(f"  - **[{f['severity'].upper()}] {f['title']}:** {f['fact']}")
    else:
        lines.append("  - All deterministic engineering checks passed.")

    sec_num = 6
    if bp["total_tasks"] > 0 or bp["mode"]:
        mode_lbl = "2D Blueprint Planning" if bp["mode"] else "Live 3D Operations"
        lines.extend([
            "",
            f"## {sec_num}. Blueprint & Staged Construction Schedule",
            f"- **Mode:** `{mode_lbl}` (Core Ready: `{bool(bp['core_ready'])}`)",
            f"- **Progress:** {bp['built_tasks']}/{bp['total_tasks']} tasks built ({float(bp['overall_progress']) * 100.0:.1f}%), {bp['unapproved_tasks']} unapproved, {float(bp['remaining_hours']):.1f} h remaining",
            f"- **Blueprint CAPEX:** ${float(bp['spent_capex_usd']):,.2f} spent / ${float(bp['total_capex_usd']):,.2f} budgeted",
        ])
        if bp["tasks"]:
            lines.extend([
                "",
                "| Stage | Task | Status | Approved | Progress | CAPEX |",
                "|---|---|---|---|---|---|",
            ])
            for t in bp["tasks"]:
                lines.append(
                    f"| {t['stage_name']} | {t['label']} | `{t['status']}` | "
                    f"{'Yes' if t['approved'] else 'No'} | {float(t['progress']) * 100.0:.0f}% | "
                    f"${float(t['capex_usd']):,.0f} |"
                )
        sec_num += 1

    if active_mission_id and active_mission_id in MISSIONS_BY_ID:
        ev = evaluate_mission(active_mission_id, st, persist=False)
        status_lbl = "PASSED" if ev["completed"] else "IN PROGRESS"
        lines.extend([
            "",
            f"## {sec_num}. Campaign Mission Scorecard",
            f"- **Mission {ev['number']} — {ev['title']}:** `{status_lbl}` ({ev['stars']}/3 stars)",
            "",
            "| Star | Criterion | Status | Actual | Target |",
            "|---|---|---|---|---|",
        ])
        for c in ev["criteria"]:
            lines.append(
                f"| ★{int(c['star'])} | {c['label']} | `{'PASS' if c['passed'] else 'OPEN'}` | "
                f"{c['actual']} | {c['target']} |"
            )

    lines.append("")
    return "\n".join(lines)


def export_timeseries_csv(sim) -> str:
    """Export chronological mine-life cashflow, production & TSF freeboard history as CSV."""
    import csv
    import io

    if not sim.cashflow_history:
        sim.record_cashflow_point(force=True)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([
        "t_h",
        "day",
        "cash_usd",
        "revenue_usd",
        "opex_usd",
        "capex_usd",
        "project_cashflow_usd",
        "tonnes_dug",
        "ore_processed_t",
        "min_tsf_freeboard_m",
    ])
    for pt in sim.cashflow_history:
        t_h = float(pt.get("t_h", 0.0))
        fb = pt.get("tsf_fb_m")
        w.writerow([
            f"{t_h:.2f}",
            f"{t_h / 24.0:.4f}",
            f"{float(pt.get('cash', 0.0)):.2f}",
            f"{float(pt.get('rev', 0.0)):.2f}",
            f"{float(pt.get('opex', 0.0)):.2f}",
            f"{float(pt.get('capex', 0.0)):.2f}",
            f"{float(pt.get('cf', 0.0)):.2f}",
            f"{float(pt.get('dug_t', 0.0)):.1f}",
            f"{float(pt.get('ore_proc_t', 0.0)):.1f}",
            "" if fb is None else f"{float(fb):.3f}",
        ])
    return buf.getvalue()


def export_engineering_bundle_zip(world) -> bytes:
    """Package all 4 engineering exports (report, water, economics, timeseries) into one deterministic ZIP."""
    import io
    import zipfile

    from .plant import export_economics_csv
    from .water import export_water_balance_csv

    report_md = build_engineering_report_md(world)
    with world.lock:
        water_csv = export_water_balance_csv(world.sim)
        econ_csv = export_economics_csv(world.sim)
        ts_csv = export_timeseries_csv(world.sim)

    buf = io.BytesIO()
    fixed_dt = (2026, 1, 1, 0, 0, 0)
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname, content in (
            ("pitcraft_engineering_report.md", report_md),
            ("pitcraft_water_balance.csv", water_csv),
            ("pitcraft_economics_production.csv", econ_csv),
            ("pitcraft_timeseries.csv", ts_csv),
        ):
            zi = zipfile.ZipInfo(fname, date_time=fixed_dt)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(zi, content.encode("utf-8"))
    return buf.getvalue()
