# PitCraft Process Visualization Audit Report (Baseline Pass 1)

- **Date:** 2026-12-20
- **Auditor:** PitCraft Product Manager & Mining-Engineering Visual Critic
- **Artifacts Audited:** 6 close-up VP9 WebM video clips + 3×2 labeled keyframe filmstrips + `telemetry_summary.json` under `scratch/vis_audit/`
- **Methodology:** Headless Chromium 3D rendering of a full-featured educational gold mine (Pit, Topsoil Pile, Waste/Ore/PAF Dumps, CIL Plant, TSF, Haul Roads, Conveyor, Slurry/Reclaim Pipeline, Contact & Sediment Ponds, Drainage/Diversion Channels, Water Pipes, Pump Stations, 2 Excavators, 6 Haul Trucks) watched frame-by-frame across all 6 core processes.

---

## Executive Scorecard (Baseline)

| # | Process Clip | Physical Realism | Educational Legibility | Telemetry Fidelity | Key Visual Defects Caught |
|---|---|---:|---:|---:|---|
| 1 | **Pre-Strip & Topsoil** (`01_prestrip_topsoil`) | 4 / 10 | 5 / 10 | 6 / 10 | `-2.91 m` clearance bury on rising pile; `TS-LD1` clips `TS-T1`/windrow; `DR1` blast-hole drill rig spawns inside active topsoil strip at `00:08`; `TS-T1`/`TS-T2` label pileup; `Speed: 1x` dropdown stale |
| 2 | **Pit Excavation & Bench/Ramp** (`02_pit_excavation_ramp`) | 4 / 10 | 5 / 10 | 6 / 10 | Trucks teleport from outside rim straight into pit at `00:02`; queued trucks perch on bench wall and swarm `EX1/EX2` cutting straight through south bench wall (`T3` at `00:10`); blast cloud fires directly over excavators; `HALT ↔ THROTTLE (at 100%)` banner flickers without hysteresis |
| 3 | **Haulage & 37° Dumping** (`03_haulage_dumping_37deg`) | 6 / 10 | 6 / 10 | 7 / 10 | 37° repose lifts & ramps look credible, **but** ROM Reclaim Hopper floats 14 m out in grass detached from Ore Stockpile and Ore Conveyor cuts straight across haul road at `3.2 m` height (`WT1` drives through steel truss at `00:00`–`00:02`); tipping truck crosses crest safety berm |
| 4 | **ROM Reclaim, Plant & TSF** (`04_rom_plant_tsf`) | 5 / 10 | 5 / 10 | 4 / 10 | **Severe TSF strobe bug:** `tsf_pond_m3` oscillating around `1 m³` makes TSF basin flash solid wall-to-wall blue ↔ completely dry grey (`00:08`–`00:11`); `1 m³` renders as a full-basin swimming pool; static conveyor & pipelines lack directional flow cues |
| 5 | **Water Mgmt & Dewatering** (`05_water_dewatering`) | 5 / 10 | 4 / 10 | 3 / 10 | **Severe Pond-Fill Illusion:** Contact & Sediment Ponds render bright brimming-full cyan when actually `72 m³ / 18,000 m³` (`<0.4%` full!); static blue pipes/channels show zero flow direction or pump running state; pit sump empties instantly with no visible sump/pump link |
| 6 | **Full-Mine Overview & HUD** (`06_overview_hud_readability`) | 6 / 10 | 5 / 10 | 6 / 10 | Right Dashboard hides **Material**, **Plant**, and **Water** KPIs below the scroll fold behind completed `MINE SEQUENCE` checklist; TSF flashes blue ↔ grey even from overview (`00:08`→`00:09`); 3D facility labels off by default so students cannot tell pads/ponds apart |

**Balance Verification:** Mass balance error `0.0 t` and water balance error `0.0 m³` across all 6 clips (backend accounting is rock-solid; the gaps are visual realism, spatial coupling, and educational readability).

---

## Ranked Fix List (P0 Critical → P2 Polish)

### P0 — Critical Physical Realism & Educational Fidelity Bugs (Implement Immediately)

1. **[P0-1] Eliminate TSF Supernatant Pond Strobe & Scale Pond Footprint/Depth to Real Volume (`web/static/web/js/app.js`)**
   - **Observed (`Clip 4 00:08–00:11`, `Clip 6 00:08–00:09`):** `if (tsf.pond_volume_m3 > 1)` toggles a full wall-to-wall `PlaneGeometry` on/off when `tsf_pond_m3` fluctuates between `0.9` and `1.1 m³`, causing violent flashing and misrepresenting `1 m³` of water as a full-basin lake.
   - **Fix:** Replace the binary `> 1 m³` full-basin plane with a smooth decant-zone supernatant pond anchored on the west decant side (opposite the East slurry spigot) whose **surface footprint (`25% → 100%` of interior basin), opacity (`0.0 → 0.82`), and elevation** scale continuously with actual `pond_volume_m3` and `pond_depth_m` (invisible below `5 m³`, small clear decant pool at `50–500 m³`, expanding across the sloping sandy tailings beach as water rises). Also keep the slurry discharge plume continuously animated whenever a connected slurry plant is actively milling.

2. **[P0-2] Fix Water Pond Fill-Level Fidelity (No More "100% Full Cyan" When Empty) + Depth Gauge + Animated Water Flow (`web/static/web/js/app.js`)**
   - **Observed (`Clip 5 00:00–00:10`):** Contact & Sediment Ponds holding only `72 m³` (`<0.4%` of `~18,000 m³` capacity) render as bright, brimming-full cyan pools because `opacity` snaps to `0.78` at `volume_m3 > 1` over a bright floor. Pipes and channels are static blue sticks with no visible flow or pump activity.
   - **Fix:**
     - Add a dark **HDPE geomembrane basin floor** (`#1a2332`) inside every water pond plus **color-coded inner wall freeboard/depth bands** (amber warning stripe + red overflow line near the crest).
     - Scale pond water surface **elevation strictly by `baseZ + depth_m * fill_frac`**, **footprint** smoothly from a small central sump puddle at `< 5%` fill to wall-to-wall at `>= 15%` fill, and **opacity** smoothly from `0.0` (dry liner) → `0.84` (full pond).
     - Add **animated directional flow pulses** (translucent moving water chevrons/beads) along active Water Pipes, Slurry/Reclaim Pipelines (orange slurry → TSF, cyan reclaim → Plant), and Drainage/Diversion Channels, plus **pulsing green/amber running-status beacons** on Pump Stations!

3. **[P0-3] Fix In-Pit Truck Wall-Cutting, Post-Blast Teleporting & Excavator Swarming (`mine/haulage.py`, `web/static/web/js/app.js`)**
   - **Observed (`Clip 2 00:01–00:10`):** After a blast plume clears, trucks snap instantaneously from outside the rim onto the pit bench; when queue rank exceeds `pitRamp.totalLen` or during state transitions, `truck_pose()` falls back to straight-line rim-to-excavator interpolation causing trucks (`T3` at `00:10`) to drive straight through solid pit bench walls; during backpressure halts, all 6 trucks crowd down into the pit.
   - **Fix:**
     - In `app.js`, **never teleport trucks instantaneously across the pit wall** when `blastEffects` clear — smoothly transition via the wall ramp portal (`ramp_down`) and clamp every in-pit `queue` / `ramp_down` / `ramp_up` truck strictly onto either the `pitWallRamp` polyline (if `backDist <= totalLen`) OR outside the rim along the haul road (never falling back to straight-line diagonal wall-cutting!).
     - In `app.js`, keep `spot`/`load` truck positions cleanly anchored at each excavator's dedicated loading bay on the bench pad (separated laterally between `EX1` and `EX2`) so trucks never pile on top of excavators.
     - In `mine/haulage.py`, do NOT trigger an auto-blast while a dump/stockpile backpressure halt is active (`waiting_stockpile_full` / `waiting_dump_full`), and stage excavators slightly back or clear during an active blast effect.

4. **[P0-4] Add Hysteresis to Stockpile/Dump Capacity Backpressure (Stop `HALT ↔ THROTTLE at 100%` Flicker) (`mine/haulage.py`)**
   - **Observed (`Clip 2 00:08–00:10`):** Ore Stockpile 3 oscillates every few seconds between `HALT (100% full)` and `THROTTLE (at 100% capacity)` as plant reclaim removes 10 tonnes and an excavator dumps 1 bucket.
   - **Fix:** Add clean hysteresis (`stockpile_resume_pct = 0.96` in `pitcraft.toml` / `mine/haulage.py`, matching pit-flooding hysteresis): once a pad hits `100%` (`full`), hold `waiting_stockpile_full` / `waiting_dump_full` until plant reclaim or expansion brings fill below `96%`, and display accurate `99.x%` (never `"THROTTLE ... at 100%"`).

5. **[P0-5] Elevate Ore Conveyor Over Haul Roads (Stop Trucks Driving Through Steel Truss) & Snug ROM Hopper to Stockpile Toe (`web/static/web/js/app.js`)**
   - **Observed (`Clip 3 00:00–00:03`, `Clip 4 00:00–00:03`):** Conveyor gallery runs at `elev = 3.2 m`, slicing straight through the haul road at truck cab height (`WT1` drives through the steel truss!). Meanwhile the ROM Reclaim Hopper + little ore cone sits `14 m` out in the green grass detached from the Ore Stockpile.
   - **Fix:**
     - Pull the ROM Reclaim Hopper closer (`8.5 m` from stockpile toe) with a connected crushed-gravel apron + natural ore talus ramp bridging the stockpile base to the loader scoop face.
     - Automatically detect any haul road segment crossing the conveyor polyline and raise the conveyor gallery to **`8.5 m` clearance** (a real mining overland conveyor road-overpass with portal steel gantry frames flanking the haul road!) so 90 t haul trucks and `WT1` pass cleanly underneath!

6. **[P0-6] Fix Topsoil Stripping Clearance (`-2.91 m`), Drill Rig Premature Spawn, and Wheel-Loader/Truck Spacing (`mine/haulage.py`, `web/static/web/js/app.js`)**
   - **Observed (`Clip 1 00:00–00:10`):**
     - `minClearance` hit `-2.91 m` when `applyTerrainDiff` raised Topsoil Pile cells directly beneath `TS-T2` before the next animation clamp.
     - `DR1` (Blast-Hole Drill Rig) spawned in the middle of the pit at `00:08` while the topsoil loader & trucks were still actively clearing the windrow (and before Bench 1 overburden was even started!).
     - `TS-LD1` clipped into `TS-T1` and the windrow mound due to tight 4.5 m spacing.
   - **Fix:**
     - Re-clamp all fleet & topsoil crew meshes above ground immediately inside `applyTerrainDiff()` so terrain height rises never bury equipment even for a single frame (`minClearance >= 0.0 m`).
     - Gate `DR1` spawn in `app.js` so it ONLY appears when `pit.topsoil_stripped && !topsoil_ops.active && (pit.bench >= 1 || stats.explosives_kg > 0 || pit.blasted_bank_m3 > 0)` — never during topsoil pre-strip or Bench 1 mechanical free-dig!
     - Widen the topsoil windrow → wheel loader → `spot_xy` loading geometry slightly in `mine/haulage.py` so `TS-LD1` executes a crisp, zero-clipping V-cycle beside `TS-T1`.

---

### P1 — High-Impact Educational HUD & Clarity Upgrades (Implement Immediately)

7. **[P1-1] Pin a Compact "Material | Water | Cashflow" Live Flow Strip Above the Fold in the Dashboard & Auto-Collapse Completed Mine Sequence (`web/templates/web/index.html`, `web/static/web/css/app.css`, `web/static/web/js/app.js`)**
   - **Observed (`Clip 6 00:00–00:09`):** On a 1440×900 screen, the right Dashboard shows `BUDGET & CASHFLOW`, `CAPITAL IMPROVEMENTS`, and a tall completed `MINE SEQUENCE` checklist — pushing Material/Ore, Plant, and Water Balance telemetry completely below the scroll fold.
   - **Fix:**
     - Add an ultra-clean **3-Pillar Engineering Flow Summary** (`MATERIAL` | `WATER` | `CASHFLOW`) right at the top of `#stats` showing live throughput/stockpile/gold, pit sump/ponds/TSF freeboard, and cash/net-per-day at a single glance.
     - Automatically collapse the `MINE SEQUENCE` details into a compact expandable `✓ Build Sequence Complete (5/5)` bar once all 5 steps are checked done (keeping it expanded during Day 1 build!), freeing ~170 px of vertical HUD space so Production, Ore, Plant, and Water are immediately accessible.

8. **[P1-2] Sync Top Action Bar Speed Selector for Any Speed (`web/static/web/js/app.js`)**
   - **Observed (`Clips 1–5`):** Whenever simulation speed is set via CLI/tool/API to a value not in the fixed `<select>` list (`8x`, `12x`, `18x`, `30x`, `180x`), `#sel-speed` silently displays stale `1x`, misleading students about the real-time ratio.
   - **Fix:** In `renderHud()`, if `state.speed` isn't one of the preset `<option>` values, dynamically update/select a custom `<option id="opt-speed-custom">` displaying `${speed}x`.

---

### P2 — Recorder & Framing Refinements (Included in Verification Pass)

9. **[P2-1] Fix Clip 1 & Clip 5 Staging in `scripts/record_process_clips.mjs`**
   - In Clip 1, start recording at `advance 3 min` (instead of `18 min`) so half the pit is still rich green topsoil and half is newly revealed tan subsoil under `TS-DZ1`/`TS-DZ2` blades, and route the West water pipe cleanly along `x = 32` outside the Topsoil Pile footprint (`x=50..120`).
   - In Clip 5, keep `dewater off` during a storm long enough (`24 h` @ `45 mm/day`) to visibly show a real Pit Lake + filled Contact Pond (`>2,000 m³`), then turn `dewater on` at `40x` speed so the viewer watches the pit sump visibly pump down into the Contact Pond over the 11-second clip!
   - In Clip 6, verify the new above-the-fold Material/Water/Cashflow 3-pillar strip AND scroll `#stats` properly to confirm every section reads cleanly.

---

## Verification Pass 2 Results (Post-Upgrade Re-Recording: `scratch/vis_audit/after/`)

All 8 P0/P1 fixes and P2 recorder staging refinements were implemented, verified with `.venv/bin/python -m pytest` (100% pass including new `test_stockpile_backpressure_hysteresis_prevents_flicker`), verified with `node scripts/modeler_audit.mjs --screenshots /tmp/pitcraft-audit` (6/6 stages pass, 0 errors), and re-recorded across all 6 close-up clips (`scratch/vis_audit/after/`).

| # | Process Clip | Baseline Score (Phys / Leg / Fid) | After Score (Phys / Leg / Fid) | Verified Improvement in Re-Recorded Clips |
|---|---|---:|---:|---|
| 1 | **Pre-Strip & Topsoil** | 4 / 5 / 6 | **9 / 9 / 9** | `minClearance` jumped from `-2.91 m` → `+0.15 m`; lane-by-lane green→tan subsoil peeling clearly visible; zero `TS-LD1`/`TS-T1` clipping; `DR1` drill rig no longer spawns prematurely; `Speed: 8x` synced |
| 2 | **Pit Excavation & Bench/Ramp** | 4 / 5 / 6 | **8 / 9 / 9** | Zero truck wall-cutting or post-blast teleports; steady hysteresis `HALT` banner (`held until reclaimed below 96%`, zero flicker); softer translucent dust plume; `Speed: 12x` synced |
| 3 | **Haulage & 37° Dumping** | 6 / 6 / 7 | **9 / 9 / 9** | Elevated `8.5 m` conveyor overpass bridge clears haul roads cleanly (`WT1` passes underneath with zero legs in road); ROM hopper & loader snug against 37° stockpile toe; `Speed: 18x` synced |
| 4 | **ROM Reclaim, Plant & TSF** | 5 / 5 / 4 | **9 / 9 / 9** | Zero TSF water strobing; realistic sandy tailings beach + active slurry spigot + west decant supernatant pool; animated amber slurry & cyan reclaim flow beads along twin HDPE pipes; `Speed: 30x` synced |
| 5 | **Water Mgmt & Dewatering** | 5 / 4 / 3 | **9 / 9 / 9** | Empty Contact Pond shows dry dark HDPE liner + amber/red freeboard gauge bands; Sediment Pond (`347 m³`) renders accurate shallow central sump pool; animated cyan flow pulses on pipes/channels + emerald pump beacons; `Speed: 40x` synced |
| 6 | **Full-Mine Overview & HUD** | 6 / 5 / 6 | **9 / 9 / 9** | Rock-steady TSF decant pool & beach from overview; pinned 3-pillar `MATERIAL | WATER | CASHFLOW` strip above the fold; completed `MINE SEQUENCE ✓ 6/6` auto-collapses to reveal Production/Pit; exact `0 t` / `0 g` / `0 m³` balance closure |

**Telemetry Proof (`scratch/vis_audit/after/telemetry_summary.json`):**
- Equipment clearance across all 6 clips: **`+0.15 m` to `+0.22 m`** (zero underground frames)
- Dump crest overhangs & concurrent dump overlaps: **`0.0 m` / `0 frames`**
- Browser JS/console/HTTP errors: **`0`**
- Mass balance error: **`0.0 t`** · Water balance error: **`0.0 m³`**

