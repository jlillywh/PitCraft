# PitCraft Roadmap

## Vision
> **Main audience: STUDENTS.** PitCraft is a physics-based, **FUN** 3D open-pit mining builder and management simulator in the browser (*SimCity*-style builder ergonomics with real mining engineering). **Fun and approachable first; every number remains physically honest** — zero fake physics, zero loosened mass, volume, metal, topsoil, or water closure tolerances.
> - **Core 3-Pillar Engineering Ledger:** (1) **Material Management** (drilling, pre-strip, blasting, haulage, ore/waste/PAF, milling, tailings), (2) **Water Management** (groundwater, sumps, ponds, channels, TSF reclaim, seasonal storms, zero-discharge), and (3) **Cost & Cashflow** (CAPEX, OPEX, metal revenue, NPV/IRR, closure bond).

> Full build logs (Phases 1–18A & V1–V60, V63b) are archived verbatim in [`docs/ROADMAP_ARCHIVE.md`](docs/ROADMAP_ARCHIVE.md).

---

## Milestones
1. ✅ **Milestone 1 — Core 3D Mine Simulator & Engineering Ledgers (Phases 1–13E, `main` @ `1f562cc`):** Stepped-bench pit excavation, SimPy haulage, geology/IDW Subsurface 3D, 4 mineral presets × 4 processing routes, PAF/ARD, TSF + GoldSim-style Water Balance Diagram, real DEMs, closure/NPV, Phase 13E deterministic exports, and README visual showcase (`V63b`).
2. ✅ **Milestone 2 — 2D Blueprint Mode, Student Campaign & AI Mentor (Phases 14–18A, `main` @ `1f562cc`):** `$0`-CAPEX 2D Blueprint planning, dependency-ordered Stage 1–5 3D construction with slewing crane, 4-mission 3-star Student Campaign, Lane cutoff/pit shell optimizer, AI Blueprint Mentor, and Living Mine News Ticker.
3. 🔄 **Milestone 3 — Open-Pit Realism, Zero-Collision Fleet, Mobile UX & Deep Verification (`feat/pitcraft-night-2026-12-23`, ready for merge sign-off):**
   - ✅ **Pit-Building Animation Accuracy (`f68a59b`):** Slope-aware bench/batter/berm shading, 10%-grade wall-hugging spiral ramp with smooth `ExtrudeGeometry` cut-rock embankment & dashed two-way centerline, strict bench-by-bench dig progression, and engineered stepped waste-dump lifts with `3.5 m` inter-lift catch berms (`test_pit_animation_accuracy.py`).
   - ✅ **Vehicle Collision Prevention & 30-Day Max-Fleet Stress Gate (`2184237`, `4bc7f7e`):** Dedicated `mine/traffic.py` two-way road/ramp lanes, narrow-ramp & T-junction loaded-priority yield, `16 m` headway, ordered loader/dump queues, and exact SAT OBB clearance (`0` overlaps across 1,440 30-day 6-EX/20-truck snapshots, `0.0%` throughput drift; desktop + 390px phone previews refreshed).
   - ✅ **Student UX, Telemetry & Performance Pack (`ff2ed09`, `ba6598e`, `20b0627`, `c73a50a`):** `V61` Blueprint Plan Compare (A vs B), `V62` Click-to-Focus Bottleneck Advisor Alerts, `V63` Mobile Touch-Gesture Polish, `V64` Road & Water-Pipe Reroute Inspector UI, `V69` Hot-Path Profiling Pass 2 (`1.59 s` unprofiled 3-day `copper_flotation`, bit-exact), `V73` oversized-file refactor (`mine/feedback.py`, `-357` lines from `mine/haulage.py`), `V75` Interactive Truck & Excavator Live Telemetry Click-Inspect, and `V77` 3-Commodity Scenario Comparison Scorecard.
   - ✅ **Long-Horizon & Accessibility Gates (`335da91`, `c73a50a`, V71/V74/V80):** `V65` 30-day multi-pit/multi-plant/multi-TSF stress, `V66` coverage batch 3, `V67` 365-day monsoon & seasonal auto-pump save/load ensemble, `V68` Valley DEM campaign missions M1–M4, `V70` student tooltip/ARIA audit, `V71`/`V80` WCAG 2.1 AA contrast/landmark & keyboard-only E2E audit, `V72` deterministic export bundle gate, `V74` multi-bench pushback ramp re-tie, and `V78` progressive dump rehab & bond release.
4. ⏸️ **Milestone 4 — Cloud Classroom Hosting & Advanced Modes (Parked):** Phase 12 cloud/multi-user hosting, `18B` underground transition, `18C` WebAudio soundscape & PDF classroom report, `18D` shareable classroom challenge codes, and GoldSim/Monte Carlo interchange.

---

## 🔜 Next (12 Ready Items)
1. **V79 — Refresh README Demo Video & Hero Shot with New Benches, Lifts & Two-Way Lanes:** Re-run `scripts/capture_readme_media.mjs` after Milestone 3 merges so `README.md` showcases the stepped waste-dump lifts, spiral pit ramp, and zero-collision two-way lanes.
2. **V76 — Visual Blast-Pattern Drill Rig & Millisecond Detonation Wave:** Show rotary blast-hole drill rig pass + sequential bench detonation wave on manual/auto blasts.
3. **V81 — Split Oversized `app.js` Terrain & Equipment Modules (Refactor Pass 2):** Extract terrain/diorama mesh helpers (`web/static/web/js/terrain_mesh.js`) and equipment builders (`web/static/web/js/equipment.js`) from `app.js` with zero behavior drift.
4. **V82 — Split Oversized `mine/tools.py` Domain Modules (Refactor Pass 3):** Partition `mine/tools.py` (6,000+ lines) into focused `mine/tools_layout.py`, `mine/tools_ops.py`, and `mine/tools_blueprint.py` while keeping `mine.tools` public exports intact.
5. **V83 — Interactive Scenario Scorecard Modal UI:** Surface the `compare_scenarios` (`V77`) 3-commodity benchmark table inside a clean student comparison modal in the `Explore` menu.
6. **V84 — Multi-Excavator Independent Bench Face Assignment:** Let students assign `EX1` to Pit 1 and `EX2` to Pit 2 simultaneously with independent truck dispatch loops and zero overlaps.
7. **V85 — Real-Time Haul Truck Fuel & CO₂e Burn Strip:** Show live per-truck diesel rate (L/h) and haul-grade fuel penalty inside the V75 Truck Inspector card.
8. **V86 — TSF Spigot Rotation & Beach Slope Visual Polish:** Cycle active slurry discharge spigots along the TSF dam crest so the tailings beach builds evenly across the impoundment.
9. **V87 — Pit Dewatering Sump Pump Skids & Discharge Manifold 3D Visuals:** Render floating pit-floor dewatering pump barge + flexible rising main along the pit ramp when `dewatering_on` is active.
10. **V88 — Automated Save-Migration Compatibility Gate (v1 → Latest):** Verify archived JSON saves from earlier phases load cleanly with zero missing fields or mass/water drift.
11. **V89 — Student Lab Worksheet Markdown Exporter:** Export a 1-page classroom lab worksheet (`student_lab.md`) with pit strip ratio, recovery, water balance, NPV/IRR, and AI Mentor score.
12. **V90 — Full-Repository Pytest & 8-Suite Headless Browser Merge Gate:** Re-run the complete pytest + headless Chrome verification matrix on Milestone 3 before tagging the next release.

---

## Open CEO Questions
1. **Merge Milestone 3 (`feat/pitcraft-night-2026-12-23`) into `main` & refresh GitHub README media (`V79`)?** (Yes/No)
2. **Persistent `:8001` dev server:** Firewall rule `PitCraft Dev 8001 (LAN+Tailscale)` is active, but `agy` Job Objects terminate child servers when a turn ends. Should Mission Control launch a host `:8001` service on TRADMAN? (Yes/No)

---

## TRADMAN Working Rule — CPU Priority (GoldSim First, CEO 2026-12-22)
- Before starting any CPU-heavy job (full `pytest`, headless Chrome suites, `ffmpeg`), check `C:\Users\jason\GoldSimWork\GOLDSIM_HEAVY_RUN` and running `GoldSim`/`GSPlayer`/`DPClient` processes. If either is present, do light work only and re-check every 10 minutes. Cap `ffmpeg` at `-threads 2`.
