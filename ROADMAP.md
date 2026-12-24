# PitCraft Roadmap

## Vision
> **Main audience: STUDENTS.** PitCraft is a physics-based, **FUN** 3D open-pit mining builder and management simulator in the browser (*SimCity*-style builder ergonomics with real mining engineering). **Fun and approachable first; every number remains physically honest** — zero fake physics, zero loosened mass, volume, metal, topsoil, or water closure tolerances.
> - **Core 3-Pillar Engineering Ledger:** (1) **Material Management** (drilling, pre-strip, blasting, haulage, ore/waste/PAF, milling, tailings), (2) **Water Management** (groundwater, sumps, ponds, channels, TSF reclaim, seasonal storms, zero-discharge), and (3) **Cost & Cashflow** (CAPEX, OPEX, metal revenue, NPV/IRR, closure bond).

> Full build logs (Phases 1–18A & V1–V60, V63b) are archived verbatim in [`docs/ROADMAP_ARCHIVE.md`](docs/ROADMAP_ARCHIVE.md).

---

## Milestones
1. ✅ **Milestone 1 — Core 3D Mine Simulator & Engineering Ledgers (Phases 1–13E, `main` @ `1f562cc`):** Stepped-bench pit excavation, SimPy haulage, geology/IDW Subsurface 3D, 4 mineral presets × 4 processing routes, PAF/ARD, TSF + GoldSim-style Water Balance Diagram, real DEMs, closure/NPV, Phase 13E deterministic exports, and README visual showcase (`V63b`).
2. ✅ **Milestone 2 — 2D Blueprint Mode, Student Campaign & AI Mentor (Phases 14–18A, `main` @ `1f562cc`):** `$0`-CAPEX 2D Blueprint planning, dependency-ordered Stage 1–5 3D construction with slewing crane, 4-mission 3-star Student Campaign, Lane cutoff/pit shell optimizer, AI Blueprint Mentor, and Living Mine News Ticker.
3. 🔄 **Milestone 3 — Open-Pit Realism, Zero-Collision Fleet, Mobile UX & Deep Modularization (`feat/pitcraft-night-2026-12-23`, ready for merge sign-off):**
   - ✅ **Pit-Building Animation Accuracy (`f68a59b`):** Slope-aware bench/batter/berm shading, 10%-grade wall-hugging spiral ramp with smooth `ExtrudeGeometry` cut-rock embankment & dashed two-way centerline, bench-by-bench dig progression, and stepped waste dumps with `3.5 m` inter-lift catch berms (`test_pit_animation_accuracy.py`).
   - ✅ **Vehicle Collision Prevention & 30-Day Max-Fleet Stress Gate (`2184237`, `4bc7f7e`):** Dedicated `mine/traffic.py` two-way road/ramp lanes, narrow-ramp & T-junction loaded-priority yield, `16 m` headway, ordered loader/dump queues, and exact SAT OBB clearance (`0` overlaps across 1,440 30-day 6-EX/20-truck snapshots, `0.0%` throughput drift; desktop + 390px phone previews refreshed).
   - ✅ **Student UX, Telemetry & Performance Pack (`ff2ed09`, `ba6598e`, `c73a50a`, `c9b3fb9`, `2a34cef`):** `V61` Blueprint Plan Compare (A vs B), `V62` Click-to-Focus Bottleneck Advisor Alerts, `V63` Mobile Touch-Gesture Polish, `V64` Road & Water-Pipe Reroute Inspector UI, `V69` Hot-Path Profiling Pass 2 (`1.59 s` unprofiled 3-day `copper_flotation`, bit-exact), `V75`/`V85` Live Truck & Excavator Click-Inspect + per-truck diesel/CO₂e burn, `V77`/`V83` 3-Commodity Scenario Scorecard Modal, `V86` Rotating 4-Station TSF Spigots, `V87` Pit Sump Dewatering Pontoon + Rising Main, and `V89` Student Lab Worksheet Markdown Exporter (`/api/export/student_lab.md`).
   - ✅ **Oversized-File Refactors & Long-Horizon Gates (`20b0627`, `335da91`, `7ebb4dd`, `c9b3fb9`, `2a34cef`):** `V73` extracted `mine/feedback.py` (`-357` lines from `mine/haulage.py`), `V82` extracted `mine/tool_specs.py` (`-1,154` lines from `mine/tools.py`), `V81` extracted ES module `web/static/web/js/geometry_utils.js`, plus `V65` 30-day multi-pit/plant/TSF stress, `V66` coverage batch 3, `V67` 365-day seasonal auto-pump save/load ensemble, `V68` Valley DEM campaign missions M1–M4, `V70` student tooltip/ARIA audit, `V71`/`V80` WCAG 2.1 AA contrast & keyboard-only E2E, `V72` deterministic export bundle gate, `V74` multi-bench pushback ramp re-tie, `V78` progressive dump rehab & bond release, and `V88` legacy v1 save-migration gate.
4. ⏸️ **Milestone 4 — Cloud Classroom Hosting & Advanced Modes (Parked):** Phase 12 cloud/multi-user hosting, `18B` underground transition, `18C` WebAudio soundscape & PDF classroom report, `18D` shareable classroom challenge codes, and GoldSim/Monte Carlo interchange.

---

## 🔜 Next (12 Ready Items)
1. **V79 — Refresh README Demo Video & Hero Shot with New Benches, Lifts & Two-Way Lanes:** Re-run `scripts/capture_readme_media.mjs` after Milestone 3 merges so `README.md` showcases the stepped waste-dump lifts, spiral pit ramp, and zero-collision two-way lanes.
2. **V76 — Visual Blast-Pattern Drill Rig & Millisecond Detonation Wave:** Show rotary blast-hole drill rig pass + sequential bench detonation wave on manual/auto blasts.
3. **V84 — Multi-Excavator Independent Bench Face Assignment:** Let students assign `EX1` to Pit 1 and `EX2` to Pit 2 simultaneously with independent truck dispatch loops and zero overlaps.
4. **V90 — Full-Repository Pytest & 8-Suite Headless Browser Merge Gate:** Re-run the complete pytest + headless Chrome verification matrix on Milestone 3 before merging into `main` and tagging.
5. **V91 — Split Oversized `app.js` Pass 2 (`web/static/web/js/equipment_meshes.js`):** Extract 3D truck, excavator, dozer, loader, and crane mesh factories out of `app.js` into a standalone ES module with zero visual drift.
6. **V92 — Split Oversized `mine/haulage.py` Pass 2 (`mine/water_sim.py`):** Extract `_advance_water`, `water_balance`, and `water_network_state` into `mine/water_sim.py` (`-600` lines from `mine/haulage.py`) preserving bit-exact closure.
7. **V93 — Split Oversized `mine/tools.py` Pass 2 (`mine/tools_blueprint.py`):** Extract Blueprint, Plan Compare, Campaign Mission, and Mentor tools into a focused module re-exported by `mine/tools.py`.
8. **V94 — Multi-Truck Traffic Dashboard Telemetry Bar:** Add live fleet average haul speed, queue ratio, and active yielding-truck counter to the Dashboard Fleet section.
9. **V95 — Dump Lift Switchback Ramp Alignment on Tall (4–6 Lift) Waste Dumps:** Automatically extend the waste dump gravel ramp with a clean mid-slope switchback when `max_lifts >= 4` so ramp grade stays `<= 10%`.
10. **V96 — Interactive Pit Cross-Section Elevation Profile Modal:** Let students draw a line across the 3D pit/dump to view a live 2D elevation & geology bench cross-section SVG.
11. **V97 — Conveyor & Pipeline Bottleneck Click-to-Focus Alerts:** Add structured `focus` targets for conveyor/pipeline throughput bottlenecks so clicking the alert frames the link and opens its Inspector.
12. **V98 — Expanded Unit Coverage on `mine/water.py` & `mine/plant.py` Edge Cases:** Target rare multi-pond overflow cascades, dry-season pond drawdown clamping, and mixed-domain plant recovery curves.

---

## Open CEO Questions
1. **Merge Milestone 3 (`feat/pitcraft-night-2026-12-23`) into `main` & refresh GitHub README media (`V79`)?** (Yes/No)
2. **Persistent `:8001` dev server:** Firewall rule `PitCraft Dev 8001 (LAN+Tailscale)` is active, but `agy` Job Objects terminate child servers when a turn ends. Should Mission Control launch a host `:8001` service on TRADMAN? (Yes/No)

---

## TRADMAN Working Rule — CPU Priority (GoldSim First, CEO 2026-12-22)
- Before starting any CPU-heavy job (full `pytest`, headless Chrome suites, `ffmpeg`), check `C:\Users\jason\GoldSimWork\GOLDSIM_HEAVY_RUN` and running `GoldSim`/`GSPlayer`/`DPClient` processes. If either is present, do light work only and re-check every 10 minutes. Cap `ffmpeg` at `-threads 2`.
