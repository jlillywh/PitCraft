# PitCraft End-to-End Simulation Verification Report (V1–V7)

Every mine-building stage is verified against strict conservation invariants, independent hand calculations, deterministic seeded scenarios (Gold, Copper, Iron + campaign missions), and per-step machine-readable traces (`mine/trace.py` → JSON/CSV). Tolerances are never loosened; any real simulation defect uncovered is fixed with a dedicated regression test and logged below.

## Stage Matrix

| Stage | Scope | Test Suite | Status |
|---|---|---|---|
| **V1** | Blueprint: placement rules, overlaps, ore sterilization, CAPEX & schedule vs. hand calc, seeded determinism | `tests/verify/test_v1_blueprint.py` | ✅ PASS (5/5) |
| **V2** | Staged Construction: dependency order, durations, equipment, cost burn, nothing built early, concurrent expansions | `tests/verify/test_v2_construction.py` | ✅ PASS (2/2) |
| **V3** | Mining & Haulage: dug = hauled = delivered, grade-limited DEM cycle times, dispatch KPIs | `tests/verify/test_v3_haulage.py` | ✅ PASS (5/5) |
| **V4** | Processing: recovery, metal & stockpile balances, throughput limits, Kuz-Ram fragmentation | `tests/verify/test_v4_processing.py` | ✅ PASS (5/5) |
| **V5** | Water & Tailings: per-step closed water balance, TSF capacity vs. tonnage, seasonal hydrology | `tests/verify/test_v5_water_tailings.py` | ✅ PASS (3/3) |
| **V6** | Economics, Energy & Carbon: cash flow, NPV/IRR, Scope 1/2 energy & carbon reconciled to physics | `tests/verify/test_v6_economics_energy.py` | ✅ PASS (4/4) |
| **V7** | Closure: rehab areas, topsoil salvage/re-spread conservation, closure bond & end state | `tests/verify/test_v7_closure.py` | ✅ PASS (2/2) |
| **V8** | Unbroken Full Lifecycle & Browser HUD E2E: V1→V7 single-run + live HUD reconciliation | `tests/verify/test_v8_full_lifecycle_trace.py` + `scripts/test_v1_v7_browser_e2e.mjs` | ✅ PASS |
| **V9** | TSF Robustness: independent reference model, 20+ yr multi-raise run, dt convergence, storm/drought & random stress | `tests/verify/test_v9_tsf_robustness.py` + `tsf_reference_model.py` | ✅ PASS (5/5) |
| **V10** | Site Water Network & Physical TSF Evaporation: wet-pool vs. moist-beach evap, 5-yr multi-pond/pipe/channel/setpoint & PAF/ARD stoichiometry | `tests/verify/test_v10_site_water_network_robustness.py` | ✅ PASS (3/3) |
| **V11** | Geotechnical Slope Stability, Wall FoS & Pit Pushback Robustness: Culmann hand calc, C⁰ monotonic sweeps, live FoS interlock & 4-way pushbacks | `tests/verify/test_v11_geotech_pushback_robustness.py` | ✅ PASS (7/7) |
| **V12** | Subsurface 3D Resource Estimation, Ore-Domain Metallurgy & Drill-Infill Robustness: k-NN IDW convergence, JORC classes, cutoff monotonicity, domain penalties & Au-Cu dual conservation | `tests/verify/test_v12_subsurface_metallurgy_robustness.py` | ✅ PASS (9/9) |
| **V13** | Save/Load Round-Trip, Day-1 Restart & 30-Day Campaign Replay Integrity: lossless mid-run/mid-expansion save-load, Iron dilution penalty, Day-1 rewind fidelity & 30-day multi-system stability | `tests/verify/test_v13_save_restart_replay_integrity.py` | ✅ PASS (4/4) |
| **V14** | Pit Shell Optimizer, Blueprint Mentor Rules & API/Tool Contracts: route cost/recovery fix, sloped-wall hand calc, RF/Lane NPV curve, all 6 Mentor rules & executable fixes | `tests/verify/test_v14_optimizer_mentor_contracts.py` | ✅ PASS (7/7) |
| **V15** | Real DEM Terrain, 3D Auto-Router, Pad/Road Earthworks & Repose Dump Geometry: C⁰ turn-penalized T-junction auto-router, symmetric Lipschitz <=10% road grading, pad cut/fill balance & 37° dump conservation | `tests/verify/test_v15_dem_autoroute_earthworks_robustness.py` | ✅ PASS (7/7) |
| **V16** | Multi-Excavator Fleet Stress, Conveyor/Pipeline Gating & Living-Mine Feedback: `needs_conveyor`/`needs_pipeline` gating, 4-EX/12-truck CAPEX/conservation, 80%/100%/96% hysteresis, all 5 Phase 18A events & Cloudburst dewatering fix | `tests/verify/test_v16_fleet_gating_events_robustness.py` | ✅ PASS (4/4) |
| **V17** | Campaign Missions (M1–M4), Starter Scenarios & Live Star-Scoring Integrity: live `wall_fos` enforcement fix, 0–3★ rubrics, M1→M4 unlock chain & all 3 starters 48 h conservation | `tests/verify/test_v17_campaign_missions_robustness.py` | ✅ PASS (9/9) |
| **V18** | Typed Command Parser, AI Agent Tool-Use Harness & Web API Security: malformed-command fuzzing, zero spoiler leakage, `max_turns` guard, non-dict JSON & NaN/Inf HTTP 400 guards, CSP & CSRF | `tests/verify/test_v18_commands_agent_security_robustness.py` | ✅ PASS (3/3) |
| **V19** | Full-Suite Release Security, 6-Stage Modeler Visual Audit & 3D Laptop-GPU Perf Gate: fixed WebGL geometry leak (`393 → 38`, 10.3× cut), 0 errors, refreshed `latest.png` + `demo.webm` | `scripts/release_security_audit.py` + `modeler_audit.mjs` + `test_3d_experience_perf.mjs` | ✅ PASS |
| **V20** | WCAG 2.1 AA Accessibility, Landmark/Label Parity & Static Asset Hygiene: `<main>` viewport landmark, 100% labeled controls (`6` subsurface/chat controls fixed), unique IDs, zero inline handlers, `:focus-visible` & `modeler_audit.mjs` | `tests/verify/test_v20_a11y_and_contracts.py` + `scripts/modeler_audit.mjs` | ✅ PASS (3/3) |
| **V21** | 3-Pillar Mine Engineering Report & Bit-for-Bit Export Determinism: `/api/export/report.md`, `/api/export/water.csv`, `/api/export/economics.csv` live telemetry parity & byte-identical replay determinism | `tests/verify/test_v21_report_and_determinism.py` | ✅ PASS (2/2) |
| **V22** | Kuz-Ram Blasting, Scope 1/2 Energy & Carbon Ledger & Export Key Parity: PF clamping/monotonicity, all 4 route kWh/t hand calcs & live `diesel_total_l`/`plant_kwh` export fix | `tests/verify/test_v22_energy_blast_and_export_parity.py` | ✅ PASS (6/6) |
| **V23** | Road/Pipe Rerouting CAPEX & Active-Route Sync, Route Profile & Dev Inbox Robustness: fixed stale `sim.route` on reroute, eliminated 2× reroute CAPEX double-counting & hardened waypoint bounds/NaN checks | `tests/verify/test_v23_reroute_capex_and_inbox_robustness.py` | ✅ PASS (4/4) |
| **V24** | Full-Suite Regression & Timing Audit (`feat/pitcraft-next-after-1221`): all 403 pytest tests across Phases 1–18 & V1–V22 + Pillar-4 6-viewport/theme + 6-stage `modeler_audit.mjs` | `pytest --durations=10` + `pillar4_gui_audit.mjs` + `modeler_audit.mjs` | ✅ PASS (0 failures) |
| **V25** | Multi-Pit, Multi-Plant & Multi-TSF Concurrent Operations Robustness: governing minimum `wall_fos` across all pits, route-weighted multi-plant Scope 2 kWh/t & independent 2-TSF freeboard interlock isolation | `tests/verify/test_v25_multi_facility_operations_robustness.py` | ✅ PASS (3/3) |
| **V26** | Mine-Life Time-Series CSV Export & Per-Row Cashflow Closure: `/api/export/timeseries.csv` monotonicity, `project_cashflow == rev - opex - capex`, TSF freeboard & legacy save compatibility | `tests/verify/test_v26_timeseries_export.py` | ✅ PASS (2/2) |
| **V27** | MineLayout Connectivity/Telemetry, Config Deep-Merge & SimTracer Integrity: throttled conveyor telemetry fix, recursive immutable `merged()`, sorted `to_dict`, `pitcraft.toml`↔`ASSUMPTIONS.md` parity & `SimTracer` round-trip | `tests/verify/test_v27_layout_config_trace_robustness.py` | ✅ PASS (4/4) |
| **V28** | Blueprint `dt`-Invariance, Stage 5 Expansion CAPEX Honesty, Save Security & World Guards: leftover-time `step(dt_s)` carryover, progressive Stage 5 CAPEX burn, PAF `dump_extension` 2× CAPEX double-count fix, save sanitization & World tick/click guards | `tests/verify/test_v28_construction_save_world_robustness.py` | ✅ PASS (4/4) |
| **V29** | Complete Engineering Lab Bundle ZIP & Export Link Integrity: deterministic `/api/export/bundle.zip` byte-identical to all 4 standalone exports + 100% HTTP 200 verification of all `/api/export/*` UI links | `tests/verify/test_v29_export_bundle_and_hygiene.py` | ✅ PASS (2/2) |
| **V30** | DEM Drillhole & 3D IDW Elevation Alignment, Progressive Topsoil Stripping & Blasting Lifecycle: `collar_z` drillhole fix (no mid-air assays), 3D IDW `z_mid` elevation alignment & DEM infill convergence, zero double-strip topsoil sync & active-windrow flush, free-dig OB + ANFO/CO₂e closure | `tests/verify/test_v30_dem_subsurface_topsoil_blast_robustness.py` | ✅ PASS (4/4) |
| **V31** | Full Post-Release Regression Gate (`feat/pitcraft-next-after-1221` after V25–V30): complete `422`-test `pytest -q` suite across Phases 1–18 & V1–V30 + Pillar-4 6-viewport/theme & 3-commodity GUI audit | `pytest -q` + `pillar4_gui_audit.mjs` | ✅ PASS (0 failures) |
| **V32** | DEM-Aware Pit Shell Optimizer, Lane Cutoff & Blueprint Mentor In-Place Rock Integrity: `surface_k_grid` equivalence to `in_place_block_mask`, 0% air-block mining (down from 49.8% sky), precomputed RF revenue & natural-base `ore_sterilization` fix | `tests/verify/test_v32_dem_optimizer_mentor_in_place_robustness.py` | ✅ PASS (4/4) |
| **V33** | Valley DEM Full-Mine Export Closure, Save/Load Export Parity & 3D Perf Preview Gate: all 5 exports closed on `sample_valley.asc`, byte-identical after save/load + `test_3d_experience_perf.mjs` (`0` errors, fresh `latest.png` + `demo.webm`) | `tests/verify/test_v33_dem_exports_and_perf_gate.py` + `test_3d_experience_perf.mjs` | ✅ PASS |
| **V34** | Save/Load State Fidelity (Pit Redesign, Pushback, Active Topsoil, Dump Apex, Hysteresis) & Multi-Pit Sump/Geotech Parity: exact `bench_orders`/`bench_blasted` restore, mid-strip topsoil save/load & area-weighted multi-pit sump water apportionment | `tests/verify/test_v34_save_redesign_topsoil_multipit.py` | ✅ PASS (6/6) |

---

## Stage V1 — Blueprint Verification (`tests/verify/test_v1_blueprint.py`)

| Check | Scenario / Seed | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| Out-of-bounds, overlap & road-crossing rejection | `AU-EASY-101` | All 4 invalid placements rejected | Rejected cleanly | 0 | ✅ PASS |
| Ore-body sterilization detection | `AU-EASY-101` | `review_blueprint` flags `ore_sterilization` | Flagged with exact tonnes & value | 0 | ✅ PASS |
| Zero upfront CAPEX & `planned`-only status | `AU-EASY-101` (12 facilities) | `$0.00` CAPEX, `0` built tasks, all `planned` | `$0.00` CAPEX, `0` built, all `planned` | `$0.00` | ✅ PASS |
| Staged CAPEX preview vs. hand calculation | `AU-EASY-101` (roads, CIL plant, TSF, pond, conveyor, pipes) | Sum of `pitcraft.toml` unit rates | Matches hand sum | `< $10.00` (rounding) | ✅ PASS |
| Staged build schedule vs. hand calculation | `AU-EASY-101` (length/area-scaled + fixed durations) | `143.0 h` | `143.0 h` | `< 0.1 h` | ✅ PASS |
| Seeded determinism (Gold, Copper, Iron) | `AU-EASY-101`, `CU-EASY-404`, `FE-STD-303` | Bit-for-bit identical CAPEX, hours, Mentor grade | Identical across repeated runs | `0.0` | ✅ PASS |
| Machine-readable JSON/CSV trace & balance invariants | `SimTracer("V1_blueprint")` | `mass_err == 0.0`, `water_err == 0.0` | `0.0 t`, `0.0 m³` | `0.0` | ✅ PASS |

- **Code health finding fixed during V1:** Removed duplicate `BlueprintPlan.building_and_early_works_capex_spent_usd()` definition in `mine/construction.py`.

---

## Stage V2 — Staged Construction Verification (`tests/verify/test_v2_construction.py`)

| Check | Scenario / Seed | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| Stage 1 Early Works auto-siting & equipment labels | `AU-EASY-101` | `laydown`, `office`, `access` + exact `EQUIPMENT_LABELS` | All 3 auto-sited & labelled | 0 | ✅ PASS |
| Strict dependency order at every 2 h step | `AU-EASY-101` (16 tasks) | Every `depends_on` built before child starts; `Stage 1 ≤ 2 ≤ 3 ≤ 4` | Strictly respected across all steps | 0 | ✅ PASS |
| Nothing built early (zero premature mining/milling) | `AU-EASY-101` | `dug_t == 0` while Stage 1–3 unbuilt; `ore_processed_t == 0` before `plant:1` | `0.0 t` before unlock | `0.0 t` | ✅ PASS |
| Total schedule duration & monotonic CAPEX burn | `AU-EASY-101` | Completion `== sum(duration_s)`, monotonic `capex_usd`, zero double-count | Exact match within 1 step | `< $25` / `< 2.1 h` | ✅ PASS |
| Concurrent Stage 5 expansions (pit pushback, dump lift, TSF raise) | `copper_flotation` | Live geometry unchanged pre-approval; mine operates while building; exact `+10 m`, `+1 lift`, `+3 m` on finish | All 3 applied progressively while mining continued | `< 1e-4 t`, `< 1e-3 m³` | ✅ PASS |

- **Real simulation bug caught & fixed during V2:** `preview_modification()` and `draft_blueprint_expansion()` in `mine/tools.py` were missing the `dump_lift` / `dump_capacity` preview branch, causing every mid-run Blueprint dump-lift expansion to fail with `Unknown preview kind 'dump_lift'`. Fixed with regression coverage in `tests/verify/test_v2_construction.py`.

---

## Stage V3 — Mining & Haulage Verification (`tests/verify/test_v3_haulage.py`)

| Check | Scenario / Seed | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| Mass conservation (`dug == trucks + delivered`) every 4 h for 48 h | `gold_heap_leach`, `copper_flotation`, `iron_beneficiation` | `error_t == 0.0` | `0.0 t` across all 36 steps | `< 1e-5 t` | ✅ PASS |
| Ore/waste split + pad/stockpile reconciliation | Gold, Copper, Iron starters | `dug == ore + waste + loading`; `ore_dumped == pads + milled`; `waste_dumped == pads` | Exact reconciliation, zero negative stocks | `< 1e-3 t` | ✅ PASS |
| Pit bank-volume conservation | Gold, Copper, Iron starters | `in_situ + blasted + removed + topsoil == design_m3`; `removed * 2.7 == dug_t` | Exact match | `< 1e-2 m³` | ✅ PASS |
| Flat & 8% uphill DEM rimpull/retarder travel time vs. hand calc | 200 m flat & `+16.0 m` 8% ramp | `flat = L/v`; `8% = hypot(200,16) / (v / (1 + k*0.08))` | Exact flat; 8% within 2% discretization | `< 1e-6 s` (flat) | ✅ PASS |
| Queue-Aware GPS Dispatch vs. Fixed Assignment KPIs | `iron_beneficiation` (2 EX, 6 trucks) | `queue_aware` ≥ `fixed` throughput, positive gain %, `0.0 t` error | `queue_aware` ≥ `fixed`, `0.0 t` error | `< 1e-5 t` | ✅ PASS |

---

## Stage V4 — Processing Verification (`tests/verify/test_v4_processing.py`)

| Check | Scenario / Seed | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| Metal conservation (`processed == recovered + tailings`) for Au, Cu, Fe | `gold_heap_leach`, `copper_flotation`, `iron_beneficiation` | `error == 0.0` every 6 h for 48 h | Exact closure across all 24 steps | `< 1e-6` | ✅ PASS |
| Stockpile balance & rated throughput ceiling | Gold, Copper, Iron starters | `ore_dumped == pads + milled`; 6 h milled ≤ rated cap | Exact match, zero negative stocks | `< 1e-3 t` | ✅ PASS |
| Hand-calculated plant recovery (`1,000 t @ 2.5 g/t Au, 90% rec`) | `ProcessingPlant.process_multi()` | `2,250.0 g` recovered, `250.0 g` tailings | `2,250.0 g`, `250.0 g` | `< 1e-9 g` | ✅ PASS |
| Rated daily throughput limit (`set_plant_rate = 2,000 t/d`) | `gold_heap_leach` (24 h) | `<= 2,100 t` milled in 24 h | Within cap | 0 | ✅ PASS |
| Kuz-Ram blast fragmentation (`0.18` vs `0.42 kg/t`) → live mill throughput | `copper_flotation` (48 h) | Higher PF → finer P80 → strictly more ore milled & lower kWh/t | `fine > coarse` milled & `P80_fine < P80_coarse` | 0 | ✅ PASS |

- **Real simulation bug caught & fixed during V4:** `MineSim._advance_plant()` in `mine/haulage.py` did not apply `compute_kuz_ram(self.powder_factor)["mill_throughput_mult"]` to live plant feed rate (`want_t`), so changing powder factor had zero effect on milled tonnes. Coupled normalized Kuz-Ram throughput multiplier (`1.00×` at baseline `0.25 kg/t`) into `_advance_plant()` and verified 3/3 existing `test_plant_economics.py` + 5/5 `test_v4_processing.py` green.

---

## Stage V5 — Water & Tailings Verification (`tests/verify/test_v5_water_tailings.py`)

| Check | Scenario / Seed | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| Site-wide water balance every 4 h across 72 h + 100-yr 120 mm storm | `copper_flotation` (`monsoon_tropical`) | `inflows - outflows - storage == 0.0 m³` at all 18 steps | Closed at every step | `< 1e-4 m³` | ✅ PASS |
| Tailings solids conservation & non-negative storage/freeboard | `copper_flotation` (`monsoon_tropical`) | `solids_err == 0.0 t`, `tsf.solids_t == sim.tailings_solids_t`, storage ≥ 0 | Exact match | `< 1e-4 t` | ✅ PASS |
| TSF beach rise, pond depth, freeboard & remaining pond capacity vs. hand calc | `100 × 80 m`, `14,000 t @ 1.40 t/m³`, `4,000 m³` pond | Beach `+1.25 m`, pond `+0.50 m`, FB `13.25 m`, max pond `94,000 m³` | `1.25 m`, `0.50 m`, `13.25 m`, `94,000 m³` | `< 1e-6 m` | ✅ PASS |
| Triangular 100-yr storm hyetograph integral & Arid/Temperate seasonal closure | `dt = 300, 1800, 3600 s`; `arid_desert`, `temperate_seasonal` | Exact `120.0 mm` depth; `< 1e-4 m³` closure | `120.000000000 mm`, `0.0 m³` | `< 1e-9 mm` | ✅ PASS |

---

## Stage V6 — Economics, Energy & Carbon Verification (`tests/verify/test_v6_economics_energy.py`)

| Check | Scenario / Seed | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| Revenue, mining, haul, blast, G&A & cash balance vs. physical quantities | `gold_heap_leach`, `copper_flotation` (48 h) | `budget + rev - opex - capex == cash_balance` | Exact reconciliation across all 8 steps | `< $0.10` | ✅ PASS |
| Independent 1-yr DCF NPV (@8%), IRR & payback vs. hand calc | `$10M` CAPEX, `$50k/d`, `$100k` bond | `NPV +$6,805,556`, `IRR 81.5%`, `Payback 200.0 d` | Matches hand DCF | `< $50` / `< 0.2%` | ✅ PASS |
| Scope 1 (diesel + ANFO) & Scope 2 (plant kWh) CO₂e ledger vs. hand calc | `100 kt` dug, `50k tkm @ 5%`, `25 t` ANFO, `40 kt` CIL | `diesel = 20,700 L`, `kWh = 1,040 MWh`, exact Scope 1 + 2 | Exact match | `< 0.05 t CO₂e` | ✅ PASS |

---

## Stage V7 — Closure Verification (`tests/verify/test_v7_closure.py`)

| Check | Scenario / Seed | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| Progressive 50% → 100% waste dump rehab area & cost vs. hand calc | `copper_flotation` | `area * frac * $8.50/m²`; `waste_rehab_pct == 100.0%` | Exact match; duplicate rehab rejected | `< $2.00` / `< 0.1%` | ✅ PASS |
| Topsoil salvage/re-spread mass conservation | `copper_flotation` (pre, 50%, 100%) | `topsoil_stripped_t == on_piles + topsoil_rehab_t` | Exact closure at all 3 stages | `< 1e-2 t` | ✅ PASS |
| Closure bond liability reduction & save/load round-trip | `copper_flotation` | `bond == (disturbed - rehab) * $4.00/m²`; identical after reload | Exact match | `< $2.00` | ✅ PASS |
| Campaign Mission 4 responsible closure end state | `CU-EASY-404` (`m4_positive_npv_closure`) | `completed == True`, `3/3 stars`, `NPV > 0`, `100% waste rehab`, `FoS ≥ 1.30`, `0 m³` discharge | `3/3 stars`, `0.0` mass/water error | `< 1e-4` | ✅ PASS |

---

## Summary of Real Simulation Bugs Caught & Fixed (V1–V7)
1. **V1 (`mine/construction.py`):** Removed duplicate `BlueprintPlan.building_and_early_works_capex_spent_usd()` method definition.
2. **V2 (`mine/tools.py`):** Added missing `dump_lift` / `dump_capacity` branch to `preview_modification()` and `draft_blueprint_expansion()`, which previously rejected every Blueprint dump-lift expansion.
3. **V4 (`mine/haulage.py`):** Coupled normalized Cunningham Kuz-Ram blast fragmentation multiplier (`compute_kuz_ram(self.powder_factor)["mill_throughput_mult"]`, `1.00×` at baseline `0.25 kg/t`) into `MineSim._advance_plant()` so powder factor genuinely governs live mill throughput.
4. **V8 (`web/static/web/js/app.js`):** Upgraded Dashboard `#s-rehab-pct` to display waste-dump reclamation alongside whole-site disturbance (`100% dumps (19.3% site)`), aligning the live Dashboard with Mission 4's reclamation target.

---

## Stage V8 — Unbroken Full-Lifecycle & Browser HUD Verification (`test_v8_full_lifecycle_trace.py` + `test_v1_v7_browser_e2e.mjs`)

| Check | Scenario / Seed | Expected / Invariant | Observed | Max Error | Result |
|---|---|---|---|---|---|
| Unbroken greenfield V1 → V7 single-run lifecycle + save/load round-trip | `AU-EASY-101` (Blueprint → Build → Pre-strip → Haul → Process + Kuz-Ram + TSF Raise → Storm → Gold Rally → 100% Rehab) | Zero state corruption; monotonic `dug_t` & `ore_processed_t`; closed mass/water/solids/topsoil/cashflow | All 7 stages + reload identical | `< 1e-4 t`, `< 1e-3 m³` | ✅ PASS |

---

## Stage V9 — TSF Robustness Verification (`tests/verify/test_v9_tsf_robustness.py`)

**Plain-English Summary for CEO Jason:** We tested PitCraft's Tailings Storage Facility (TSF) water and solids balance on **already-built, operating mines** (Gold CIL, Copper Flotation, Iron starter, and a saved-and-reloaded mid-campaign mine) against a completely separate, plain-Python reference model (`tests/verify/tsf_reference_model.py`, zero shared simulator code). Across 22-year (8,040-day) multi-raise operation, 1-in-100-year storms, 365-day desert droughts, time-step halving (`3600 s → 1800 s → 900 s`), high/low throughput (`1,000–12,000 t/d`), and randomized stress runs, the simulator matched the independent reference model to `< 1e-3 t` solids, `< 1e-2 m³` pond volume, and `< 1e-4 m` freeboard — with **zero NaNs, zero negative ponds, zero overtopping, and zero mass/water drift**. Plots of TSF solids storage, supernatant pond volume, and freeboard vs. the 2.0 m safety limit (Sim vs. Independent Reference) are saved to `previews/pitcraft/v9_tsf_robustness.svg`.

| Check | Scenario / Stress | Tolerance / Physical Range | Observed / Result | Max Error | Status |
|---|---|---|---|---|---|
| Independent reference model vs. simulator every step | Already-built operating mines + mid-campaign save/reload | Solids `< 1e-3 t`, beach `< 1e-4 m`, pond `< 1e-2 m³`, FB `< 1e-4 m` | Matched independent model across every step | `< 1e-4 t`, `< 1e-3 m³`, `< 1e-5 m` | ✅ PASS |
| Per-step solids & water conservation | Gold CIL, Copper Flotation, Iron + `tsf.flux` ledger | Solids `< 1e-4 t`, water `< 1e-4 m³` | Exact closure at every step | `< 1e-4 t`, `< 1e-4 m³` | ✅ PASS |
| Physical realism (geotechnical & hydrology) | Dry density, void ratio, entrained water, beach-pond split, freeboard guard | `ρ_d = 1.40 t/m³` (`1.2–1.6`), `e = 0.93` (`0.7–1.2`), entrained `0.344 m³/t` (`0.25–0.45`), `pond_z ≥ beach_z` | All within textbook tailings engineering ranges; plant halts & spillway protects before overtopping | 0 | ✅ PASS |
| Time-step convergence (halving `dt`) | `water_step_s = 3600, 1800, 900 s` through 100 mm storm | Fine delta ≤ coarse delta, `< 1e-4 m³` closure | Smooth convergence, zero drift | `< 1e-4 m³` | ✅ PASS |
| Extreme drought (365 d), 100-yr storm & 22-yr (8,040 d) multi-raise run | `arid_desert`, `monsoon_tropical`, `temperate_seasonal` (+5 m raises) | Zero NaN, zero negative pond, `FB ≥ min_freeboard`, `< 1e-3` closure | 22+ yr run closed cleanly; SVG plots generated | `< 1e-3 m³`, `< 1e-3 t` | ✅ PASS |
| Randomized property-based stress | 8 random trials (seeds × climates × `1k–12k t/d` × `0–120 mm` storms) | Zero NaN, zero negative storage, `< 1e-4` closure | All 8/8 trials closed cleanly | `< 1e-4` | ✅ PASS |

- **Instrumentation added in V9:** Added per-TSF cumulative `tsf.flux` ledger in `mine/water.py` & `mine/haulage.py` (persisted in `mine/save.py`) tracking every inflow/outflow (`slurry_water_in`, `rain_in`, `runoff_in`, `dewater_in`, `transfer_in`, `entrained_out`, `evap_out`, `seepage_out`, `reclaim_out`, `transfer_out`, `overflow_out`, `discharge_out`) so any external auditor or reference model can reconcile TSF storage independently.
- **Physical realism note for future refinement:** Evaporation currently applies across the full TSF footprint area (clamped by available pond volume so pond never goes negative); for detailed arid-climate pond-area modelling in a future civil-engineering pass, scaling evaporation by wet supernatant pool area vs. moist beach evaporation coefficient would be a natural upgrade.

---

## Stage V10 — Physical TSF Wet-Pool Evaporation & Site-Wide Water Network Robustness (`tests/verify/test_v10_site_water_network_robustness.py`)

**Upgrade Implemented (`mine/water.py`, `mine/haulage.py`, `pitcraft.toml`, `ASSUMPTIONS.md`):** Upgraded TSF evaporation from naive full-basin pan rate to physically grounded **wet supernatant pool (`1.0×`) + exposed moist tailings beach (`tsf_beach_evap_factor = 0.25×`)** using conical area-volume scaling (`A_wet = A * sqrt(V / (A * 1.6 m))`, `0 m²` when dry).

| Check | Scenario / Stress | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| Wet-pool vs. moist-beach TSF evaporation law | `100 × 80 m` TSF (`0%`, `25%`, `100%` ref vol; `10 mm/d` pan) | Dry `0.0 m³`; `25%` vol → `5,000 m²` eff area → `50.0 m³/d` (vs naive `80.0 m³`); full → `8,000 m²` | Exact match (`50.000000 m³`) | `< 1e-6 m³` | ✅ PASS |
| 5-year (1,830-day) full interconnected site water network | `copper_flotation` + Evap Pond + Water Pipe + Contact Pond `2.0 m` setpoint + Diversion Channel + 120 mm storm + Arid drought + TSF raises | Zero-discharge (`0.0 m³` river), zero negative ponds/NaN, site water & TSF flux vs `ReferenceTSFState` closed every 30 d | All 61 steps closed & matched reference | `< 1e-3 m³`, `< 1e-4 m` | ✅ PASS |
| Diversion channel 50% runoff cut & PAF/ARD lime stoichiometry | `8,000 m²` pad (`72.0 m³` gross runoff); `2 kt` unseg + `10 kt` seg PAF × `5 d` | `36.0 m³` diverted + `36.0 m³` runoff; `60.0 kg` acid neutralized by `44.4 kg` hydrated lime | `36.0 m³`, `60.0 kg`, `44.4 kg` | `< 1e-3` | ✅ PASS |
| Live Chromium V1–V7 HUD-vs-engine reconciliation & GPU budget | Headless Chromium (`1280×800`, SwiftShader) | Clock, cash, dug, P80, ticker & `100% dumps` rehab match `/api/state`; `0` NaN/console/CSP errors; `jsUpdateMsP95 <= 5.0 ms` | Reconciled across all stages; `jsUpdateMsP95=1.0ms`, `geometries=66`, `0` errors | `0` errors | ✅ PASS |

---

## Stage V11 — Geotechnical Slope Stability, Wall FoS & Pit Pushback Robustness (`tests/verify/test_v11_geotech_pushback_robustness.py`)

| Check | Scenario / Stress | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| Independent Culmann / Mohr-Coulomb planar wedge hand calc | Standard `70°/4 m`, steep `85°/0.5 m` (`40 m`), gentle `28°` | Exact OSA & Culmann FoS | Matches independent hand calc | `< 0.01` | ✅ PASS |
| Monotonic FoS sweeps (batter, berm, dewatering & pore pressure) | Batter `50°–85°`, berm `0–10 m`, `ru` dry vs wet | Flatter batter, wider berm, and lower `ru` monotonically raise FoS | Strictly monotonic after C⁰ fix | `0` | ✅ PASS |
| Live Wall FoS safety interlock & slope-flattening recovery | `88°/0 m` wet pit (`45 m`) → `60°/6 m` drained | Unstable `< 1.10` halts digging (`0.0 t`); redesign raises FoS `>= 1.30`, mining resumes | Halted cleanly, resumed cleanly (`0.0 t` mass err) | `< 1e-5 t` | ✅ PASS |
| Mid-run lateral pit pushbacks (N, S, E, W) | `10–15 m` pushbacks on operating pit | Exact bank-volume & mass conservation (`in_situ + blasted + removed + topsoil == design_m3`) | All 4 cardinal pushbacks closed | `< 1e-2 m³`, `< 1e-5 t` | ✅ PASS |

- **Real geotechnical bug caught & fixed during V11 (`mine/geotech.py`):** `culmann_fos()` previously had a discontinuous 0.60 FoS cliff across `alpha == phi + 0.5` where widening a catch berm from `4 m → 6 m` caused FoS to *drop* from `1.69 → 1.09`. Replaced with a C⁰-continuous extension from the Culmann boundary (`phi + 0.5`) plus additional frictional margin so flattening slopes or widening berms always monotonically increases FoS (`25/25` V11 + Phase 10/11 tests green).

---

## Stage V12 — Subsurface 3D Resource Estimation, Ore-Domain Metallurgy & Drill-Infill Robustness (`tests/verify/test_v12_subsurface_metallurgy_robustness.py`)

| Check | Scenario / Seed | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| Drillhole infill convergence & JORC class progression (`0 → 4 → 9 → 25` holes) | `AU-EASY-101` | `Insufficient → Inferred → Indicated → Measured`; strictly decreasing RMSE (`25h < 9h < 4h`); zero leakage outside support | `RMSE: 1.240 → 0.388 → 0.261 g/t`; `0.0` outside support | `0.0` | ✅ PASS |
| Cutoff grade-tonnage monotonicity & domain/metal reconciliation | `gold`, `copper`, `iron`, `gold_copper` (`true` & `drilled`) | Monotonic non-increasing tonnes, non-decreasing avg grade, `sum(domains) == tonnes`, metal reconciles | Exact monotonicity across all 4 deposits × 2 sources | `< 1.0 t` | ✅ PASS |
| Dynamic carving of mined blocks from 3D in-place resource | `gold_heap_leach` (48 h) | `in_place + mined == nz*ny*nx`, `mined_blocks` strictly increases | Exact partition & carved blocks | `0` | ✅ PASS |
| Ore-domain metallurgy penalties (Au sulfide on heap, Cu oxide on flotation, Fe < 52% dilution) vs. hand calc | `ProcessingPlant.process_multi()` + `compute_economics()` | Exact domain recovery (`0.82/0.20`, `0.88/0.35`), Fe silica tailings & price discount, exact metal closure | Exact hand-calc match | `< 1e-9` / `< $0.10` | ✅ PASS |
| Polymetallic Au-Cu simultaneous dual-metal conservation & revenue | 40% transition / 60% sulfide flotation | `r_au = 0.79`, `r_cu = 0.816`, closed Au & Cu ledgers & dual revenue | Exact match | `< 1e-9` / `< $0.05` | ✅ PASS |
| Seed-code round-trip & bit-for-bit BlockModel determinism | 4 deposits × 3 difficulties | Exact encode/decode + identical `Au`/`Cu`/`domains` grids | Identical | `0.0` | ✅ PASS |

- **Real geostatistics bug caught & fixed during V12 (`mine/subsurface.py`):** `interpolate_drillholes_idw()` previously averaged *all* drill samples inside the `95 m` search radius with no k-nearest-neighbor cap, causing dense infill grids (`25` / `81` holes) to suffer over-smoothing from distant barren holes (`RMSE` degraded `0.346 → 0.448` and peak grade dropped `5.75 → 4.78 g/t`). Capped each block's neighborhood to the `max_samples = 12` nearest samples via `np.argpartition` (standard JORC/NI 43-101 IDW practice), restoring strict convergence (`1.240 → 0.388 → 0.261 → 0.144 g/t` at `4 → 9 → 25 → 81` holes) with `32/32` V12 + subsurface + geology + plant + owner tests green.

---

## Stage V13 — Save/Load Round-Trip, Day-1 Restart & 30-Day Replay Integrity (`tests/verify/test_v13_save_restart_replay_integrity.py`)

| Check | Scenario / Seed | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| Lossless mid-run & mid-expansion save/load + 36 h continuation | `copper_flotation` (`monsoon_tropical`, `PF=0.36`, `queue_aware`, Mission 3, Blueprint `+3 m` TSF raise, `metal_rally`) | Bit-for-bit terrain, exact `tsf.flux`, campaign/dispatch/PF/events preserved; reloaded mine finishes trucks & `+3 m` TSF raise cleanly | Exact match & `0.0` post-reload mass/water drift | `< 1e-4 t` / `< 1e-3 m³` | ✅ PASS |
| Iron sub-spec silica dilution penalty across save/load | `iron_beneficiation` (`5,000 t @ 42% Fe < 52% spec`) | Exact `iron_revenue_penalty_usd`, `fe_revenue_usd` & `cash_balance_usd` preserved | Exact match | `< $0.02` | ✅ PASS |
| Day-1 rewind (`world.restart_simulation()`) fidelity | `copper_flotation` (`monsoon_tropical`, `PF=0.34`, `queue_aware`, `max_lifts=4`, `target_fb=3.0 m`, `+1` truck) | Terrain & operating ledgers reset to `t=0` while design, setpoints, climate, PF, dispatch & fleet CAPEX stay intact | Exact reset + clean post-rewind 12 h run | `< 1e-5 t` / `< 1e-4 m³` | ✅ PASS |
| 30-day unattended multi-system replay stability | `gold_heap_leach` (`monsoon_tropical` + living-mine news ticker) | Closed mass, Au metal & water ledgers every day for 30 days, zero NaN/Inf, calm non-stacking events | All 30 days conserved, `>= 1` event handled cleanly | `< 1e-4 t` / `< 1e-3 m³` | ✅ PASS |

- **Real serialization & rewind bugs caught & fixed during V13 (`mine/save.py`, `mine/world.py`):**
  1. `mine/save.py`: `ProcessingPlant.iron_revenue_penalty_usd`, `sim.powder_factor`, `sim.dispatch_mode`, `sim.dump_queue_s`, and campaign progression (`active_mission_id`, `unlocked_missions`, `mission_best_stars`, `active_scenario`, `expansion_actions_count`) were previously omitted on save/load (causing Iron cash balance jumps and lost mission/dispatch/Kuz-Ram state on reload); also initialized `sim._last_construction_t = t_now` on restore.
  2. `mine/world.py`: `restart_simulation()` previously dropped `dump.max_lifts`, `tsf.target_freeboard_m`, `wp.target_depth_m`, `climate_profile`, `powder_factor`, `dispatch_mode`, `availability_factor`, and campaign mission state on Day-1 rewind. All preserved cleanly with `16/16` V13 + save + restart + events + owner tests green.

---

## Stage V14 — Pit Shell Optimizer, Blueprint Mentor Rules & Contract Verification (`tests/verify/test_v14_optimizer_mentor_contracts.py`)

| Check | Scenario / Seed | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| Optimizer route economics (`cost_usd_t` & `default_recovery`) | `gold/cil`, `gold/heap_leach`, `copper/flotation`, `iron/beneficiation` | Exact match to `PROCESSING_ROUTES` (`$18/$7/$14/$6`, `0.92/0.82/0.88/0.90`) | Exact match across all 4 routes | `0.0` | ✅ PASS |
| 3D sloped-wall pit shell evaluation vs. independent bench loop & slope-cone monotonicity | `AU-EASY-101` (`75°/2m` vs `58°/6m`) | Exact ore/waste/revenue/cost/net value match; flatter cone `<` steeper cone rock volume | Exact hand-calc match; flatter cone strictly smaller | `< $1.00` / `< 1.0 t` | ✅ PASS |
| Nested RF 0.65 / RF 1.0 shells & 8-point Lane NPV cutoff curve | `AU-EASY-101`, `CU-EASY-404`, `FE-STD-303` | Positive bounded shells; monotonic non-increasing ore & non-decreasing grade; optimal NPV == curve max | Exact across all 3 commodities | `0.0` | ✅ PASS |
| All 6 Blueprint Mentor rules, deduction/grade math & one-tap fix execution | `AU-EASY-101` + `sample` DEM | All 6 rules (`ore_sterilization`, `tsf_sizing`, `haul_road_grade`, `storm_hydrology`, `geotech_fos`, `closure_rehab`) triggered; exact score/grade; fixes execute cleanly | All 6 triggered & fixes executed (`ok=True`) | `0` | ✅ PASS |
| Tool registry & `/api/tool` unknown-tool HTTP 400 contract | `TOOL_SPECS` vs `TOOLS` + Django test client | 100% callable specs; clean HTTP 400 with restart hint on unknown tool | Exact match | `0` | ✅ PASS |

- **Real optimizer bug caught & fixed during V14 (`mine/optimize.py`):** `_economic_params()` previously looked up `rspec.get("unit_cost_usd_t", ...)` instead of `PROCESSING_ROUTES`' actual key `"cost_usd_t"`, and always used `[plant].recovery = 0.92` from `pitcraft.toml` even on non-CIL routes — causing Iron (`$6/t`) and Heap Leach (`$7/t`) pit shells and Lane cutoff curves to be overcharged at `$18/t` (3× too high!). Fixed to read `rspec["cost_usd_t"]` and route-specific `default_recovery` (`25/25` V14 + Mentor + tools + owner tests green).

---

## Stage V15 — Real DEM Terrain, 3D Auto-Router, Pad/Road Earthworks & Repose Dump Geometry (`tests/verify/test_v15_dem_autoroute_earthworks_robustness.py`)

| Check | Scenario / Seed | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| DEM `.asc`/`.npy`/`.npz` loaders, N→S flip, nodata fill & bilinear bounds | Synthetic `3×3` `.asc` w/ `-9999` + `.npy`/`.npz` | Exact SW/NE corners, median nodata fill (`120.0`), zero NaN, bounded `[min, max]` | Exact match | `< 1e-6 m` | ✅ PASS |
| Pad grading (`grade_pad`) exact mean elevation, balanced cut/fill & neighbor protection | Linear `12%` ramp (`100 + 0.12x`) + excluded rect | `pad_z = 109.6 m`, `volume_change = 0.0 m³`, cut/fill == cell deltas, neighbor untouched | Exact match | `< 0.2 m³` | ✅ PASS |
| Road corridor grading (`grade_road_corridor`) longitudinal `<=10%` clamp, symmetry & T-junction protection | `+10 m` Gaussian knoll (`>20%` flanks) fwd vs rev + branch | Post-grade `<= 10.0%`, fwd/rev identical (`< 0.5 m³`, `< 0.01 m`), parent trunk untouched | Exact match | `< 0.5 m³` | ✅ PASS |
| Valley DEM (`sample_valley.asc`) auto-router + trunk-and-branch T-junctions + Mentor check + 8 h haulage | Pit, Waste Dump, Stockpile, Topsoil, blocking Pond | Zero obstacle clipping, `max_route_grade_pct <= 10.0%` (`8.49%`), zero Mentor grade warnings, closed mass/volume/water | `8.49%`, `0` Mentor warnings, `0.0` errors | `< 1e-5 t` / `< 1e-4 m³` | ✅ PASS |
| Steep `25 m` cliff detour smooth pass | Synthetic vertical cliff w/ north ramp pass | Detours cleanly via north pass (`max_y > 310`), `<= 20` pts, post-grade `<= 10.0%` (`9.2%`) | `7` pts, `9.2%` | `0` | ✅ PASS |
| Multi-lift `37°` repose dump + apex guardrail + lateral/lift expansion + reclaim on DEM | `70×60 m` pad on `sample_valley.asc` | Rejects 4th lift above `22.6 m` apex; north `+20 m` expansion unlocks 4th lift with zero teleporting; exact `volume_change == placed_loose_m3` | Exact conservation across place/expand/reclaim | `< 1e-2 m³` | ✅ PASS |
| `RoadNetwork` T-junction splitting & Dijkstra symmetry | Trunk + mid-segment snap + diagonal | Exact `220.0 m` shortest path, `dist(a,b) == dist(b,a)` | Exact match | `< 1e-9 m` | ✅ PASS |

- **Real civil/terrain engineering bugs caught & fixed during V15 (`mine/autoroute.py`, `mine/terrain.py`, `mine/tools.py`):**
  1. `mine/autoroute.py`: A* previously had a 3× step discontinuity at `grade == max_grade` (`4.0 → 12.0`) and zero heading-change penalty, creating un-drivable 10 m accordion sawtooth zigzags and duplicating parallel switchbacks on `sample_valley.asc` (`max_route_grade_pct = 20.89%`, triggering Blueprint Mentor warnings immediately after using Mentor's own "Auto-Route Smoother Roads" fix!). Replaced with a C⁰-continuous grade penalty, switchback turn penalty, obstacle-safe micro-hairpin smoothing, and true trunk-and-branch T-junction routing (saving >300 m of redundant road).
  2. `mine/terrain.py` & `mine/tools.py`: `grade_road_corridor()` previously used only a 5-point moving average without enforcing longitudinal `max_grade`, used nearest-sample quantization (causing 49 m³ reversal asymmetry), and stamped circular end-caps over parent trunk roads at T-junctions. Added symmetric convex forward/backward Lipschitz `<= max_grade` projection, sub-segment linear elevation interpolation (exact `< 0.5 m³` reversal symmetry), end-cap half-plane clipping, and `exclude_segments` protection for already-graded parent roads — dropping Valley DEM auto-routed `max_route_grade_pct` from **`20.89% → 8.49%`** with zero Blueprint Mentor warnings (`44/44` V15 + DEM + autoroute + roads + terrain + mentor + owner tests green).

---

## Stage V16 — Multi-Excavator Fleet Stress, Conveyor/Pipeline Gating & Living-Mine Feedback (`tests/verify/test_v16_fleet_gating_events_robustness.py`)

| Check | Scenario / Seed | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| Physical plant connection gating (`needs_conveyor` → `needs_pipeline` → `running`) | `AU-EASY-101` bare build | `0.0 t` processed while missing conveyor or slurry pipeline; clean unlock + mass/water closure once linked | Exact state progression & `0.0` balance drift | `< 1e-4 t` / `< 1e-3 m³` | ✅ PASS |
| Heavy fleet stress (`+2` EX, bucket upgrade, `12` trucks, `queue_aware`) + `fleet_overtrucked` advisor | `iron_beneficiation` + `gold_heap_leach` | Exact CAPEX delta, `0.0` mass/volume/water errors across 4×3 h steps; 1 EX + 10 trucks raises `fleet_overtrucked` with Cause/Effect/Fix | Exact match & alert emitted | `< 1e-5 t` / `< 1e-4 m³` | ✅ PASS |
| Stockpile `80%` throttle, `100%` halt & `< 96%` resume hysteresis + `< 4 h` low-feed & starvation | `copper_flotation` | `85% → dump_high`, `100% → dump_full`, `98% → still halted`, `92% → resumed`, `2 h → mill_low_feed_1`, `0 t → mill_starved_1` | Exact hysteresis & alert states | `0` | ✅ PASS |
| All 5 Phase 18A Living Mine events (`metal_rally`, `metal_dip`, `fuel_spike`, `cloudburst`, `truck_breakdown`) | `gold_heap_leach` | Honest revenue/OPEX/cutoff/dispatch/dewatering/storm effects & exact expiration back to `1.0×` | All 5 verified, `0.0 m³` storm closure | `< 1e-4 m³` / `< $1.00` | ✅ PASS |

- **Real operational event bug caught & fixed during V16 (`mine/haulage.py`, `tests/test_phase18a_news_events.py`):** `respond_market_event()` for `cloudburst` Option A (*"Pre-Emptive Dewatering Surge — Force Pit Dewatering ON"*) previously set a nonexistent attribute `self.dewater_pit = True` instead of the real hydrology switch `self.dewatering_on = True`, so choosing pre-emptive dewatering during a cloudburst silently left pit dewatering OFF! Fixed to `self.dewatering_on = True` and updated the Phase 18A test to assert the real `dewatering_on` flag (`11/11` V16 + Phase 18A + owner tests green).

---

## Stage V17 — Campaign Missions (M1–M4), Starter Scenarios & Live Star-Scoring Integrity (`tests/verify/test_v17_campaign_missions_robustness.py`)

| Check | Scenario / Seed | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| Live `sim.stats()` metric completeness & real `wall_fos` enforcement | `AU-EASY-101` (`84°/0.5m` unsafe vs `58°/6m` safe) | All 16 mission keys present; unsafe pit (`FoS < 1.30`) fails M1/M2/M4 Star 3; safe pit (`FoS >= 1.30`) passes | Exact match | `0` | ✅ PASS |
| All 4 missions `0/1/2/3★` rubrics, `M1 → M2 → M3 → M4` unlock chain & `best_stars` high-water mark | Isolated `tmp_path` progress JSON | Failed Star 1 → `0★` & locked; passing unlocks next; lower re-score keeps higher `best_stars` | Exact `[3, 2, 3, 3]` & all 4 unlocked | `0` | ✅ PASS |
| All 3 commodity starter scenarios 48 h launch, milling, revenue & conservation | `gold_heap_leach`, `copper_flotation`, `iron_beneficiation` | Exact deposit/route, `CAPEX > 0`, `ore_processed > 0`, `revenue > 0`, closed mass & water | All 3 pass cleanly | `< 1e-4 t` / `< 1e-3 m³` | ✅ PASS |
| All 4 campaign missions clean launch configuration | `M1–M4` | Exact `seed_code`, `climate_profile`, `budget_usd`, `zero_discharge=True`, `blueprint.mode=True`, `$0` initial CAPEX | Exact match across all 4 | `0.0` | ✅ PASS |

- **Real campaign-scoring bug caught & fixed during V17 (`mine/missions.py`):** `evaluate_mission()` previously read `stats.get("pit_wall_fos", 2.0)` whereas live `MineSim.stats()` emits `"wall_fos"` — causing Missions 1, 2, and 4 Star 3 safety checks to silently default to `FoS = 2.0` and award the safety star even on failing pit walls (`wall_fos < 1.30`)! Fixed to read `stats.get("wall_fos")` first (with fallback to `pit_wall_fos` for unit-test compatibility), verified with `15/15` V17 + Phase 15 + owner tests green.

---

## Stage V18 — Typed Command Parser, AI Agent Tool-Use Harness & Web API Security (`tests/verify/test_v18_commands_agent_security_robustness.py`)

| Check | Scenario / Seed | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| Typed command parser lifecycle & 13 malformed/adversarial inputs | `demo` scenario | All core commands work; zero unhandled exceptions on bad quotes, NaN, out-of-range args | Clean string replies for all 13 bad inputs | `0` | ✅ PASS |
| AI Agent tool-use loop, bad-tool recovery, `max_turns` cap & zero geology spoiler leakage | `AU-EASY-101` + fake Anthropic client | Hidden zone names/peaks absent from `describe_mine` & prompt; invalid tool returns `ok=False`; infinite loop stops at `max_turns=2` | Exact match | `0` | ✅ PASS |
| Web API security headers, CSRF 403, non-dict JSON (`[]`/`123`/`null`), NaN/Inf & DEM magic rejection | All 7 POST endpoints + `/api/orebody` + `/api/dem/upload` | Strict CSP/nosniff/Referrer/COOP; `35/35` malformed POSTs return HTTP 400 (zero 500s); NaN/Inf & spoofed DEMs return 400; CSRF blocks with 403 | All pass cleanly | `0` | ✅ PASS |

- **Real API robustness bugs caught & fixed during V18 (`web/views.py`):**
  1. `api_tick()` and `api_command()` previously called `.get(...)` on `json.loads(...)` without checking `isinstance(body, dict)`, raising `AttributeError` (HTTP 500) on valid non-dict JSON bodies (`[]`, `123`, `null`).
  2. `api_tick()`, `api_click()`, and `api_orebody()` previously accepted `NaN` / `Infinity` (and `bool` for `real_dt`) without `math.isfinite()` validation. Fixed all 4 endpoints to return clean HTTP 400 (`18/18` V18 + agent + CSP + rate-limit + owner tests green).

---

## Stage V19 — Full-Suite Release Security, 6-Stage Modeler Visual Audit & 3D Laptop-GPU Perf Gate (`release_security_audit.py` + `modeler_audit.mjs` + `test_3d_experience_perf.mjs`)

| Check | Scope | Expected / Budget | Observed | Result |
|---|---|---|---|---|
| Release security & dependency audit | `scripts/release_security_audit.py` | Zero tracked `.env` secrets, pinned `requirements.txt` | Clean (`6` direct packages, `0` secrets) | ✅ PASS |
| 6-Stage Modeler Journey & 3D Visual Physics Audit | `scripts/modeler_audit.mjs` | Zero overlaps/buried equipment/console errors, exact Day 1 rewind | `Day 3: 188,239 t dug`, `100%` above grade, `0` errors | ✅ PASS |
| 3D Experience & Laptop-GPU Perf Audit + Preview Refresh | `scripts/test_3d_experience_perf.mjs` | `jsUpdateMsP95 <= 5.0 ms`, `drawCalls <= 420`, `triangles <= 450k`, `geometries <= 300`, `0` errors | `jsUpdateMsP95 = 0.5 ms`, `geometries = 38` (was `393`!), `mass_err = -2.4e-8 t`, `water_err = -3.3e-10 m³`, `demo.webm` (675 KB) + `latest.png` refreshed | ✅ PASS |

- **Real Three.js WebGL GPU geometry leak caught & fixed during V19 (`web/static/web/js/app.js`):**
  1. `box(w, h, d, m, x, y, z)` previously allocated a new `THREE.BoxGeometry(w, h, d)` on every call (~200+ static boxes across trucks, excavators, plants, and site props), AND `removeExcavator()`, `clearTopsoilCrew()`, `clearEquipment()`, `updateTopsoilCrewTargets()`, and `setTargets()` called `scene.remove(obj)` without disposing geometries — pushing WebGL `geometries` to **`393`** (failing the `<= 300` leak budget).
  2. Switched `box()` to share a single `UNIT_BOX_GEO` (`userData.shared = true`, scaled via `b.scale.set(w, h, d)`, keeping `load` on its own unscaled geometry), guarded `removeGroup()` against disposing shared geometries, and routed all equipment/topsoil-crew teardown through `removeGroup(obj, false)` — cutting WebGL geometries **10.3×** from **`393 → 38`** (`30` during construction, `38` during full operations) with zero visual regressions verified in rendered screenshots.

---

## Stage V20 — WCAG 2.1 AA Accessibility, Landmark/Label Parity & Static Asset Hygiene (`tests/verify/test_v20_a11y_and_contracts.py`)

| Check | Scope | Expected | Observed | Result |
|---|---|---|---|---|
| HTML5 landmarks, `lang="en"`, unique DOM IDs & CSP importmap nonce | Rendered `/` response | `<main>`, `<header>`, `<nav>`, `role="dialog"`, `0` duplicate IDs, `0` inline `on*=` handlers | All pass cleanly | ✅ PASS |
| 100% accessible names across all `<button>`, `<input>`, `<select>`, `<textarea>` controls | `web/templates/web/index.html` (`137` buttons, `55` form controls) | `0` unlabeled controls | `0` unlabeled (fixed `6` subsurface sliders + `#cmd` input) | ✅ PASS |
| Keyboard `:focus-visible` & light/dark CSS theme tokens + 6-stage `modeler_audit.mjs` | `web/static/web/css/app.css` + headless Chromium | Visible focus ring, theme parity, `0` console/layout errors | Passed (`7/7` pytest + `6/6` modeler audit) | ✅ PASS |

- **Real WCAG 2.1 AA accessibility & Phase 13E additions during V20 (`web/templates/web/index.html`, `web/static/web/js/app.js`, `mine/water.py`, `web/views.py`):** Upgraded `#view` from `<div>` to `<main id="view" aria-label="3D Mine Simulation Viewport">`, added `aria-label` attributes to the 5 subsurface 3D sliders and `#cmd` input (100% coverage across 192 controls), wired `Escape`-key dismissal for all 7 modals/dialogs + pinned inspector, and added `GET /api/export/water.csv` exporting the closed site water balance (`< 1e-3 m³` error), TSF/pond states, and 12-month climate curves (`8/8` V20 + CSP + owner checks + `6/6` `modeler_audit.mjs` green).

---

## Stage V21 — 3-Pillar Mine Engineering Report & Export Determinism (`tests/verify/test_v21_report_and_determinism.py`)

| Check | Scope | Expected | Observed | Result |
|---|---|---|---|---|
| `GET /api/export/report.md` 3-pillar & Geotech/Mentor telemetry parity | `copper_flotation` (24 h) | HTTP 200 `text/markdown`, all 5 sections, exact `tonnes_dug`, `cash_balance_usd`, `wall_fos`, `0.000000 t` mass & `0.000000 m³` water residuals | Exact match | ✅ PASS |
| Bit-for-bit export determinism across independent runs | `gold_heap_leach` (18 h) | Byte-identical `report.md`, `water.csv`, and `economics.csv` across two fresh `World` instances | `rep1 == rep2`, `wat1 == wat2`, `eco1 == eco2` | ✅ PASS |

---

## Stage V22 — Kuz-Ram Blasting, Scope 1/2 Energy & Carbon Ledger & Export Key Parity (`tests/verify/test_v22_energy_blast_and_export_parity.py`)

| Check | Scope | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| Kuz-Ram PF clamping (`0.12..0.60 kg/t`) & monotonicity | `0.05 → 0.95 kg/t` sweep | Higher PF → finer P80/X50, higher mill mult, lower kWh/t mult | Strictly monotonic across all 6 steps | `0` | ✅ PASS |
| Scope 1 (diesel + ANFO) & Scope 2 (grid kWh) ledger vs. hand calc | All 4 routes (`cil`, `flotation`, `beneficiation`, `heap_leach`) + `8%` grade | Exact diesel, kWh, Scope 1, Scope 2, total CO₂e & zero-tonnes safety | Exact match across all 4 routes | `< 0.2 L` / `< 0.05 t CO₂e` | ✅ PASS |
| Live non-zero `diesel_total_l`, `plant_kwh` & CO₂e export parity | `copper_flotation` (24 h) → `economics.csv` & `report.md` | Exact match to live `sim.stats()` | Exact non-zero parity | `< 0.2 L` | ✅ PASS |

- **Real export key-mismatch bug caught & fixed during V22 (`mine/plant.py`, `mine/report.py`):** `export_economics_csv()` and `build_engineering_report_md()` previously looked up `diesel_litres` and `electricity_kwh` instead of `sim.stats()`'s actual keys `diesel_total_l` and `plant_kwh`, silently exporting `0` L diesel and `0` kWh electricity while reporting non-zero CO₂e. Fixed both exporters and verified exact non-zero parity (`14/14` V22 + V21 + V20 + owner checks green).

---

## Stage V24 — Full-Suite Regression & Timing Audit (`feat/pitcraft-next-after-1221`)

- **Full pytest suite (`pytest --durations=10 -q`):** `100%` pass (`0` failures across all Phases 1–18, Stages V1–V22, and `tests/test_my_checks.py`; slowest test `test_v9_independent_reference_model` at `54.3 s`; V20–V22 all `< 3 s` each).
- **Browser & Visual Gates:** `pillar4_gui_audit.mjs` (`6/6` Desktop/Tablet/Phone × Dark/Light + `3/3` commodity journeys, `0` errors) and `modeler_audit.mjs` (`6/6` stages, `0` errors) all green.

---

## Stage V23 — Road/Pipe Rerouting CAPEX & Route-Sync, Route Profile & Dev Inbox (`tests/verify/test_v23_reroute_capex_and_inbox_robustness.py`)

| Check | Scope | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| Haul-road reroute (`staged_blueprint=True` & `False`) active `sim.route` update & single CAPEX delta | Pit + Dump dogleg reroutes (`+45 m` & `+93 m`) | `sim.route.length == new_len`; `ΔCAPEX == estimate_road_capex_usd(ΔL)` (no 2× double-count) | Exact match | `< $5.00` | ✅ PASS |
| Water-pipe reroute bounds/NaN validation & single CAPEX delta | Pit + Pond pipe reroute + 4 invalid payloads | Out-of-bounds/NaN/malformed rejected (`ok=False`); `ΔCAPEX == estimate_water_pipe_capex_usd(ΔL)` | Exact match | `< $5.00` | ✅ PASS |
| `Route.travel_profile()` degenerate zero-length & sloped reversal invariants | Zero-length polyline + `+8%` bent ramp | `0.0 s` on zero-length; `elev_gain(fwd)-elev_gain(rev) == z1-z0`; symmetric `max_grade`; `t_up > t_dn > t_flat` | Exact match | `< 0.1 m` | ✅ PASS |
| `mine/inbox.py` persistence, partial `mark_all_read` & corrupt JSONL resilience | Isolated `tmp_path` inbox | Empty rejected, unknown category sanitized, corrupt/non-dict lines ignored, `up_to_id=1` marks only ID 1 | Exact match | `0` | ✅ PASS |

- **Real rerouting & CAPEX accounting bugs caught & fixed during V23 (`mine/haulage.py`, `mine/tools.py`):**
  1. `mine/haulage.py` & `mine/tools.py`: Completing a `road_reroute` (staged Blueprint or immediate) replaced `layout.roads` without updating `sim.route` (`self._resolve_route()`), leaving trucks and `route_grade_metrics()` on the old deleted polyline. Fixed both paths to refresh `sim.route` immediately.
  2. `mine/haulage.py` & `mine/tools.py`: Both `road_reroute` and `pipe_reroute` added `capex_delta` to `earthworks_capex_usd` even though `compute_layout_capex()` already prices the updated `layout.roads` / `layout.water_pipes` length — double-counting every reroute extension 2×! Removed the duplicate `earthworks_capex_usd` addition.
  3. `mine/tools.py`: Added map-bounds and finite-number (`math.isfinite`) waypoint validation to both `reroute_haul_road()` and `reroute_water_pipe()` (`9/9` V23 + Phase 13D + owner checks green).

---

## Stage V25 — Multi-Pit, Multi-Plant & Multi-TSF Concurrent Operations (`tests/verify/test_v25_multi_facility_operations_robustness.py`)

| Check | Scope | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| Multi-pit governing minimum `wall_fos` | Pit 1 safe (`60°/5m`) + Pit 2 unsafe (`84°/0.5m`, `40 m`, un-dewatered) | `sim.stats()["wall_fos"]` equals Pit 2 (`< 1.30`) & fails M1 Star 3; flattening Pit 2 restores `>= 1.30` | Exact governing minimum | `0` | ✅ PASS |
| Concurrent 2-Plant (`heap_leach` 6 kWh/t + `cil` 26 kWh/t) + 2-TSF milling, Scope 2 electricity & conservation | `AU-EASY-101` (24 h, `10 kt` per stockpile) | Both plants mill independently; only CIL discharges solids to TSF 1; `plant_kwh == (pl1*6 + pl2*26)*e_mult`; closed mass/water/solids/cash | Exact weighted `plant_kwh` & closure | `< 1.5 kWh` / `< $0.15` | ✅ PASS |
| Independent 2-TSF freeboard interlock isolation | Plant 1 → TSF 1 (`0.25 m` FB) & Plant 2 → TSF 2 (`15 m` FB) | Plant 1 halts (`tsf_full_halt`, `0 t`), Plant 2 stays `running` (`> 800 t`), closed water balance | Complete isolation | `< 1e-3 m³` | ✅ PASS |

- **Real multi-facility bugs caught & fixed during V25 (`mine/haulage.py`, `mine/energy_blast.py`):**
  1. `mine/haulage.py:stats()`: Previously evaluated `wall_fos` only on `self.pit` (Pit 1), hiding an unsafe second pit (`FoS < 1.30`) behind a safe first pit. Now evaluates all pits and reports the governing site-wide minimum `wall_fos`.
  2. `mine/energy_blast.py` & `mine/haulage.py:energy_and_blast_metrics()`: Previously multiplied total site `ore_processed_t` by Plant 1's route intensity (`6 kWh/t` heap leach) even when a 2nd CIL/Flotation plant (`26 kWh/t`) ran alongside it (underestimating Scope 2 electricity up to 3×). Added `plant_ore_by_route` weighting across all active plants.
  3. `mine/haulage.py:_advance_plant()`: Aligned fallback `copper_price_usd_t` (`9120.0 → 9000.0`) with `mine/plant.py` and `pitcraft.toml` (`19/19` V25 + V22 + V11 + owner checks green).

---

## Stage V26 — Mine-Life Time-Series CSV Export (`tests/verify/test_v26_timeseries_export.py`)

| Check | Scope | Expected | Observed | Result |
|---|---|---|---|---|
| `GET /api/export/timeseries.csv` monotonicity & per-row cashflow closure | `copper_flotation` (48 h, 8+ points) | HTTP 200 `text/csv`, monotonic `t_h`/`tonnes_dug`, `day == t_h/24`, `cf == rev - opex - capex`, positive `min_tsf_freeboard_m` for `t_h > 0` | Exact match across all rows (`<= $5` rounding) | ✅ PASS |
| Bare-ground Day-1 & legacy `cashflow_history` backward compatibility | Fresh `World` + legacy 6-key dict | Clean 1-row CSV, `0.0` dug, blank TSF freeboard | Exact match | ✅ PASS |

---

## Stage V27 — MineLayout Connectivity/Telemetry, Config Deep-Merge & SimTracer Integrity (`tests/verify/test_v27_layout_config_trace_robustness.py`)

| Check | Scope | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| `conveyor_telemetry()` during `running`, `tsf_freeboard_throttle`, `low_feed`, combined & halted | `4,000 t/d` CIL conveyor | `100%` (`4k`), `50%` (`2k`), `75%` (`3k`), `37.5%` (`1.5k`), `0%` (`0`) + proportional belt speed | Exact match across all 7 states | `< 0.2 t/d` | ✅ PASS |
| `MineLayout` rim-node route fallback, ore-only conveyor filter & sorted `to_dict()` IDs | Out-of-order IDs `(3, 1, 2)` | `[1, 2, 3]` sorted IDs, `70.0 m` rim route, waste conveyor filtered out | Exact match | `< 1e-6 m` | ✅ PASS |
| `config.merged()` recursive deep-merge, immutability, `bucket_payload_t()` & `pitcraft.toml`↔`ASSUMPTIONS.md` parity | 2-level nested overrides + full TOML scan | Zero shared mutable refs, exact bucket payload, `0` undocumented TOML keys | `0` missing keys | `0.0` | ✅ PASS |
| `SimTracer` JSON/CSV round-trip & monotonicity helpers | `gold_heap_leach` (4 × 3 h steps) | Finite JSON/CSV rows, monotonic `dug_t`/`sim_time_s`, `< 1e-4 t` mass / `< 1e-3 m³` water | Exact match | `< 1e-4` | ✅ PASS |

- **Real bugs caught & fixed during V27 (`mine/layout.py`, `mine/config.py`):**
  1. `mine/layout.py:conveyor_telemetry()`: Previously reported `0 t/d`, `0 m/s`, and `0 kW` whenever a plant was in `tsf_freeboard_throttle` (`50%` active rate), and ignored `low_feed` (`75%` slurry turndown). Fixed to compute the exact effective multiplier (`0.5` × `0.75`) for rate, belt speed, and power.
  2. `mine/layout.py:to_dict()`: Sorted `pits` and `dumps` by ID to match all other layout collections for deterministic JSON output.
  3. `mine/config.py:merged()`: Replaced 1-level shallow `.update()` with recursive `_deep_merge()` + `copy.deepcopy()` so multi-level overrides merge cleanly without sharing mutable lists/dicts (`20/20` V27 + roads + owner checks green).

---

## Stage V28 — Blueprint `dt`-Invariance, Stage 5 Expansion CAPEX Honesty, Save Security & World Guards (`tests/verify/test_v28_construction_save_world_robustness.py`)

| Check | Scope | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| `BlueprintPlan.step(dt_s)` leftover-time carryover invariance | `dt = 600 s` vs `3,600 s` vs `50,000 s` over 4-stage schedule | Identical completion status, exact `duration_s`, `capex_spent == capex_usd`, zero early unlocks | Identical across all 3 step sizes | `< $0.01` / `0 s` | ✅ PASS |
| Stage 5 progressive & permanent `1×` CAPEX (TSF raise, dump lift, PAF `dump_extension`) | `copper_flotation` + PAF dump extension | Monotonic progressive CAPEX burn while building; exact `1×` total delta on completion (no 2× PAF double-count) | Exact `1×` CAPEX across all 3 expansions | `< $5.00` | ✅ PASS |
| `mine/save.py` filename sanitization, path-traversal defense & missing-save guard | Traversal/XSS strings + missing save | Strictly safe slugs, empty rejected, missing load raises `FileNotFoundError` | Exact match | `0` | ✅ PASS |
| `World` tick/pause/speed clamping & `add_click` finiteness/FIFO cap | Speed bounds `[0.25, 10000]`, paused tick, NaN/Inf & 12 clicks | Clamped speeds, paused `tick()` no-op, NaN/Inf rejected, 10-click FIFO cap | Exact match | `0` | ✅ PASS |

- **Real construction & CAPEX accounting bugs caught & fixed during V28 (`mine/construction.py`, `mine/haulage.py`, `mine/tools.py`):**
  1. `mine/construction.py:BlueprintPlan.step()`: Previously discarded leftover seconds whenever a task finished mid-step, making multi-stage construction schedules drift with step size `dt_s`. Added exact per-lane (`core` + `expansion`) leftover-time carryover so schedules are strictly `dt`-invariant.
  2. `mine/construction.py:building_and_early_works_capex_spent_usd()`: Previously omitted `STAGE_EXPANSION` tasks while `status == "building"`, making Stage 5 expansion CAPEX jump abruptly at 100% instead of burning progressively during construction.
  3. `mine/tools.py` & `mine/haulage.py:_advance_construction()`: Completing a PAF `dump_extension` previously added `task.capex_usd` to `earthworks_capex_usd` even though `compute_layout_capex()` automatically reprices PAF dump footprint area once `d.rect` expands — double-counting PAF extension CAPEX 2×! Tagged PAF `dump_extension` payloads with `repriced_in_layout=True` and skipped the duplicate `earthworks_capex_usd` charge (`15/15` V28 + V2 + V23 + Phase 14 + owner checks + `6/6` `modeler_audit.mjs` green).

---

## Stage V29 — Complete Engineering Lab Bundle ZIP & Export Link Integrity (`tests/verify/test_v29_export_bundle_and_hygiene.py`)

| Check | Scope | Expected | Observed | Result |
|---|---|---|---|---|
| `GET /api/export/bundle.zip` deterministic ZIP & byte-for-byte parity | `copper_flotation` (18 h) vs. all 4 standalone endpoints | HTTP 200 `application/zip`, identical repeated ZIP bytes, all 4 files (`report.md`, `water.csv`, `economics.csv`, `timeseries.csv`) byte-identical | Exact match | ✅ PASS |
| All `/api/export/*` links in rendered `/` HTML resolve HTTP 200 | Full `File` menu + Water Diagram links (`5` endpoints) | Every link returns HTTP 200 & non-empty body | `5/5` HTTP 200 | ✅ PASS |

---

## Stage V30 — DEM Drillhole & 3D IDW Elevation Alignment, Topsoil Stripping & Blasting Lifecycle (`tests/verify/test_v30_dem_subsurface_topsoil_blast_robustness.py`)

| Check | Scope | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| Valley & ridge DEM drillhole assay elevation alignment | `sample` Valley DEM (`89.5–129.8 m`, `bm.ground_elevation_m = 129.78 m`) | Every interval `z_mid == collar_z - d_mid < collar_z`, exact `grade_at`, `domain_at`, `is_paf_at` match | Exact match across valley, ridge & ore zones | `< 0.02 m` / `< 0.002 g/t` | ✅ PASS |
| 3D IDW elevation alignment & DEM infill convergence (`4 → 9 → 25` holes) | `sample` Valley DEM mineralized ROI | Strict `RMSE(25) < RMSE(9) < RMSE(4)`; valley block 7.5 m below collar supported & `< 0.35 g/t` err | Strict convergence & accurate valley block | `< 0.35 g/t` | ✅ PASS |
| Mixed `strip_topsoil_step` + `lane_band` + `strip_topsoil` & live crew windrow flush | Unit pit + full `AU-EASY-101` mine | Zero double-stripping (`v1+v2+v3 == area*h`), `0.000 t` progressive & post-flush mass/volume error | Exact closure | `< 0.01 t` / `< 1e-3 m³` | ✅ PASS |
| Free-dig OB (0 ANFO) + `blast_strip` (`PF=0.22`) + `blast_pit` (`PF=0.38`) reconciliation | `AU-EASY-101` Bench 1 → Bench 2 | `0 kg` ANFO & `$0` on OB; exact `explosives_kg`, `blasting_cost_usd`, Scope 1 ANFO CO₂e delta & pit bank volume | Exact match | `< 0.015 t CO₂e` / `< $0.05` | ✅ PASS |

- **Real geology, subsurface, and topsoil bugs caught & fixed during V30 (`mine/geology.py`, `mine/subsurface.py`, `mine/terrain.py`, `mine/haulage.py`):**
  1. `mine/geology.py:BlockModel.sample_drillhole()` & `mine/haulage.py:drill_hole()`: Previously hardcoded `z_mid = self.ground_elevation_m - d_mid` with no `collar_z` argument. On sloped/valley DEMs (`sample_valley.asc`, `ground_elevation_m = 129.78 m`), valley drillholes (`collar_z = 110.4 m`) sampled **19.4 m up in mid-air above the valley floor** (reporting `0.968 g/t` instead of `4.213 g/t` at `[0–5 m]`)! Added `collar_z` support and passed `self.terrain.height_at(x, y)` from `MineSim.drill_hole()`.
  2. `mine/subsurface.py:interpolate_drillholes_idw()`: Previously mapped drill samples using collar-relative depth `0.5*(from_m + to_m)` instead of elevation-relative `ground_elevation_m - iv["z_mid"]`, floating valley drill assays 15–35 m above terrain in 3D IDW. Fixed to use `z_mid` (bit-for-bit identical on flat ground; exact 3D elevation alignment on DEMs).
  3. `mine/terrain.py:Pit.strip_topsoil_step()`: Previously failed to record stripped cells in `self.topsoil_cell_done`, allowing double-stripping if mixed with `strip_topsoil_lane_band()` or `strip_topsoil()`. Fixed to check and update `topsoil_cell_done`.
  4. `mine/haulage.py:_resolve_topsoil_route()` & `strip_topsoil()`: Previously raised `ValueError("Topsoil has already been stripped")` if `strip_topsoil()` was called to flush an active progressive windrow/truck haul after dozers finished clearing the pit cells. Allowed `allow_active_flush=True` so `strip_topsoil()` cleanly flushes remaining windrow/truck mass to the Topsoil Pile with `0.0 t` loss (`50/50` V30 + V12 + V15 + geology + subsurface + terrain + owner checks + `6/6` `modeler_audit.mjs` green).

---

## Stage V31 — Full Post-Release Regression Gate (`feat/pitcraft-next-after-1221`)

- **Complete pytest suite (`pytest -q`):** `100%` pass (`0` failures across all `422` tests spanning Phases 1–18, Stages V1–V30, and `tests/test_my_checks.py`).
- **Pillar-4 Cross-Viewport & Commodity GUI Audit (`scripts/pillar4_gui_audit.mjs`):** `6/6` Desktop/Tablet/Phone × Dark/Light layouts (`0` overlaps, `0` horizontal overflow) and `3/3` commodity journeys (`gold_heap_leach`, `copper_flotation`, `iron_beneficiation`, HUD=API exact, `0` errors) passed.

---

## Stage V32 — DEM-Aware Pit Shell Optimizer, Lane Cutoff & Blueprint Mentor In-Place Rock Integrity (`tests/verify/test_v32_dem_optimizer_mentor_in_place_robustness.py`)

| Check | Scope | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| `surface_k_grid(bm, terrain)` equivalence to `in_place_block_mask` | Flat ground, `sample` Valley DEM (`89.5–129.8 m`), excavated `-15 m` pit | `kz >= k_surf` element-for-element identical to `in_place_block_mask` | Exact boolean array equality across all 3 cases | `0` | ✅ PASS |
| Valley DEM pit shell optimizer in-place hand calc & sky invariance | `sample` Valley DEM (`max_depth_m = 40 m`) + `99 g/t` fake sky anomaly | `0` air blocks (down from `49.8%` empty sky); exact `< $1` hand calc; `$0` delta on sky corruption; flat-ground bit-for-bit parity | Exact match | `< $1.00` / `< 1.0 t` | ✅ PASS |
| Valley DEM Lane NPV cutoff curve monotonicity & sky invariance | 8 cutoff multipliers (`0.4×–2.2×`) + `80 g/t` sky corruption | Monotonic non-increasing ore, non-decreasing grade, `optimal_npv == max`, bit-for-bit sky invariance | Exact match | `0` | ✅ PASS |
| Mentor Rule 1 (`ore_sterilization`) on Valley DEM + stacked waste lift | Valley dump (`k_surf >= 6`) with `15,000 m³` waste lift, sky-only vs subsurface ore | `0.0 t` & no alert on `10 g/t` sky; exact subsurface tonnes & alert on real `0–30 m` rock below pad base | Exact match | `< 1.0 t` | ✅ PASS |

- **Real DEM topography & in-place rock bugs caught & fixed during V32 (`mine/optimize.py`, `mine/tools.py`, `mine/mentor.py`):**
  1. `mine/optimize.py:optimize_pit_shell()` / `_evaluate_pit_shell()` & `mine/tools.py:optimize_pit_and_cutoff()`: Previously evaluated `kz = 0..nz_d` from `ground_elevation_m` without terrain awareness — on `sample_valley.asc` (`mean = 109.9 m` vs `ground_elevation_m = 129.8 m`), **49.8% of the returned ultimate pit shell was empty sky above the valley floor**! Added `surface_k_grid(bm, terrain)` (mathematically equivalent to `in_place_block_mask`), anchored local benches `k_local` at `k_surf + k_local` (with precomputed RF revenue arrays), and passed `terrain=world.sim.terrain` from `tools.optimize_pit_and_cutoff()`.
  2. `mine/mentor.py:_rect_ore_tonnes()`: Previously checked `grades_gt[:nz_30]` from `ground_elevation_m` regardless of DEM topography, causing Rule 1 (`ore_sterilization`) to inspect empty air above valley dumps and miss real `0–30 m` ore beneath them. Updated to use `surface_k_grid(bm, terrain, use_original=True)` so sterilization always checks the natural `0–30 m` bedrock horizon beneath the dump base (invariant to stacked waste lifts; `30/30` V32 + V14 + V15 + V30 + Phase 16a + Phase 17 + owner checks green).

---

## Stage V33 — Valley DEM Export Closure, Save/Load Parity & 3D Perf Gate (`tests/verify/test_v33_dem_exports_and_perf_gate.py` + `test_3d_experience_perf.mjs`)

| Check | Scope | Expected | Observed | Result |
|---|---|---|---|---|
| Valley DEM (`sample_valley.asc`) all 5 exports closure & zero NaN | Drilled, auto-routed, 18 h Valley DEM mine | `< 1e-4 t` mass, `< 1e-3 m³` water, `< $0.15` cash, positive grade-adjusted diesel, `0` NaN | Exact closure across all 5 exports | ✅ PASS |
| Valley DEM save/load round-trip export parity | `save_project` → `reset` → `load_project` | Byte-identical `report.md`, `water.csv`, `economics.csv` | Exact byte equality | ✅ PASS |
| 3D Experience & Laptop-GPU Perf Audit + Preview Refresh | `scripts/test_3d_experience_perf.mjs` | `jsUpdateMsP95 <= 5.0 ms`, `geometries <= 300`, `0` errors | `jsUpdateMsP95 = 0.5 ms`, `geometries = 217`, `mass_err = -2.4e-8 t`, `water_err = -3.2e-10 m³`, `demo.webm` (674 KB) + `latest.png` refreshed | ✅ PASS |

---

## Stage V34 — Save/Load State Fidelity (Pit Redesign, Pushback, Topsoil Stripping, Dump Apex) & Multi-Pit Geotech Parity (`tests/verify/test_v34_save_redesign_topsoil_multipit.py`)

| Check | Scope | Expected / Invariant | Observed | Max Error | Result |
|---|---|---|---|---|---|
| `Pit.redesign()` save/load when `pushback_count == 0` | Benched pit redesigned on Bench 1 (`70°/5 m → 55°/8 m`, depth `20 m`) | Zero `IndexError`, bit-for-bit `bench_orders`/`bench_blasted`/`bench_dug_done`, `0.0 m³` pit volume & `0.0 t` mass closure after load | Exact match & closure | `< 1e-6` | ✅ PASS |
| Valley DEM lateral pushback → save/load → post-load redesign | `sample_valley.asc` (`+15 m` north pushback → save/load → redesign) | `pit.order == bench_orders[0]`, `pit.surface == bench_surfaces[0]`, exact terrain volume & mass closure | Exact match & closure | `< 1e-3 m³` | ✅ PASS |
| Mid-progress & tail-windrow progressive topsoil stripping save/load | Active 2-dozer/loader/2-truck crew (both mid-doze & post-strip windrow tail) | `0.0 t` topsoil balance error immediately after load, zero double-stripping on resume or instant flush, pushback guarded while stripping | Exact closure across both paths | `< 1e-6 t` | ✅ PASS |
| Narrow sloped dump apex scaling + setpoint & flood/pad hysteresis save/load | `20 × 20 m` `37°` dump past apex + blocked TSF/pond setpoints + hysteresis flags | Exact `max_height`, `setpoint_status`, `_pit_flooded`, `_pad_halted` round-trip | Exact match | `< 1e-6` | ✅ PASS |
| Multi-pit sump water apportionment parity | Two `80 × 60 m` pits (`9,600 m²`), `6,000 m³` sump water (`0.625 m` avg depth) | `_pit_water_depth_m`, `_update_pit_flood_state`, `pit_geotech`, `_pit_wall_stability_hold`, `stats()`, `water_network_state()`, `preview_modification()`, and `review_mine_blueprint()` all agree (`0.625 m`, no false flood hold) | Exact parity across all 8 consumers | `< 1e-6` | ✅ PASS |

- **Real simulation & serialization bugs caught & fixed during V34 (`mine/save.py`, `mine/terrain.py`, `mine/haulage.py`, `mine/tools.py`, `mine/mentor.py`):**
  1. `mine/save.py`: Previously only serialized `pit.bench_orders` when `pushback_count > 0`, causing `IndexError` or silent `bench_dug_done`/`design_volume_m3` corruption when saving & loading a pit after `Pit.redesign()` (`pushback_count == 0`), and failed to sync `pit.order`/`pit.surface` with `bench_orders[0]` after pushback load. Added compact zlib `int32` packing (`_pack_i32`/`_unpack_i32`) for `bench_orders_b64` and `dump.order_b64` (backward-compatible with legacy JSON lists) and synced `pit.order`/`pit.surface`.
  2. `mine/save.py`, `mine/terrain.py`, `mine/haulage.py`: Saving during active progressive topsoil stripping previously dropped all in-transit topsoil (`topsoil_on_trucks_t` → `0`, breaking topsoil mass balance) and wiped `pit.topsoil_cell_done` (causing double-stripping on reload). Added `topsoil_cell_done_b64`, `topsoil_in_progress`, `topsoil_thickness_m`, and `topsoil_ops` serialization plus `MineSim.resume_topsoil_stripping()` and a `Pit.pushback_lateral()` guard while stripping is active.
  3. `mine/save.py`: Added persistence for dump `max_height_scale`, TSF/Pond `setpoint_status`, `_pit_flooded`, and `_pad_halted` hysteresis flags.
  4. `mine/haulage.py`, `mine/tools.py`, `mine/mentor.py`: Added `MineSim._pit_water_share_m3(pit)` (area-weighted apportionment across all open pits, exact identity on single-pit mines) and wired it into `_pit_water_depth_m`, `pit_geotech`, `_pit_wall_stability_hold`, `stats()`, `water_network_state()`, `preview_modification()`, and `review_mine_blueprint()`, eliminating multi-pit false flood/FoS holds (`6/6` V34 + `431` full pytest `0` failures + `6/6` `modeler_audit.mjs` green).
