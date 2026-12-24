# PitCraft roadmap

> **North Star (CEO Jason, 2026-12-20):** **Main audience: STUDENTS.** PitCraft is a physics-based, **FUN** builder/management sim game (SimCity-style builder genre, with an original PitCraft identity, art, and names), balanced with real mining engineering. **Fun and approachable first; every number still physically honest** (zero fake physics, zero loosened mass/volume/metal/water tolerances).
> - **Prioritize:** Phase 15 campaign missions with goals & star scores, Phase 15a seeded "easy" compact geology, clear cause-and-effect feedback (*"Why did my pond overflow?"*), satisfying staged construction animations, a smooth early game, and plain-language tooltips that teach the engineering.
> - **Core 3-Pillar Engineering Ledger:** (1) **Material Management** (drilling, pre-strip, haulage, ore/waste/PAF, milling, tailings), (2) **Water Management** (groundwater, sumps, ponds, channels, TSF reclaim, seasonal storms), and (3) **Cost & Cashflow Flow** (CAPEX, OPEX, metal revenue, NPV/IRR, closure bond).
> - **Student-Friendly Depth:** Phase 16 engineering depth presented as visual, playful systems with an optional *"Engineer View"* for details; Phase 17 AI Co-Pilot framed as a friendly mentor that explains *WHY*.

Status key: ✅ done · 🔄 in progress · 🔜 next · ⏸️ parked

> Full phase-by-phase build logs (Phases 1–18A & Verification Stages V1–V52) are archived verbatim in [`docs/ROADMAP_ARCHIVE.md`](docs/ROADMAP_ARCHIVE.md).

---

## ✅ Done — Core Product (Phases 1–18A)
- **Phases 1–4b — Bare-Ground Haulage, AI Agent, Blasting, Geology & Map Toolbar:** 500×400 m 1 m heightmap, SimPy excavator/truck cycles, road network with T-junctions & Dijkstra routing, stepped bench walls (`70°` batter / `4 m` berm) with spiral wall ramps, drill-and-blast + auto-blast, hidden 3D block model, exploration drilling, cutoff-grade ore/waste routing, graphical `DRAW` toolbar, and Gemini/Anthropic tool-use console.
- **Phases 5–9 — Processing, Water/Tailings, Real DEMs, Multi-Commodity, Subsurface 3D & Tabletop Diorama:** 4 mineral presets (`gold`, `gold_copper`, `copper`, `iron`) × 4 processing routes (`cil`, `heap_leach`, `flotation`, `beneficiation`), PAF/ARD lime neutralization, TSF beach/decant pond & zero-discharge water conveyance, Esri `.asc`/`.npy`/`.npz`/GeoTIFF DEMs + bundled `sample_valley.asc`, browser Voice input, drill-first `IDW²` Subsurface 3D + Core Log, Culmann wall stability (`FoS`), progressive topsoil/OB pre-strip, investor budget/CAPEX cashflow chart, terrain-aware A\* haul road auto-router, and museum-scale Three.js diorama.
- **Phases 10–11 & 13A–13E — Living Mine Feedback, Select-to-Edit, Hydrology, Closure & Exports:** Capacity/flooding/FoS/TSF-freeboard backpressure with `Cause → Effect → Fix` Advisor banners, Select-to-Edit Inspector with simulated mid-run modifications & lateral pit pushbacks, 3 commodity starter scenarios, seasonal hydrographs & 100-yr storms + GoldSim-style SVG Water Balance Diagram, progressive dump rehabilitation & DCF NPV/IRR, grade-limited DEM haulage, and deterministic Phase 13E exports (`water.csv`, `economics.csv`, `timeseries.csv`, `report.md`, `bundle.zip`).
- **Phase 14 — 2D Blueprint Mode & Dependency-Ordered Staged Construction:** Separate `planned → building → built` lifecycle (`mine/construction.py`) across Stages 1–5 (Early Works → Roads/Pipes → Pads/Ponds → Plant/TSF → Mid-Run Expansions/Reroutes); `$0` upfront CAPEX until approved, progressive 3D construction rigs & slewing tower crane, Undo Plan & Schedule Drawer.
- **Phases 15–18A — Seeded Easy Geology, Student Campaign, Engineering Depth, AI Blueprint Mentor & Living Mine News:** Shareable geology seed codes (`AU-EASY-42`, etc., `>= 90%` compact ore core on Easy), 4-mission 3-star Student Campaign (`M1–M4`), nested pit shell & Lane cutoff optimizer, queue-aware GPS dispatch, Kuz-Ram fragmentation, Scope 1/2 carbon ledger, 8-rule deterministic AI Blueprint Mentor with collision-free one-tap fixes, and seed-reproducible Living Mine News Ticker events (`metal_rally`, `metal_dip`, `fuel_spike`, `cloudburst`, `truck_breakdown`).
- **Quality & Security Gaps (#1–#7):** Strict nonce CSP, safe-DOM XSS escaping, human fetch errors, WCAG 2.1 AA basics, endpoint rate limits + DEM upload hardening, long-task performance audit, and First-10-Minutes Onboarding Playtest E2E.

## ✅ Done — Verification & Hardening Series (V1–V60, V63b)
- **V1–V19 (`main` @ `7d818b3`, CI green):** End-to-end V1–V8 lifecycle trace & browser HUD reconciliation, V9–V10 TSF & site water network robustness, V11 geotech C⁰ FoS continuity, V12 IDW infill convergence & metallurgy, V13–V18 save/restart/optimizer/DEM/fleet/missions/security verification, and V19 10.3× WebGL geometry leak fix.
- **V20–V52 (`feat/pitcraft-next-after-1221`, archived in [`docs/ROADMAP_ARCHIVE.md`](docs/ROADMAP_ARCHIVE.md)):** Phase 13E exports (`water.csv`, `economics.csv`, `timeseries.csv`, `report.md`, `bundle.zip`), multi-pit/multi-plant/multi-TSF robustness, DEM air-block & deferred Blueprint grading fixes, TRADMAN Windows portability (`scripts/_platform.mjs`), 28.7× 3D laptop-GPU operations speedup (`jsWorkMsP95: 198 → 6.9 ms`, `~29 FPS`), Blueprint Undo/Schedule/Connectivity/Route-Match/Water&Prestrip&Closure gates, Stage 5 `plant_expansion` + 2× WIP CAPEX fix, per-pond overflow cause-and-effect telemetry, live Mission Star HUD chip, cross-stack 85-site UI↔Backend contract gate (V50), AI Co-Pilot Blueprint context (V51), and non-disruptive mid-run new-facility Blueprint expansions (V52).
- **V53 (`421bef9`) — Blueprint Road/Pipe Reroute Parity & Orphan Expansion Undo:** Added `RoadNetwork.replace_road()` preserving exact road IDs on `road_reroute`, DEM `grade_road_corridor` + `route_ore`/`route_paf` refresh on reroute completion, `road_reroute`/`pipe_reroute` parent dependencies in `BlueprintPlan._rebuild_dependencies()`, and cascade-removal of orphan unapproved Stage 5 drafts when their parent unapproved facility is removed (`25/25` pytest).
- **V54 (`f7a7460`) — Mobile-First (390px Phone + 1024px Tablet) Blueprint, Modal & A11y Polish:** Fixed critical phone `syncLayoutOffsets()` modal-squish bug (`48px` width when corner pills collapsed), fixed broken `#mentor-panel` `.panel-hdr` header markup, fixed `'water-panel'` & `'save-modal'` ID typos (restoring Escape close on `#save-panel` and Advisor clearance on `#water-diagram-panel`), fixed `#save-panel` narrow-phone button clipping, moved `#feedback-strip` cleanly below collapsed top pills on phone, added `role="dialog"`/`aria-label` across all modals, and added `scripts/test_mobile_blueprint_a11y_e2e.mjs` (`4/4` phone/tablet × dark/light + `modeler_audit.mjs` + `pillar4_gui_audit.mjs`, `0` errors).
- **V55 (`0c154b3`) — Deep Coverage Push Batch 1 (`scenarios.py`, `events.py`, `autoroute.py`):** Added 14 behavioral tests covering all 3 starter scenarios (previously 0 direct tests), full `EventEngine` pacing/cooldown/deck/floor/serialization matrix, and `autoroute.py` obstacle/cliff detour & trunk-sharing logic (`24/24` pytest).
- **V56 (`d155c95`) — Deep Coverage Push Batch 2 (`dem.py`, `geotech.py`, `roads.py`, `inbox.py`):** Hardened `mine/dem.py` against non-positive ASCII Grid dimensions and `mine/inbox.py` against missing-ID legacy lines; added deep coverage for DEM formats/resampling, Culmann C⁰ continuity & regimes, `RoadNetwork` T-junction/replace/remove, and inbox resilience (`30/30` pytest).
- **V57 (`903280d`) — Stage 5 3D Blueprint Visuals & Three.js GPU Hygiene:** Fixed shared-material accidental disposal bug in `removeGroup()` (`BEACON_MAT`/`HEADLIGHT_MAT`/`DUST_PUFF_MAT` tagged `userData.shared = true`), eliminated both inline `EdgesGeometry(new THREE.BoxGeometry(...))` GPU leaks (Blueprint scaffolding + Subsurface 3D), and added progressive solid-amber built segments + moving grader/pipelayer rig markers on linear Blueprint builds (`test_v57` + Blueprint/Modeler/3D-Perf E2E green).
- **V58 (`737b7d4`) — Hot-Path Profiling & 4.2× Simulation Speedup (Bit-Exact):** Profiled 2-day `copper_flotation` with `cProfile` (`15.15 s → 3.65 s`, **4.16× faster**, `19.9M → 3.4M` calls; 10-day unprofiled `3.55 s`) by vectorizing `TailingsFacility.deposit_solids()` + `Terrain.add_flat_many()`/`_dirty_mask`/`_flat` view, vectorizing `Route.travel_profile()`, caching `RoadNetwork.shortest_path()` with strict mutation invalidation, and adding single-lookup `BlockModel.cell_geology_at()` (`49/49` parity/TSF/DEM/owner pytest + `modeler_audit.mjs` 6/6, `0.0 t` diff).
- **V59 (`3b68258`) — AST Lint Gate, Modal UX Polish & Docs Accuracy Refresh:** Removed unused `field` import in `mine/events.py`, deferred `#event-modal` auto-pop over open `#water-diagram-panel` or pinned `#map-inspector`, refreshed `README.md` & `HOW_TO_PLAY.md` to match vendored Three.js, Windows PowerShell, Phase 13E exports, `1x..60x` speed, and Stage 1–5 Blueprint workflow, and added permanent AST lint & docs gate `test_v59_lint_and_docs_accuracy.py` (`16/16` pytest).
- **V60 — Tidied Roadmap, Full 513-Test Pytest & 7-Suite Headless Browser Gate + Fresh Previews:** Fixed stale `save-modal` assertion in `test_v20_a11y_and_contracts.py`, archived V1–V52 history to `docs/ROADMAP_ARCHIVE.md` with 12 ready Next items queued, added `-threads 2` ffmpeg cap in `test_3d_experience_perf.mjs` & `student_bugbash_audit.mjs`, passed complete repository `pytest -q` (**503 passed, 10 skipped, 0 failed in 7m 27s** — down from 12m 34s pre-V58!) + all **7 headless Chrome E2E suites** (`0` errors, `estFps=28.8`, `layoutRebuilds=7`, `demo.webm` 715 KB + `latest.png` synced to Mission Control previews).
- **V63b — README Visuals (Screenshots & Short Mine Screen-Capture Video):** Added reproducible capture script `scripts/capture_readme_media.mjs` and lightweight client-data-free media under `docs/media/` (5 crisp `1200×750` WebP screenshots at 86–110 KB each: active 3D Gold CIL mine hero, 2D Blueprint + AI Mentor, 3D Subsurface Orebody & drillholes, GoldSim-style Site Water Balance Diagram, and rolling Valley DEM terrain; plus inline 2.4 MB animated tour GIF `pitcraft-tour.gif` and 1.0 MB full-res H.264 `pitcraft-demo.mp4`), embedded visual showcase in `README.md`, and added `tests/verify/test_v63b_readme_media.py` size/header/link regression gate.

---

## 🔄 Active
- **Branch:** `main` on **TRADMAN** (`C:\Users\jason\PitCraft`), merged `feat/pitcraft-next-after-1221` at `261de70` (tagged `pitcraft-2026-12-23`; Phase 12 & 18B/18C/18D remain parked).
- **Live Dev Server:** `http://127.0.0.1:8001/` (LAN `http://10.0.0.39:8001/`, Tailscale `http://100.118.179.87:8001/`).

---

## 🔜 Next (12 Ready Items)
1. **V61 — Blueprint Side-by-Side Plan Compare (Plan A vs Plan B):** Let students snapshot an unapproved 2D Blueprint draft and compare CAPEX, build hours, strip ratio, and Mentor Grade against an alternative layout before committing.
2. **V62 — Click-to-Focus Bottleneck Advisor Alerts:** Clicking any alert in `#feedback-strip` smoothly glides the 3D camera to the offending facility and opens its contextual Inspector fix drawer.
3. **V63 — Mobile Touch-Gesture Polish (Pinch-Zoom, Two-Finger Pan & Long-Press Inspect):** Audit and harden touch pointer events and drag-to-draw accidental-tap guards on 390px phone & 1024px tablet viewports with automated touch E2E checks.
4. **V64 — Road & Water-Pipe Reroute Inspector UI:** Wire `reroute_haul_road` and `reroute_water_pipe` directly into the Select-to-Edit Inspector with live grade & CAPEX delta previews staging cleanly into Stage 5 Blueprint.
5. **V65 — 30-Day Multi-Pit / Multi-Plant / Multi-TSF Stress Verification:** Long-horizon concurrent pushback, dual-plant route-weighted carbon, and dual-TSF freeboard isolation stress test with strict mass/metal/water conservation.
6. **V66 — Deep Coverage Push Batch 3 (`layout.py`, `subsurface.py`, `agent.py`):** Targeted edge-case and error-path tests for multi-link facility deletion, sparse-drillhole IDW edge cases, and agent malformed-tool recovery.
7. **V67 — Multi-Year Monsoon & Pond Drawdown Auto-Pump Ensemble:** Multi-year `monsoon_tropical` + `alpine_snowmelt` + 100-yr storm ensemble verifying zero-discharge setpoint pumping, overflow alerts, and exact `0.0 m³` closure across save/load.
8. **V68 — Valley DEM Campaign Mission Playthrough E2E:** Verify Campaign Missions M1–M4 run end-to-end on `sample_valley.asc` (deferred DEM Blueprint grading, grade-limited haulage, 3-star rubric parity).
9. **V69 — Hot-Path Profiling Pass 2 (`_excavator_xyz`, `Dump.design_capacity_m3`, `_dig_internal`):** Profile and accelerate remaining inner haulage loops by another ~2× while preserving bit-exact balances.
10. **V70 — Student Engineering Glossary & Tooltip Completeness Audit:** Ensure every mining/hydrology/finance KPI across Dashboard, Water Diagram, and Campaign Results has a plain-English student tooltip enforced by automated test.
11. **V71 — Automated `axe-core` WCAG 2.1 AA Contrast & Landmark Audit:** Add headless contrast, focus-order, and ARIA-landmark checks across dark & light themes on desktop, tablet, and phone.
12. **V72 — Deterministic Full-Mine Replay & Export Bundle Diff Gate:** Verify identical seed + identical command sequence yields byte-identical `bundle.zip` (`report.md`, `water.csv`, `economics.csv`, `timeseries.csv`) across fresh processes and save/load splits.

---

## ⏸️ Later / Parked
- **Phase 12 — Cloud / Heroku Hosting & Multi-User Web Deployment:** Per-session isolated worlds, `Procfile` (`gunicorn`), `WhiteNoise`, persistent saves, cloud LLM rate-limiting/BYOK.
- **18B — Underground Transition & Decline Portal:** Optional underground decline portal + stope hoisting loop when an open pit reaches high strip ratio.
- **18C — Interactive Soundscape, Visual Juice & Classroom Report Export:** Optional muted-by-default procedural WebAudio SFX, star-fanfare toast, and 1-click Classroom Engineering Report (PDF/HTML).
- **18D — Classroom Challenge Codes & Replay Ghost:** Shareable challenge codes (`seed_code + mission_id + target_score`) for classmate/lab comparisons.
- **Monte Carlo Uncertainty & GoldSim Water-Balance Interchange:** Stochastic grade/price/rainfall ensembles and standardized GoldSim/R-THYM export schemas.

---

## Open CEO Questions
1. **One-time Windows Firewall Rule (TCP 8001 on TRADMAN):** Non-admin shell cannot add the inbound firewall rule; when convenient, run once in elevated PowerShell to allow LAN + Tailscale access to `:8001`:
   `New-NetFirewallRule -DisplayName "PitCraft Dev 8001 (LAN+Tailscale)" -Direction Inbound -Protocol TCP -LocalPort 8001 -RemoteAddress LocalSubnet,100.64.0.0/10 -Action Allow`
2. **Merge / Staging Sign-Off:** Answered 2026-12-23: approved, merged at `261de70` (tagged `pitcraft-2026-12-23`; Phase 12 & 18B/18C/18D remain parked).

---

## TRADMAN Working Rule — CPU Priority (GoldSim First, CEO 2026-12-22)
- Before starting any CPU-heavy job (full `pytest`, headless browser suites, video renders), check for `C:\Users\jason\GoldSimWork\GOLDSIM_HEAVY_RUN` or any running GoldSim DP client (`DPClient` / GoldSim distributed-processing client).
- If either is present: do **NOT** start heavy jobs — perform light work only (reading, planning, docs, small edits, single tests) or wait and re-check every 10 minutes. Never kill another agent's process; if a heavy job is already running when GoldSim starts, let it finish and do not start the next one.
- Outside GoldSim heavy runs: cap `ffmpeg` at `-threads 2` and run long CPU jobs at below-normal priority.
