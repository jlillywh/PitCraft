# PitCraft Roadmap

## Vision
> **Main audience: STUDENTS.** PitCraft is a physics-based, **FUN** 3D open-pit mining builder and management simulator in the browser (*SimCity*-style builder ergonomics with real mining engineering). **Fun and approachable first; every number remains physically honest** — zero fake physics, zero loosened mass, volume, metal, topsoil, or water closure tolerances.
> - **Core 3-Pillar Engineering Ledger:** (1) **Material Management** (drilling, pre-strip, blasting, haulage, ore/waste/PAF, milling, tailings), (2) **Water Management** (groundwater, sumps, ponds, channels, TSF reclaim, seasonal storms, zero-discharge), and (3) **Cost & Cashflow** (CAPEX, OPEX, metal revenue, NPV/IRR, closure bond).

> Full build logs (Phases 1–18A & V1–V60, V63b) are archived verbatim in [`docs/ROADMAP_ARCHIVE.md`](docs/ROADMAP_ARCHIVE.md).

---

## Milestones
1. ✅ **Milestone 1 — Core 3D Mine Simulator & Engineering Ledgers (Phases 1–13E, `main` @ `1f562cc`):** Stepped-bench pit excavation, SimPy haulage, geology/IDW Subsurface 3D, 4 mineral presets × 4 processing routes, PAF/ARD, TSF + GoldSim-style Water Balance Diagram, real DEMs, closure/NPV, Phase 13E deterministic exports, and README visual showcase (`V63b`).
2. ✅ **Milestone 2 — 2D Blueprint Mode, Student Campaign & AI Mentor (Phases 14–18A, `main` @ `1f562cc`):** `$0`-CAPEX 2D Blueprint planning, dependency-ordered Stage 1–5 3D construction with slewing crane, 4-mission 3-star Student Campaign, Lane cutoff/pit shell optimizer, AI Blueprint Mentor, and Living Mine News Ticker.
3. 🔄 **Milestone 3 — Open-Pit Realism, Zero-Collision Fleet & Mobile UX (`feat/pitcraft-night-2026-12-23`, ready for merge sign-off):**
   - ✅ **Pit-Building Animation Accuracy (`f68a59b`):** Slope-aware geological bench/batter/berm shading, 10%-grade wall-hugging spiral ramp with smooth `ExtrudeGeometry` cut-rock embankment & dashed two-way centerline, strict bench-by-bench dig progression, and engineered stepped waste-dump lifts with `3.5 m` inter-lift catch berms (`test_pit_animation_accuracy.py`).
   - ✅ **Vehicle Collision Prevention & 30-Day Max-Fleet Stress Gate (`2184237`, `4bc7f7e`):** Dedicated `mine/traffic.py` two-way road lanes, spiral ramp lanes + narrow-ramp yield, `16 m` minimum following distance, T-junction loaded-priority yield, non-overlapping loader/dump queues, and exact SAT OBB clearance (`0` overlaps across 1,440 30-day 6-EX/20-truck snapshots, `0.0%` throughput drift; desktop + 390px phone previews refreshed).
   - ✅ **Student UX & Performance Pack (`ff2ed09`, `ba6598e`, `20b0627`):** `V61` Blueprint Plan Compare (A vs B), `V62` Click-to-Focus Bottleneck Advisor Alerts, `V63` Mobile Touch-Gesture Polish, `V64` Road & Water-Pipe Reroute Inspector UI, `V69` Hot-Path Profiling Pass 2 (`1.59 s` unprofiled 3-day `copper_flotation`, bit-exact), `V66` Coverage Batch 3, `V70` Student Tooltip/ARIA Audit, and `V72` Deterministic Export Bundle Gate.
4. ⏸️ **Milestone 4 — Cloud Classroom Hosting & Advanced Modes (Parked):** Phase 12 cloud/multi-user hosting, `18B` underground transition, `18C` WebAudio soundscape & PDF classroom report, `18D` shareable classroom challenge codes, and GoldSim/Monte Carlo interchange.

---

## 🔜 Next (12 Ready Items)
1. **V65 — 30-Day Multi-Pit / Multi-Plant / Multi-TSF Stress Verification:** Long-horizon concurrent pushback, dual-plant route-weighted carbon, and dual-TSF freeboard isolation stress test with strict mass/metal/water conservation.
2. **V67 — Multi-Year Monsoon & Pond Drawdown Auto-Pump Ensemble:** Multi-year `monsoon_tropical` + `alpine_snowmelt` + 100-yr storm ensemble verifying zero-discharge setpoint pumping, overflow alerts, and exact `0.0 m³` closure across save/load.
3. **V68 — Valley DEM Campaign Mission Playthrough E2E:** Verify Campaign Missions M1–M4 run end-to-end on `sample_valley.asc` (deferred DEM Blueprint grading, grade-limited haulage, 3-star rubric parity).
4. **V71 — Automated `axe-core` WCAG 2.1 AA Contrast & Landmark Audit:** Headless contrast, focus-order, and ARIA-landmark checks across dark & light themes on desktop, tablet, and phone.
5. **V73 — Split Oversized `app.js` & `haulage.py` Modules (Refactor):** Extract 3D terrain/ramp rendering from `web/static/web/js/app.js` and water/plant loops from `mine/haulage.py` into focused ES/Python modules with zero behavior drift.
6. **V74 — Multi-Bench Pit Pushback Ramp Re-Tie Visuals:** Automatically re-tie the spiral wall haul ramp onto newly annexed lateral pushback benches with live 3D earthwork preview.
7. **V75 — Interactive Truck & Excavator Live Telemetry Click-Inspect:** Clicking any moving haul truck or excavator pins live payload, grade, queue time, fuel burn, and destination route highlights.
8. **V76 — Visual Blast-Pattern Drill Rig & Stemming Countdown Animation:** Show rotary blast-hole drill rig pass + sequential millisecond bench detonation wave on manual/auto blasts.
9. **V77 — Student Scenario Comparison Scorecard:** Side-by-side Gold Heap Leach vs Copper Flotation vs Iron Beneficiation KPI benchmark table for classroom labs.
10. **V78 — Progressive Dump Rehabilitation 3D Vegetation & Bond Release E2E:** End-to-end browser verification of topsoil re-spreading, green cover growth, and closure-bond reduction.
11. **V79 — Refresh README Demo Video & Hero Shot with New Benches, Lifts & Two-Way Lanes:** Re-run `scripts/capture_readme_media.mjs` after Milestone 3 merges so `README.md` showcases the stepped waste-dump lifts, spiral pit ramp, and zero-collision two-way lanes.
12. **V80 — Keyboard-Only Full-Mine Accessibility Walkthrough E2E:** Verify a complete explore → blueprint → build → operate loop using keyboard navigation alone.

---

## Open CEO Questions
1. **Merge Milestone 3 (`feat/pitcraft-night-2026-12-23`) into `main` & refresh GitHub README media?** (Yes/No: approve merging tonight's pit-benches/dump-lifts, zero-collision traffic engine, V61–V64, V69, V66/V70/V72 into `main` and pushing refreshed README visuals?)
2. **Persistent `:8001` dev server from Flow:** Firewall rule `PitCraft Dev 8001 (LAN+Tailscale)` is active, but `agy` Job Objects terminate child servers when a turn ends. Should Mission Control launch a persistent host `:8001` service on TRADMAN? (Yes/No)

---

## TRADMAN Working Rule — CPU Priority (GoldSim First, CEO 2026-12-22)
- Before starting any CPU-heavy job (full `pytest`, headless Chrome suites, `ffmpeg`), check `C:\Users\jason\GoldSimWork\GOLDSIM_HEAVY_RUN` and running `GoldSim`/`GSPlayer`/`DPClient` processes. If either is present, do light work only and re-check every 10 minutes. Cap `ffmpeg` at `-threads 2`.
