# PitCraft Roadmap

## Vision
> **Main audience: STUDENTS.** PitCraft is a physics-based, **FUN** 3D open-pit mining builder and management simulator in the browser (*SimCity*-style builder ergonomics with real mining engineering). **Fun and approachable first; every number remains physically honest** — zero fake physics, zero loosened mass, volume, metal, topsoil, or water closure tolerances.
> - **Core 3-Pillar Engineering Ledger:** (1) **Material Management** (drilling, pre-strip, blasting, haulage, ore/waste/PAF, milling, tailings), (2) **Water Management** (groundwater, sumps, ponds, channels, TSF reclaim, seasonal storms, zero-discharge), and (3) **Cost & Cashflow** (CAPEX, OPEX, metal revenue, NPV/IRR, closure bond).

> Full build logs (Phases 1–18A & V1–V60, V63b) are archived verbatim in [`docs/ROADMAP_ARCHIVE.md`](docs/ROADMAP_ARCHIVE.md).

---

## Milestones
1. ✅ **Milestone 1 — Core 3D Mine Simulator & Engineering Ledgers (Phases 1–13E, `main` @ `1f562cc`):** Stepped-bench pit excavation, SimPy haulage, geology/IDW Subsurface 3D, 4 mineral presets × 4 processing routes, PAF/ARD, TSF + GoldSim-style Water Balance Diagram, real DEMs, closure/NPV, Phase 13E deterministic exports, and README visual showcase (`V63b`).
2. ✅ **Milestone 2 — 2D Blueprint Mode, Student Campaign & AI Mentor (Phases 14–18A, `main` @ `1f562cc`):** `$0`-CAPEX 2D Blueprint planning, dependency-ordered Stage 1–5 3D construction with slewing crane, 4-mission 3-star Student Campaign, Lane cutoff/pit shell optimizer, AI Blueprint Mentor, and Living Mine News Ticker.
3. ✅ **Milestone 3 — Open-Pit Realism, Zero-Collision Fleet, Mobile UX & Deep Modularization (`main` @ `7c1d25b` + `V79` @ `b25b60e`):**
   - ✅ **Pit-Building Animation Accuracy (`f68a59b`, `8344fd8`):** Slope-aware bench/batter/berm shading, 10%-grade wall-hugging spiral ramp with smooth `ExtrudeGeometry` cut-rock embankment & dashed two-way centerline, bench-by-bench dig progression, and stepped waste dumps with `3.5 m` inter-lift catch berms (`test_pit_animation_accuracy.py`).
   - ✅ **Vehicle Collision Prevention & 30-Day Max-Fleet Stress Gate (`2184237`, `4bc7f7e`):** Dedicated `mine/traffic.py` two-way road/ramp lanes, narrow-ramp & T-junction loaded-priority yield, `16 m` headway, ordered loader/dump queues, and exact SAT OBB clearance (`0` overlaps across 1,440 30-day 6-EX/20-truck snapshots, `0.0%` throughput drift; desktop + 390px phone previews refreshed).
   - ✅ **Student UX, Telemetry & Performance Pack (`ff2ed09`, `ba6598e`, `c73a50a`, `c9b3fb9`, `2a34cef`, `b25b60e`):** `V61`–`V89` incl. Blueprint Plan Compare, Click-to-Focus Alerts, Mobile Touch Polish, Reroute Inspector, Profiling Pass 2 (`1.59 s` 3d `copper_flotation`), Truck/EX Click-Inspect + Fuel/CO₂e, 3-Commodity Scenario Scorecard, Rotating TSF Spigots, Pit Sump Pontoon, Student Lab Worksheet Export, and `V79` refreshed README screenshots/GIF/MP4 from `:8001`.
4. ✅ **Milestone 4 — Multi-Pit Operations, Blast Waves, Cross-Section Profiling & Pass-2 Modularization (`main`, merged 2026-12-25):**
   - ✅ **Blast Waves & Dual-Pit Fleet (`459249a`, `1273c5c`):** `V76` rotary drill-rig stemming collars & 25 ms echelon millisecond detonation wave (`last_blast_pattern`); `V84` multi-excavator independent bench face assignment (`EX1 -> Pit 1`, `EX2 -> Pit 2`, 0 collisions, exact mass/volume balance).
   - ✅ **8-Suite Browser Gate & Pass-2 File Splits (`29c69ab`, `1b49152`, `ced443e`, `9fdc4cd`):** `V90` 8/8 headless Chrome regression matrix green (fixed desktop `#blueprint-bar` single-row layout & `e2e_gui` Stage 5 plant build); `V91` extracted `web/static/web/js/equipment_meshes.js` (`-357` lines from `app.js`); `V92` extracted `mine/water_sim.py` (`-598` lines from `haulage.py`); `V93` extracted `mine/tools_blueprint.py` (`-698` lines from `tools.py`).
   - ✅ **Telemetry, Switchbacks, Cross-Section & Coverage (`8263b0b`, `e4ede73`, `9f08ef9`, `16577b5`, `01f2c9f`):** `V94` Fleet Traffic Telemetry Bar (`Haul km/h`, `Queue %`, `Yield`); `V95` tall waste-dump (`max_lifts >= 4`) mid-slope switchback ramps (`<= 10%` grade); `V96` interactive 2D Pit Cross-Section Elevation & Geology modal (`/api/cross_section`); `V97` conveyor & pipeline Click-to-Focus bottleneck alerts; `V98` water multi-pond overflow/dry-clamping/TSF/plant edge-case coverage; `V99` recent-bug regression gates & `HOW_TO_PLAY.md` update; `V106` independent multi-excavator save/load persistence; `V107` WT1 haul-road dust-suppression water cart drawdown on Site Water Balance (`0.0 m³` closure); `V108` mentor & optimizer coverage across all 3 commodities & Valley DEM.
5. ⏸️ **Milestone 5 — Cloud Classroom Hosting & Advanced Modes (Parked):** Phase 12 cloud/multi-user hosting, `18B` underground transition, `18C` WebAudio soundscape & PDF classroom report, `18D` shareable classroom challenge codes, and GoldSim/Monte Carlo interchange.

---

## 🔜 Next (10 Ready Items)
1. **V100 — Split Oversized `app.js` Pass 3 (`web/static/web/js/hud_panels.js`):** Extract Dashboard HUD, Water Balance Diagram SVG, Plan Compare, Scenario Scorecard & Cross-Section panel renderers out of `app.js` (`-1,500` lines).
2. **V101 — Split Oversized `mine/haulage.py` Pass 3 (`mine/plant_sim.py`):** Extract `_advance_plant`, `_reclaim_ore_for_plant`, and economics/NPV ledger assembly into `mine/plant_sim.py` (`-600` lines from `haulage.py`).
3. **V102 — Split Oversized `mine/tools.py` Pass 3 (`mine/tools_water.py`):** Extract water pond, channel, water pipe, pump, climate, storm, and setpoint tools into `mine/tools_water.py` re-exported by `mine/tools.py`.
4. **V103 — Multi-Pit Inspector & EX1/EX2 Assignment Selector UI:** Add a clean dropdown in the Pit Inspector so students can assign individual excavators (`EX1`, `EX2`, …) to separate pits directly by clicking.
5. **V104 — Interactive Cross-Section Drag Line on 3D Canvas:** Draw a live dashed slice line across the 3D terrain when the Pit Cross-Section Profile modal is open so students see the exact cut plane.
6. **V105 — Tall-Dump Switchback Truck Climbing Path Integration:** Route trucks visually along `dump.ramp_geometry.points` switchback legs when climbing 4–6 lift waste dumps with zero overlaps.
7. **V109 — Interactive Millisecond Blast Delay Selector (`17 ms / 25 ms / 42 ms`):** Let students tune echelon detonation timing & preview blast-vibration PPV estimates at the site office.
8. **V110 — Refresh `README.md` Hero & Cross-Section Visuals after Milestone 4 Merge:** Re-capture fresh media showing dual-pit operations, millisecond blast wave, and 2D cross-section modal.
9. **V112 — Multi-Pit Blast-Safety Exclusion Zones:** Isolate blast clearance holds per pit so blasting Pit 1 never unnecessarily halts `EX2` & trucks working in Pit 2.
10. **V113 — Ore Stockpile Reclaim Belt Grade-Blending Telemetry:** Display live head-grade trend (`g/t Au`, `% Cu`, `% Fe`) and oxide/sulfide blend ratio inside the Processing Plant Inspector.

---

## Open CEO Questions
- *All current questions answered (2026-12-25, Jason `60fd70dc`):*
  1. **Merge Milestone 4 (`feat/pitcraft-night-2026-12-24`) into `main`:** **Answered 2026-12-25 (Jason, `60fd70dc`) — Approved; full pytest + 8/8 browser gate re-run on merged `main` and pushed.**
  2. **Enable `V107` dust-suppression water cart (`WT1`) drawdown on the Site Water Balance ledger:** **Answered 2026-12-25 (Jason, `60fd70dc`) — Approved; implemented with `0.0 m³` closure gate (`test_v107_wt1_dust_suppression_water.py`).**
  3. **Q3 — Merge Milestone 3 (`feat/pitcraft-night-2026-12-23`) into `main` & refresh `V79` README media:** **Answered 2026-12-24 (Jason, `c03d7116`, re-confirmed `60fd70dc`) — Approved & merged (`7c1d25b` / `b25b60e`).**
  - *Previously answered:* Persistent `:8001` dev server kept running by Mission Control.

---

## TRADMAN Working Rule — CPU Priority (GoldSim First, CEO 2026-12-22)
- Before starting any CPU-heavy job (full `pytest`, headless Chrome suites, `ffmpeg`), check `C:\Users\jason\GoldSimWork\GOLDSIM_HEAVY_RUN` and running `GoldSim`/`GSPlayer`/`DPClient` processes. If either is present, do light work only and re-check every 10 minutes. Cap `ffmpeg` at `-threads 2`.
