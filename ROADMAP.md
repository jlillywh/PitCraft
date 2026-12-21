# PitCraft roadmap

> **North Star (CEO Jason, 2026-12-20):** **Main audience: STUDENTS.** PitCraft is a physics-based, **FUN** builder/management sim game (SimCity-style builder genre, with an original PitCraft identity, art, and names), balanced with real mining engineering. **Fun and approachable first; every number still physically honest** (zero fake physics, zero loosened mass/volume/metal/water tolerances).
> - **Prioritize:** Phase 15 campaign missions with goals & star scores, Phase 15a seeded "easy" compact geology, clear cause-and-effect feedback (*"Why did my pond overflow?"*), satisfying staged construction animations, a smooth early game, and plain-language tooltips that teach the engineering.
> - **Core 3-Pillar Engineering Ledger:** (1) **Material Management** (drilling, pre-strip, haulage, ore/waste/PAF, milling, tailings), (2) **Water Management** (groundwater, sumps, ponds, channels, TSF reclaim, seasonal storms), and (3) **Cost & Cashflow Flow** (CAPEX, OPEX, metal revenue, NPV/IRR, closure bond).
> - **Student-Friendly Depth:** Phase 16 engineering depth presented as visual, playful systems with an optional *"Engineer View"* for details; Phase 17 AI Co-Pilot framed as a friendly mentor that explains *WHY*.

Status key: ✅ done · 🔄 in progress · 🔜 next · ⬜ not started

## ✅ Phase 1 – Flat ground and haulage loop
Flat terrain, one pre-placed pit area, one excavator, a few trucks, one haul route to a dump.
SimPy cycle (queue, spot, load pass by pass, haul, dump, return). Three.js view with trucks
moving, the pit floor lowering bench by bench, and the dump rising. Commands typed in a text box.

Done (2026-12-17):
- 500 × 400 m flat grid at 1 m cells; pit 80 × 60 × 15 m in 5 m benches; dump 120 × 100 m in 10 m lifts.
- One excavator (SimPy Resource), 3 trucks by default, queueing, pass-by-pass loading.
- Mass ledger (dug = on trucks + dumped) and terrain volume checks, covered by tests.
- Browser: 3D terrain with live diffs, trucks/excavator models, production panel, fleet list,
  play/pause/speed, command console, cursor coordinates, click-to-log coordinates.
- Commands: start, pause, speed, advance, trucks, add/remove truck, pit W L [D], depth, reset, status, help.

## ✅ Phase 2 – Agent and clicking
Step-by-step plan: `docs/phase2-plan.md`.
Click on the map to place waypoints and type commands or plain English; an AI agent turns
requests into tool calls that propose a pit, waste dump, or haul road for confirmation.

Done (2026-12-17):
- Road network (`mine/roads.py`) with vertex snapping, T-junction segment splitting, and Dijkstra shortest-path routing.
- Multi-pit/dump/road layout (`mine/layout.py`) and bare-ground default start (`scenario.start = "bare"`, `"demo"` keeps Phase 1).
- Proposal-based build and control tools (`mine/tools.py`) with geometry checks and JSON schemas: `propose_pit`, `propose_dump`, `propose_haul_road`, `confirm_build`, `cancel_build`, `assign_excavator`, `set_fleet`, `start`, `pause`, `set_speed`, `status`, `describe_mine`.
- Browser map clicking (`/api/click`, `/api/clicks/clear`) with numbered `P1`–`P10` markers, dashed 3D proposal previews, and Confirm / Cancel / Clear points buttons.
- Anthropic tool-use agent (`mine/agent.py`, `mine/agent_prompt.md`) using `ANTHROPIC_API_KEY`, conversation history, token logging, and fake-client tests.
- Gemini tool-use agent adapter (`google-genai`, `gemini-3.8-flash`) set as the default provider via `GEMINI_API_KEY` (Google AI Studio free tier), with Anthropic optional via `pitcraft.toml`.
- Unified console (`/api/say`) running typed commands first (`pit here`, `dump here`, `road`, `confirm`, `cancel`, `assign`) and routing plain English to the agent.

## ✅ Phase 3 – Blasting and swell
Step-by-step plan: `docs/phase3-plan.md`.
Blast a strip to turn in-place rock into loose (blasted) material using the swell factor, then dig it.
Bench-style pit walls (batter angle, berm width), ramps so trucks drive into the pit.

Done (2026-12-18):
- Stepped bench design (`mine/terrain.py`, `[pit_design]`): configurable bench height (5 m), batter angle (70°), and catch berm width (4 m) with inset bench footprints and stepped `design_volume_m3` preview/build calculations; Phase 1 demo keeps vertical walls and exact 72,000 m³ volume.
- Blasting and pit volume ledger (`mine/terrain.py`, `mine/haulage.py`, `mine/tools.py`, `mine/commands.py`, `[blasting]`): `Pit.blast` (in dig order) and `Pit.blast_rect` (current-bench strips), `waiting_for_blast` excavator state, `auto_blast` toggle, explosives tracking (`powder_factor_kg_t = 0.25`), closed pit balance (`design = in-situ + blasted + dug`), and tools/commands (`blast [VOLUME]`, `blast strip`, `autoblast on|off`).
- In-pit haul ramps (`mine/haulage.py`, `[ramp]`): `"ramp_down"` (empty, 20 km/h) and `"ramp_up"` (loaded, 10 km/h) legs sized by `max(horizontal, depth / 0.10)` with 3D rim-to-bench truck pose interpolation and in-pit loading/queueing.
- Browser UI (`web/`): orange-brown blasted-rubble vertex colouring (via `terrain.blasted` and `terrain_diff.blasted`/`unblasted`), top-bar **Blast** button and **Auto-blast** checkbox, blasted bank/loose inventory and explosives stats, ramp and `waiting_for_blast` fleet badges, and pit batter/berm labels.

## ✅ Phase 4 – Geology and exploration
Step-by-step plan: `docs/phase4-plan.md`.
Hidden synthetic ore body (seeded block model, one or two zones, grade decreasing from centre).
Drilling reveals grades at drill holes. Ore vs waste routing by cutoff grade. Ore stockpile.

Done (2026-12-18):
- Seeded 3D synthetic gold block model (`mine/geology.py`, `[geology]`): 5×5×5 m blocks to 100 m depth with two separated ellipsoidal mineralized zones, Gaussian falloff plus subtle noise, floored at `0.05 g/t`; kept hidden from browser snapshots and `describe_mine()`.
- Exploration drilling (`mine/geology.py`, `mine/layout.py`, `mine/tools.py`, `mine/commands.py`, `[drilling]`): vertical downhole assays (`5 m` intervals), immediate tools (`drill`, `drill_grid`, `exploration_summary`) and typed commands (`drill [DEPTH]`, `drill all [DEPTH]`, `drill grid [SPACING] [DEPTH]`).
- Ore stockpiles and cutoff-grade routing (`mine/terrain.py`, `mine/haulage.py`, `mine/tools.py`, `mine/commands.py`): `Dump(kind="ore")` with `propose_stockpile` / `stockpile here`, exact cell-by-cell gold integration in `Pit.dig_with_gold`, truck-level ore vs. waste dispatch (`assign PIT DUMP [STOCKPILE]`, `cutoff GRADE`), and closed mass + gold (metal) balance (`gold_dug_g = gold_on_trucks_g + gold_ore_g + gold_waste_g`).
- Browser UI (`web/`): 3D colour-coded drillhole assay core sticks with grade labels, amber ore stockpile outlines and gold-ochre terrain tint, gold truck bed loads and `ore` fleet badges, top-bar **Drill** button, and **Geology & Ore** stats panel (cutoff, ore/waste tonnes, strip ratio, grade, contained oz, gold balance error).

## ✅ Phase 4b – Graphical map toolbar
Step-by-step plan: `docs/phase4b-plan.md`.
Select and draw pits, waste dumps, ore stockpiles, haul roads, drillholes, drill grids, and
blast strips graphically on the 3D map, plus one-click excavator assignment and cutoff controls.

Done (2026-12-18):
- Structured tool endpoint (`POST /api/tool`) dispatching directly to `mine.tools` without mutating clicked waypoints.
- Left-side `#toolbar` mode dock (`Orbit`, `Drill`, `Drill Grid`, `Pit`, `Waste Dump`, `Ore Stockpile`, `Haul Road`, `Blast Strip`, `Assign & Cutoff`) with live 3D rubber-band previews (`W × L m`, hole count, polyline length), inline tool parameters, and `Esc`/`Enter` shortcuts.

## ✅ Phase 5 – Processing and economics
Step-by-step plan: `docs/phase5-plan.md`.
Plant throughput and recovery, gold produced, costs and revenue dashboard.

Done (2026-12-18):
- Gold processing plant (`mine/plant.py`, `[plant]`): `ProcessingPlant` footprint, continuous SimPy stockpile reclaim (`Dump.reclaim` keeping terrain volume exact), configurable throughput (4,000 t/day) and metallurgical recovery (92%), poured gold (g & oz), tailings solids generation, and closed mass + metal balances (`gold_dug_g = on_trucks + waste + stockpiled + recovered + tailings`).
- Operating economics (`mine/plant.py`, `mine/haulage.py`, `[economics]`): gold revenue ($2,600/oz) vs. mining ($3.20/t), haulage ($0.35/t-km), blasting ($1.50/kg), processing ($18/t), drilling ($120/m), and G&A ($15,000/day), net cashflow, and unit cash cost ($/oz).
- Tools & commands: `propose_plant` / `plant here [W L]`, `set_plant_rate` / `plant rate TPD`, `economics_summary` / `economics`.
- Browser UI (`web/`): 3D processing plant complex (mill hall + 4 CIL leach tanks), **Plant** graphical map toolbar tool, and live **Plant & Economics** HUD panel.

## ✅ Phase 6 – Water and tailings
Step-by-step plan: `docs/phase6-plan.md`.
Slurry to the tailings facility, solids settling into a beach, pond level, reclaim to the plant,
pit dewatering, discharge to the river. Full water and solids balance checks.

Done (2026-12-18):
- Tailings Storage Facility & site-wide water/solids balance (`mine/water.py`, `[tailings]`, `[water]`): `TailingsFacility` basin with perimeter embankments, slurry settling (`45%` solids, `1.40 t/m³` dry density, interstitial pore water `1/1.40 - 1/2.70 = 0.344 m³/t`), supernatant pond level & freeboard, TSF reclaim pumping back to the plant, rainfall/evaporation/seepage, pit groundwater inflow + pit dewatering, controlled river discharge at minimum freeboard, and exact closed water (`0.0 m³` error) and solids (`0.0 t` error) balances.
- Tools & commands: `propose_tsf` / `tsf here [W L [H]]`, `set_dewatering` / `dewater on|off`, `water_balance_summary` / `water`.
- Browser UI (`web/`): 3D TSF embankments + translucent supernatant pond plane + tailings beach tint, **TSF** map toolbar tool, and **Water & Tailings** HUD panel with pit dewatering checkbox.

## ✅ Phase 7 – Real terrain and voice
Step-by-step plan: `docs/phase7-plan.md`.
Load a real DEM (rasterio). Voice input with browser speech recognition.

Done (2026-12-18):
- Real DEM loader (`mine/dem.py`, `[terrain] dem_path`): loads Esri ASCII Grid (`.asc`) and NumPy (`.npy`/`.npz`) natively, GeoTIFF (`.tif`/`.tiff`) via optional `rasterio`, fills nodata, bilinearly resamples onto the grid, and bundles a sample valley/ridge DEM (`data/sample_valley.asc`, ~40 m relief).
- Non-flat terrain support across the stack (`mine/terrain.py`, `mine/world.py`, `mine/haulage.py`, `web/`): exports `original_b64` for exact cut/fill shading on hills, adjusts `BlockModel` datum to cover ridges, raycasts clicks/draws directly against the 3D terrain mesh, drapes outlines over slopes, and adds `load_dem` / `dem flat|sample|PATH` plus a top-bar **Terrain** switcher.
- Browser voice input (`web/`): **Voice** button in the console using `SpeechRecognition` / `webkitSpeechRecognition`, feeding spoken commands and plain-English agent requests directly to `/api/say` with graceful fallback when unsupported.

## ✅ Phase 8 – Mineral presets, ore domains, processing routes & PAF/ARD
Step-by-step plan: `docs/phase8-plan.md`.
Multi-commodity deposit presets (`gold`, `gold_copper`, `copper`, `iron`), weathering/lithology
domains (`overburden`, `oxide`, `transition`, `sulfide`), processing routes (`cil`, `heap_leach`,
`flotation`, `beneficiation`), and PAF vs. NAF waste rock segregation with ARD lime neutralization.

Done (2026-12-18):
- Mineral presets & ore domains (`mine/geology.py`, `[geology]`): `BlockModel` supports `gold`, `gold_copper`, `copper`, and `iron` presets with multi-element grids (`Au`, `Cu`, `Fe`), undulating weathering domains, PAF sulfide flags, and `set_deposit` / `deposit` command.
- Processing routes & multi-metal ledger (`mine/plant.py`, `mine/terrain.py`, `mine/haulage.py`): `cil` (CIL/CIP gold mill), `heap_leach` (oxide heap leach, zero slurry tailings), `flotation` (sulfide concentrator), and `beneficiation` (iron crush-screen, 25% tailings reject) with domain-weighted recoveries, route-specific unit opex, multi-metal revenue, and exact per-element metal balances (`Au`, `Cu`, `Fe`).
- PAF/ARD waste rock & lime neutralization (`mine/water.py`, `mine/haulage.py`, `mine/tools.py`, `[water]`): engineered `PAF Dump` (`propose_paf_dump` / `paf dump here`), 4-destination `assign PIT DUMP [SP] [PAF]` routing, 90% ARD reduction on encapsulated PAF dumps vs. unsegregated waste dumps, hydrated-lime neutralization (`0.74 kg/kg` CaCO3 eq, `$0.25/kg`), `ard treat on|off`, and closed waste-split + acidity balances.
- Save/load (`mine/save.py`), blast dust plume VFX, and browser UI (`web/`): top-bar **Deposit** selector, **Plant** route selector with distinct 3D industrial silhouettes per route, **PAF Dump** toolbar tool & purple containment visuals, multi-commodity & PAF/ARD HUD stats, and lossless save/load round-trip across all Phase 8 state.

## ✅ Phase 9 – Subsurface 3D orebody visualization
Visualize the 3D ore model in place below ground using Three.js `MarchingCubes` smooth grade shells,
`InstancedMesh` 5×5×5 m voxel blocks, interactive cross-section clipping slices, and 3D drillhole interpolation.

Done (2026-12-18):
- Subsurface engine (`mine/subsurface.py`, `GET /api/orebody`, `[drilling].min_holes_for_3d = 4`): defaults to drill-first 3D anisotropic Inverse Distance Weighting (`IDW²`) resource estimation strictly from exploration drillholes, gated until at least 4 holes are drilled (with *Insufficient data → Inferred → Indicated → Measured* resource classification and an explicit off-by-default spoiler toggle to compare against the true deposit), while masking blocks to unmined rock still in place.
- Geological strata & **Core Log** inspector (`mine/geology.py`, `web/`): every 5 m drill interval reports deposit-specific lithology (`OVB`/`OXD`/`TRN`/`SUL`), texture, alteration halo, geotechnical `RQD %`, and `NAF`/`PAF` geochemistry, displayed in a visual stratigraphic column with automated geologist interpretation notes.
- Browser **Subsurface 3D** viewer (`web/`): Three.js `MarchingCubes` nested grade-shell isosurfaces + `THREE.InstancedMesh` block model, X-ray ground opacity & wireframe with unlocked underground camera orbit, WebGL `THREE.Plane` cross-section slicing (E–W / N–S / Depth), true-depth underground drillhole traces, Grade / Ore Domain / PAF–NAF color modes, and a live cutoff slider with real-time in-place tonnage, grade, and contained-metal calculations.
- Investor budget, CAPEX & live cashflow dashboard (`mine/plant.py`, `mine/haulage.py`, `mine/save.py`, `web/`): starts with configurable investor seed funding (`$25M`, tunable via `budget` / `invest` or sidebar controls), tracks itemized infrastructure CAPEX (processing plants, TSFs, lined PAF dumps, haul roads) alongside drilling and operating costs, and plots a live SVG cash-balance & payback curve over time.
- Pre-mining topsoil stripping, free-dig overburden & facility sequencing (`mine/terrain.py`, `mine/haulage.py`, `mine/tools.py`, `web/`): dedicated **Topsoil Pile** tool (`topsoil here W L`), road-gated `Strip Topsoil` (0.5 m organic soil salvaged free-dig with `0 kg` explosives to a road-connected Topsoil Pile), road-gated `Free-Dig OB` (Bench 1 unconsolidated overburden mined with `0 kg` explosives to a road-connected Waste Dump), pre-strip enforcement on the browser **Blast** button and **Blast Strip** tool, and a live 5-step **Mine Sequence** checklist in the sidebar.
- Geotechnical pit-wall slope stability (`mine/geotech.py`, `web/`): Culmann / Mohr–Coulomb wall Factor of Safety (`FoS`) coupled to stepped bench geometry (`batter` + `berm` → overall slope angle), weathering rock-mass strength, and groundwater pore pressure (`ru` tied to pit dewatering), plus 3D stepped catch-berm terrace contours and live wall-stability HUD indicators.
- Capital improvements, multi-excavator loading & ore/slurry transport links (`mine/layout.py`, `mine/haulage.py`, `mine/plant.py`, `mine/tools.py`, `mine/save.py`, `web/`): purchasable additional hydraulic excavators (up to 6 parallel loading bays with articulated 4-DOF IK bucket-to-truck-bed animations), haul trucks (`$1.2M`), excavator bucket/hydraulics upgrades (`$0.6M`, Tier 1–3), and plant capacity expansions (`+2,000 t/d`), plus buildable **Ore Conveyor** (`$450/m`, stockpile → plant) and twin HDPE **Slurry & Reclaim Pipeline** (`$320/m`, plant → TSF) components that physically gate ore processing (`needs_conveyor` / `needs_pipeline`).
- Headless Chrome GUI E2E test harness (`scripts/e2e_gui.mjs`, `tests/test_e2e_gui.py`): zero-dependency native CDP browser walkthrough that starts Django + headless Chrome, verifies zero topbar/panel overlap, exercises panel expand/collapse, drills an exploration grid via canvas drag, inspects Core Log & Subsurface 3D, builds a full mine (Pit, Topsoil Pile, Waste Dump, Ore Stockpile, PAF Dump, Haul Roads, Plant, TSF, Ore Conveyor, Slurry Pipe), verifies physical gating, runs live playback + time-skip + Capital Improvements, and asserts closed mass/gold/water balances with zero JS/API errors.
- Map component hover/click inspector, zero-discharge environmental water balance & **Water Conveyance** toolbar (`mine/water.py`, `mine/layout.py`, `mine/haulage.py`, `mine/tools.py`, `mine/save.py`, `web/`): hovering or clicking any built component in Orbit mode shows live engineering state; site-wide precipitation, evaporation, and pad surface runoff enforce zero discharge by default (routing uncontained runoff/overflow into the mine pit as a visible 3D pit lake coupled to wall FoS); adds **Water Conveyance** drawing tools (`Water Pond`: contact / sediment / evaporation ponds, `Diversion Ch.`, `Drainage Ch.`, `Water Pipe`, `Pump Station`) and live climate presets (`Arid` → `Storm`) with exact closed water balance (`0.0 m³` error).
- Realistic 3D operations, tabletop diorama rendering & CAD UI (`mine/terrain.py`, `mine/autoroute.py`, `mine/haulage.py`, `mine/agent.py`, `web/`):
  - **Earthworks & Haul Network:** 37° angle-of-repose sloped dump lifts with spreading dozers, multi-bay hydraulic truck tipping, ground-level ROM Reclaim Hopper + Wheel Loader, 12 m wide 10%-grade wall-hugging pit spiral haul ramps with safety windrows, 3-stage coupled topsoil stripping (6 m slot-dozing lanes → live subsoil reveal → windrow pile → wheel loader → back-to-front row-layered Topsoil Pile), terrain-aware 16-connected A\* auto haul road router (`≤ 10%` grade with shared trunk spines), and cut-and-fill work pad / road bench grading on non-flat DEMs (`$4.50/m³`).
  - **Museum-Scale PBR Tabletop Diorama (`Three.js`):** ACES Filmic tone mapping, soft real-time directional shadows, atmospheric sky dome, procedural gravel/steel/strata `CanvasTexture` assets, geological cutaway tabletop plinth, pulsing amber safety beacons & headlights, haul-road dust puffs, patrolling dust-suppression Water Truck (`WT1`), rotary Blast-Hole Drill Rig (`DR1`), spinning CIL tank agitators, rising mill stack steam, TSF slurry discharge spigot, Dispatch Shack & floodlight tower, bunded Fuel Farm & Workshop bay, Electrical Substation & overhead power poles, and reflective roadside delineator posts.
  - **UI & Audit:** Safe pre-strip startup sequence (`Strip Topsoil → Free-Dig OB → Start`), instant `Start`/`Pause`, `Restart Sim (Keep Mine)` & `Blank Slate` iteration controls, embedded local Antigravity CLI voice/chat agent, standard desktop Menu Bar (`File`, `View`, `Explore`, `Operations`, `Simulation`), full-height physical-only left `DRAW` toolbar, bottom-center Console bay, and automated 6-stage Modeler Journey & 3D Visual Physics Audit (`scripts/modeler_audit.mjs`).

## ✅ Priority 1 (Before Phase 10.4+) – Process Visualization Watcher & Visual/Sim Fidelity Pass
Done (2026-12-20):
- **Automated Close-Up Video Recorder (`scripts/record_process_clips.mjs`):** Zero-dependency headless Chromium CDP + Playwright `ffmpeg-linux` VP9 WebM recorder capturing 6 targeted 10–12 s close-up clips + labeled 3×2 keyframe filmstrips + `telemetry_summary.json` under `scratch/vis_audit/`:
  1. **Pre-Strip & Topsoil** (dozer lanes, subsoil reveal, windrow pile, wheel loader V-cycle, back-to-front topsoil pad layering)
  2. **Pit Excavation & Bench/Ramp Loading** (excavators on bench, spiral wall ramp, truck spotting/loading/hauling up grade, blast safety)
  3. **Haulage & Multi-Bay 37° Dumping** (haul road traffic, staggered dispatch, multi-bay crest tipping, spreading dozer, 37° repose lifts)
  4. **ROM Reclaim, Processing Plant & TSF Tailings** (ROM hopper + wheel loader, conveyor overpass, mill/CIL tanks + agitators/steam, slurry pipeline, TSF spigot, beach & decant pond)
  5. **Water Management & Dewatering** (pit sump/lake, dewatering pump/piping, contact/sediment ponds, channels, pump stations, zero-discharge balance)
  6. **Full-Mine Overview & Material/Water/Cost HUD Readability** (whole-site legibility, Material/Water/Cost flow comprehension, feedback strip & dashboard clarity)
- **AI Visual Critic & Ranked Audit (`scratch/vis_audit/AUDIT_REPORT.md`):** Watched all 6 baseline & post-fix clips frame-by-frame to catch and eliminate physical/visual defects.
- **High-Impact Simulation & Visualization Upgrades Verified (`pytest` + `modeler_audit.mjs` + Pass 2 re-recording):**
  - Eliminated TSF `1 m³` water strobing; added sloped sandy tailings beach + volume-scaled west decant supernatant pond.
  - Upgraded Water Ponds with dark HDPE geomembrane liners, inner-wall amber/red freeboard bands, and true volume-scaled water levels/sump pools, plus animated directional flow pulses on Water Pipes, Slurry/Reclaim Pipelines, and Channels + pulsing Pump Station status beacons.
  - Added automatic `8.5 m` Ore Conveyor haul-road overpass clearance (zero road-blocking trestle legs) and snug ROM Reclaim Hopper toe integration.
  - Added Phase 10.1 stockpile/dump backpressure hysteresis (`stockpile_resume_pct = 0.96`), eliminated in-pit truck wall-cutting & post-blast teleports, added instant terrain-diff equipment re-clamping (`minClearance >= +0.15 m`), and gated `DR1` blast-hole drill rig out of topsoil/free-dig stages.
  - Added pinned 3-pillar **Material | Water | Cashflow** live flow strip above the fold in Dashboard, auto-collapsing completed `Mine Sequence (✓ 6/6)`, and dynamic custom-speed sync in `#sel-speed`.

## ✅ Phase 10 – Inter-Component Operational Feedback & Realistic Mine Process Coupling
Step-by-step plan: [`docs/phase10-feedback-plan.md`](docs/phase10-feedback-plan.md).
Done (2026-12-20):
Coupled **Build → Operations** across material management, water management, and cost/cashflow so every facility's physical capacity, access, metallurgy, safety, and water state feeds back upstream and downstream:
- ✅ **10.1 Stockpile & Dump Capacity Backpressure → Pit Excavators:** Geometric 37° repose design capacities (`design_capacity_m3`, `fill_pct`, `capacity_state`), weathered shallow overburden leaching (`0–4 m` predominantly barren waste), `≥ 80%` soft excavator throttle (`0.5×`), and `100%` hard backpressure halt with `96%` hysteresis (`waiting_stockpile_full` / `waiting_dump_full`).
- ✅ **10.2 Pit Sump Flooding Gate & Wall FoS Hold:** Pit sump water depth `> 1.0 m` halts excavation (`bench_flooded`) with `0.5 m` dewatering hysteresis; geotechnical wall `FoS < 1.10` triggers `wall_stability_hold` until pore pressure lowers.
- ✅ **10.3 TSF Freeboard Safety Interlock:** TSF freeboard `< 2.0 m` throttles slurry-generating plants to 50% (`tsf_freeboard_throttle`), and `< 0.5 m` halts slurry discharge (`tsf_full_halt`) to prevent dam overtopping; 3D rim status tints.
- ✅ **10.4 Gold / Copper / Iron Metallurgy & Mill Starvation Feedback:** Live ore-domain mismatch diagnostics & alerts (refractory sulfide on Gold Heap Leach, oxidized ore in Copper Flotation, sub-spec `< 52% Fe` iron dilution raising tailings reject and realized Fe price penalty directly in live cashflow) plus `< 4 h` ROM buffer `75%` grinding-mill turndown (`low_feed`) and `starved` halt alerts.
- ✅ **10.5 Haulage & Dump-Crest Congestion + Live Cause → Effect → Fix System Feedback Banner:** SimPy per-dump tipping-bay congestion resources (`1..6` bays from crest width ÷ 18 m), `dump_queue` wait tracking, live Fleet Advisor (dump-crest congestion, over-trucked excavator queues, under-trucked excavator idleness), and structured `Cause → Effect → Fix` `#feedback-strip` banner + 3-pillar Material/Water/Cashflow HUD.

## ✅ Phase 11 – Interactive Component Editing, Dynamic Model Changes & Flagship AI Co-Pilot
Done (2026-12-20):
Real mining engineering is iterative: learners can inspect, reconfigure, expand, and adapt an existing mine mid-run and watch **equipment, pumps, and earthworks execute those changes in simulated time** (zero instant teleporting edits):
- ✅ **Select-to-Edit Engineering Drawer (`#map-inspector` + `#insp-actions`):** Clicking any built facility in Orbit mode opens its contextual live Modify/Configure drawer (`Pit`, `Waste Dump`, `Ore Stockpile`, `PAF Dump`, `TSF`, `Water Pond`, `Processing Plant`, `Pump Station`).
- ✅ **Mid-Run Pit Deepening & Slope Redesign (`Pit.redesign`, `modify_pit`):** Deepen target pit depth or flatten/steepen batter & catch berm angles for remaining unexcavated benches while keeping already-dug benches untouched and mass/volume conservation exact (`0.0` error).
- ✅ **Active Pond & TSF Water-Level Setpoints (`set_water_setpoint`, `toggle_pump`):** Set target water depth on Water Ponds or target freeboard on TSFs so connected Pump Stations & Water Pipes pump down water over simulated hours/days, alerting if no active downstream conveyance or receiving storage exists.
- ✅ **Pad Lift Expansions & Staged TSF Embankment Raises (`Dump.expand_lifts`, `expand_dump_capacity`, `TailingsFacility.raise_embankment`, `raise_tsf_dam`):** Expand Waste/Ore/PAF lift limits (with 3D expanded lift envelope wireframe) or schedule progressive `+3 m` TSF crest raises (`staged=True`, `1.5 m/day` with distinct compacted-rockfill collar & amber construction target wireframe — zero instant pop-in), plus 3D glowing cyan Pit target-design floor wireframes and emerald Pond/TSF target setpoint rings.
- ✅ **Embedded AI Engineering Tutor, Guided Beginner Mission & 3 Commodity Starter Scenarios (`mine/scenarios.py`, `load_scenario`, `engineering_tutor`, `#mission-guide`, `#tutor-chips`):** One-click real-world starter mines (`Gold Oxide Heap Leach`, `Copper Porphyry Flotation`, `Iron Ore Beneficiation`), a 6-stage interactive Beginner Guided Mission bar (`Explore → Pre-Strip → Haulage → Process → Water → Living Expansion`) with stage-aware `Tutor Hint`, and clickable AI Tutor chips delivering live Cause → Effect → Fix guidance while driving the 3D camera and Select-to-Edit drawer.
- ✅ **Pillar-4 Quality, Responsive & Multi-Theme Audit (`scripts/pillar4_gui_audit.mjs`, `scripts/audit_commodities.mjs`, `tests/test_tool_js_parity.py`):** Added self-evident stale-server `/api/tool` error diagnostics + JS-to-Python tool registry parity test, responsive tablet (`1024×768`) and phone (`390×844`) layouts, `prefers-color-scheme: light` daylight theme, 4 `View → Workspace Presets` (`Build Mode`, `Watch Operations`, `Water Balance`, `Geology X-Ray`), zero-truncation 3-pillar HUD, multi-commodity Plant Inspector, and automated 6-viewport/theme × 3-scenario regression suite.
- ✅ **Phase 11b / 13B – True Lateral Pit Pushbacks, Pad Footprint Extensions, Live Delta Previews & 3D Network Highlighting (`Pit.pushback_lateral`, `Dump.expand_footprint`, `pushback_pit`, `expand_dump_footprint`, `preview_modification`):** Stage Phase 2 lateral pit pushbacks and pad footprint extensions via simulated excavation/fill (zero instant cuts/fills, road-crossing & overlap guard, dynamic spiral wall-ramp re-anchoring, SimPy tipping-bay resizing, lossless save/load roundtrip, `0.0` balance error), live pre-confirm CAPEX/FoS/ore/capacity delta previews inside the Select-to-Edit Inspector (high-contrast dark & light themes), and 3D upstream (amber) / downstream (cyan) facility network highlighting on select.

## ⬜ Phase 12 – Cloud / Heroku Hosting & Multi-User Web Deployment *(Deferred — Later Milestone)*
Explicitly deferred until local gameplay, educational process depth, and iterative living-mine workflows are dialed in.

Planned future scope:
- **Per-Session Isolated Worlds:** Replace the module-level `mine.world` singleton with session-scoped `World` instances (signed cookie / session ID registry with idle TTL eviction, memory caps, and thread safety).
- **Cloud Hosting Packaging (Heroku):** `Procfile` (`gunicorn`), `WhiteNoise` static serving (with vendored Three.js), environment-driven `DEBUG=0`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, HTTPS redirect, `/healthz` readiness probe, persistent DB/object saves, and bundled starter scenarios.
- **Cloud LLM Provider Parity & Safety:** Hosted Gemini/Anthropic API support via Config Vars, per-session rate limits, token/turn budgets, and optional Bring-Your-Own-Key (BYOK).

## 🔜 Phase 13 – Deep Local Mining Engineering & Hydrology
1. ✅ **13A — Seasonal Climate Time-Series, Storm Surge Hydrology & GoldSim-Style Water Balance Flow Diagram:** Multi-year wet/dry seasonal rainfall & evaporation regimes (`steady`, `temperate_seasonal`, `monsoon_tropical`, `arid_desert`, plus custom 12-month arrays via `set_climate_profile`), analytically integrated 1-in-100-year design storm surges (`trigger_storm_event` with triangular SCS hyetograph & live Storm Surge feedback alert), lossless save/load persistence, and an interactive GoldSim-style SVG Water Balance Flow Diagram + 365-day Seasonal Hydrograph (`#water-diagram-panel`, click-node 3D inspection, exact `0.0 m³` closure).
2. ✅ **13B — True Lateral Pit Pushbacks & Phase-2 Expansion Polygons:** Completed above in Phase 11b/13B (`Pit.pushback_lateral`, `Dump.expand_footprint`, live pre-confirm delta previews, 3D upstream/downstream network highlighting, road-crossing guard, and wall-ramp re-anchoring), plus **Phase 13A/13B Visual & Simulation Realism Audit** (`scripts/record_phase13_audit.mjs`: eliminated 5–7 m mid-air equipment floating during pushback relocations & blast-hold returns via ground-hugging `moveToward`, refined translucent blast dust wisps & skipped stale plumes on multi-hour time-skips, fixed `#fp-mat-sub` ellipsis truncation and `1280px` toolbar clipping).
3. ✅ **13C — Mine Closure, Progressive Rehabilitation & NPV/IRR Lifecycle Economics:** Re-spread salvaged organic topsoil from Topsoil Pile onto finished waste/PAF dump lifts (`rehabilitate_dump` with exact `0.0 t` topsoil balance closure, 3D reclaimed vegetation overlay + emerald outline, and reduced environmental closure bond), shift availability factor (`set_shift_availability`), and full mine-life NPV (@8%), IRR (bisection solver), payback, and closure bond metrics (`compute_lifecycle_economics`, `closure_economics_summary`, Dashboard KPIs, lossless save/load).
## ✅ Phase 14 – Blueprint Mode & Automated Staged Construction *(Done 2026-12-20 — Inbox #9)*
The Blueprint stage is its own mode and is the **driver of the simulation**: lay out the entire mine plan in 2D top-down blueprint view as planned footprints first (pits, dumps, stockpiles, TSF, ponds, plant, haul roads, pipes, laydown/early works) — nothing exists until the simulation builds it in dependency order. **Mine expansions use the exact same Blueprint process** (pit pushbacks, pad extensions, TSF raises, new dumps, and Phase 11 select-to-edit expansions draft a blueprint change, preview cost/schedule, approve, and build progressively while operations continue).

**Design Note:**
- **UX Flow:** Toggle `Blueprint Mode (2D)` in the toolbar/View menu → camera smoothly snaps to top-down 2D plan view with a blueprint grid overlay. Every draw/propose tool places **planned** dashed-cyan footprints (zero instant 3D construction, `$0` upfront CAPEX, live estimated total CAPEX & schedule readout). Clicking **Approve & Build Mine** returns to 3D and executes the staged construction queue in simulated time with a live Construction Schedule HUD pill and animated civil earthworks equipment. Mid-run expansions from the Select-to-Edit Inspector draft directly into the Blueprint queue with cost/schedule preview and build progressively while operations continue (removing instant-build expansion paths).
- **Data Model (`planned` → `building` → `built`):** Separate planned (blueprint) from built (as-constructed) state for every component (`Pit`, `Dump`, `Plant`, `TSF`, `WaterPond`, `Road`, `Conveyor`, `Pipeline`, `Channel`, `WaterPipe`, `Pump`) via `BlueprintPlan` (`mine/construction.py`): each `ConstructionTask` stores `id`, `stage`, `kind`, `target_id`, `label`, `geometry`, `depends_on`, `duration_s`, `elapsed_s`, `capex_usd`, `capex_spent_usd`, `equipment_label`, `status`, and `payload`. A site-level `early_works` block auto-sites the temporary construction office trailer, equipment laydown/stockyard pad, and initial pit access road.
- **Sequencing & Durations (Dependency-Ordered SimPy Process):**
  1. *Stage 1 — Early Works (`12–24 h`):* Site office trailer, equipment laydown/stockyard, initial pit access road.
  2. *Stage 2 — Roads, Channels & Water Pipes (`~6 h / 100 m`):* Grade haul roads, excavate diversion/drainage channels, lay dewatering pipes & pump stations.
  3. *Stage 3 — Pad Site-Prep & Liners (`12–18 h / pad`):* Topsoil Pile, Waste/PAF Dumps, Ore Stockpile, Water Ponds (progressive CAPEX debit as each builds).
  4. *Stage 4 — Heavy Facilities & Conveyors (`24–48 h / unit`):* Processing Plant, Ore Conveyor, Slurry Pipeline, TSF starter dam.
  5. *Stage 5 — Blueprint Expansions (concurrent with operations):* Pit pushbacks, pad extensions, dump lift expansions, TSF embankment raises, and new mid-run facilities drafted in Blueprint, previewed, approved, and built progressively.
- **Migration & Backwards Compatibility:** Existing saves (`save.py`), `load_scenario` presets, and direct `propose_*`/`confirm_build` outside Blueprint Mode load/default to `build_status = "built"` (`build_progress = 1.0`). `save.py` serializes `blueprint` state (`mode`, `early_works`, `tasks`, `facility_status`) losslessly.

**Dev Inbox Triage (IDs #7–#8):**
- **Inbox #7 (Day counter bug after 30-day fast-forward):** Fixed in `app.js` (`updateHud(state)` runs before `applyTerrainDiff`/`updateLayout` inside a guarded try/catch); add an explicit `advance 30 d` → `Day 31` regression assertion in the browser audit.
- **Inbox #8 (Stockpile tipping / dozer spreading / FEL reclaim hopper animations):** Core 3D elements are in place (multi-bay dump-crest tipping, stockpile spreading dozer, ROM wheel loader + reclaim hopper); schedule a focused choreography polish pass to make the dozer push-across-lift and FEL scoop-to-hopper cycles unmistakably legible in close-up.

## ✅ Phase 13D – Grade-Limited Real DEM Haulage & Custom GeoTIFF Site Import *(Done 2026-12-20)*
- Coupled rimpull-limited uphill & retarder-limited downhill truck speeds to actual 3D terrain slope (`Route.travel_profile`, `MineSim._surface_travel_time_s`, `max_route_grade_pct`, `haul_grade_penalty_pct`, bit-for-bit identical flat-ground speeds), added hardened `POST /api/dem/upload` (20 MB cap, magic-byte & extension validation, server-generated filenames for `.asc`/`.npy`/`.npz`/`.tif`), and added interactive `reroute_haul_road` & `reroute_water_pipe` tools (`tests/test_phase13d_dem_haulage.py`).

## ✅ Phase 15 – Campaign Missions & Seeded Procedural Geology *(Done 2026-12-20)*
- **15a ✅ — Seeded Procedural Geology:** Reproducible stochastic orebody generator with shareable seed codes (`AU-EASY-42`, `CU-STD-1337`, `FE-HARD-9001`, `AUCU-EASY-77`) and difficulty presets (*Easy* = compact, shallow high-grade oxide core so beginners succeed; *Standard* = Phase 4 baseline; *Hard* = dispersed deeper lenses with thicker overburden & shallower sulfide/PAF), `set_geology_seed` tool, UI seed picker, and full reproducibility tests (`tests/test_phase15a_seeded_geology.py`).
- **15 ✅ — Student Campaign Missions:** 4-mission student campaign on top of the Blueprint core loop (`First Gold Pour Under Budget`, `Zero-Discharge Wet Season`, `Fleet Throughput Target`, `Positive-NPV Responsible Closure`) with 3-star Cost/Time/Safety scoring, plain-English *why* breakdown results screen, persistent unlock progression (`mine/missions.py`, `#campaign-panel`, `list_campaign_missions`, `start_campaign_mission`, `evaluate_campaign_mission`), unit tests (`tests/test_phase15_campaign_missions.py`), and First-10-Minutes Onboarding Playtest E2E (`scripts/test_phase15_onboarding_e2e.mjs`).

## ✅ Phase 16 – Mining Engineering Depth *(Done 2026-12-20 — Visual, Playful Systems + Optional "Engineer View")*
- **16a ✅ — Block Model Pit & Cutoff Optimisation:** Nested RF 0.65 Starter & RF 1.0 Ultimate pit shell optimiser (`mine/optimize.py`, `optimize_pit_and_cutoff`) + 8-point Lane-style discounted NPV cutoff grade curve + 3D cyan/magenta wireframe shell overlay (`tests/test_phase16a_pit_cutoff_opt.py`).
- **16b ✅ — Truck Dispatch Optimisation:** Queue-aware dynamic GPS truck dispatch (`set_dispatch_mode`) vs fixed assignment with live side-by-side KPI comparison & productivity gain (`tests/test_phase16b_dispatch_opt.py`).
- **16c ✅ — Blasting Fragmentation (Kuz-Ram):** Cunningham Kuz-Ram model (`mine/energy_blast.py`, `set_powder_factor`) coupling ANFO powder factor (`0.15–0.55 kg/t`) to rock P80 (mm), mill throughput multiplier, and grinding specific energy (`kWh/t`).
- **16d ✅ — Fuel, Energy & Carbon Ledger + Student/Engineer View UI:** Scope 1 diesel + ANFO + Scope 2 route-specific plant electricity (`kWh/t` × grid factor) with student-friendly `A`/`B`/`C` Carbon Rating, Dashboard `Engineering & Sustainability` section with optional `Engineer View` toggle, and visual audit clip (`scripts/record_phase16_audit_clip.mjs`, 0 console/CSP errors).

## ✅ Phase 17 – Friendly AI Mentor & Blueprint Reviewer *(Done 2026-12-20)*
- Deterministic engineering rule engine (`mine/mentor.py`, `review_blueprint`) checking ore sterilization beneath dumps, TSF sizing vs slurry plant tonnage, haul road grades > 10%, 1-in-100-yr storm pond capacity, pit wall FoS < 1.30, and missing topsoil salvage — returning an `A+`–`C` grade, exact engineering facts, friendly student **WHY** explanations, and one-tap Blueprint fix buttons inside `#mentor-panel` (100% safe DOM `textContent`, `tests/test_phase17_blueprint_mentor.py`, visual audit clip `scripts/record_phase17_mentor_clip.mjs`, 0 console/CSP errors).

## ⏸️ Later / Parked
- **Phase 12 — Cloud / Heroku Hosting & Multi-User Web Deployment:** Per-session isolated worlds, `Procfile` (`gunicorn`), `WhiteNoise`, persistent saves, cloud LLM rate-limiting/BYOK.
- **Monte Carlo Uncertainty:** Grade, commodity price, and seasonal rainfall stochastic ensembles.
- **GoldSim Water-Balance Export / R-THYM Pipeline Link:** Standardized export/interchange for civil/hydrological modelling.
- **Teaching Curriculum & Demo Mode:** Guided university/industry classroom modules.

## Quality gaps (`WEB_APP_STANDARDS.md` audit — close 1 gap/shift with automated check)
1. ✅ **Strict CSP header + automated enforcement test:** Added `web/middleware.py` (`ContentSecurityPolicyMiddleware` with per-request cryptographic nonce, zero `'unsafe-inline'`/`'unsafe-eval'` in `script-src`, `object-src 'none'`, `frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`) + `tests/test_csp_security.py`.
2. ✅ **`innerHTML` escaping audit (Quality Gap #2):** Replaced raw `innerHTML` with safe DOM `textContent` for user save names (`refreshSavesList`) and Inspector rows (`insp-rows`), escaped fleet state labels with `escHtml`, verified feedback alert escaping, and added `tests/test_xss_escaping.py` (including server-side XSS/path-traversal save-name check).
3. ✅ **Reliability — Unhandled promise rejections & human fetch errors (Quality Gap #3):** Upgraded `post()` in `app.js` to surface human-readable network/CSRF/server messages (never raw HTML or bare HTTP codes), wired `unhandledrejection` tracking in `pillar4_gui_audit.mjs`, and added `tests/test_reliability_errors.py` (verifying zero Python tracebacks on 400 errors).
4. ✅ **Accessibility (WCAG 2.1 AA basics — Quality Gap #4):** Added `aria-label` to all 13 icon-only buttons in `index.html`, high-contrast `:focus-visible` keyboard focus rings in `app.css`, and `tests/test_accessibility_wcag.py` (axe-core headless check queued for pre-staging).
5. ✅ **Security hardening (Quality Gap #5):** Added sliding-window `EndpointRateLimitMiddleware` (`/api/say`, `/api/command`, `/api/tool`, `/api/dem/upload` returning HTTP 429 + `Retry-After`), `scripts/release_security_audit.py` (`pip-audit` + `.env` secret scan), `tests/test_rate_limit_and_deps.py`, and DEM upload magic-byte/size/server-filename validation.
6. ✅ **Performance & Release Hygiene (Quality Gap #6):** Added `scripts/perf_longtask_audit.mjs` (first-load & `< 200 ms` main-thread long-task tracker with Lighthouse-style composite score), `CHANGELOG.md`, `DEPLOY_LOG.md`, and `tests/test_release_hygiene.py`.
7. ✅ **First-10-Minutes Student Onboarding Playtest:** Automated E2E playtest (`scripts/test_phase15_onboarding_e2e.mjs`) verifying a new student opens Campaign Missions, starts Mission 1 (`AU-EASY-42`, 2D Blueprint Mode), builds and pours `>= 250 oz Au`, sees the 3-star Results Breakdown, and unlocks Mission 2 with zero console/CSP/rejection errors.

## ✅ Phase 18A – Living Mine News Ticker (Dynamic Market & Weather Events) *(Done 2026-12-21)*
- Deterministic, seed-reproducible market & weather events (`mine/events.py`: Gold/Copper/Iron price rallies & dips, diesel fuel spikes, surprise 85 mm/12 h monsoon cloudbursts, haul-truck mechanical breakdowns) with student-friendly decision popups (*Option A vs Option B* real engineering trade-offs), strictly incremental revenue/OPEX accounting, save/load persistence (`mine/save.py`), tools (`trigger_market_event`, `respond_market_event`, `set_news_events`), compact `#news-ticker` HUD + safe-DOM `#event-modal`, pytest suite (`tests/test_phase18a_news_events.py`), and visual audit clip (`scripts/record_phase18a_events_clip.mjs`, 0 console/CSP errors).

## ✅ Phase 19 – End-to-End Simulation Verification Suite (V1–V7) *(Done 2026-12-21)*
Systematic stage-by-stage verification of every mine-building process with per-step machine-readable traces (`mine/trace.py`), deterministic seeded scenarios (Gold, Copper, Iron + campaign missions), strict conservation invariants + independent hand calculations, and a collected verification report in `docs/VERIFICATION.md`:
- ✅ **V1 — Blueprint:** layout validation (bounds, overlaps, road crossing, ore sterilization), CAPEX & schedule preview vs. hand calculations, seeded determinism (`tests/verify/test_v1_blueprint.py`, `mine/trace.py`, `docs/VERIFICATION.md`).
- ✅ **V2 — Staged Construction:** dependency order, durations, equipment, cost burn, nothing exists before built, and concurrent mid-run expansions (`tests/verify/test_v2_construction.py`; fixed missing `dump_lift` preview branch in `mine/tools.py`).
- ✅ **V3 — Mining & Haulage:** tonnes mined = hauled = delivered, pit bank-volume conservation, grade-limited DEM cycle times vs. hand calc, dispatch KPIs (`tests/verify/test_v3_haulage.py`).
- ✅ **V4 — Processing:** metal/stockpile conservation, hand-calc recovery & throughput cap, Kuz-Ram fragmentation coupled to live mill rate (`tests/verify/test_v4_processing.py`; fixed missing Kuz-Ram throughput coupling in `mine/haulage.py`).
- ✅ **V5 — Water & Tailings:** per-step closed water & tailings solids balance through 100-yr storm, TSF beach/freeboard hand-calc, seasonal hydrology (`tests/verify/test_v5_water_tailings.py`).
- ✅ **V6 — Economics, Energy & Carbon:** cashflow/unit-cost reconciliation, independent DCF NPV/IRR/payback, and Scope 1/2 energy & carbon ledger (`tests/verify/test_v6_economics_energy.py`).
- ✅ **V7 — Closure:** progressive 50% → 100% rehab areas/cost vs. hand calc, exact topsoil salvage/re-spread conservation, closure bond reduction & save round-trip, Mission 4 `3/3★` end state (`tests/verify/test_v7_closure.py`).
- ✅ **V8 — Unbroken Lifecycle & Browser-to-Engine HUD E2E:** single-run V1 → V7 greenfield-to-closure trace + save/load (`tests/verify/test_v8_full_lifecycle_trace.py`) and live Chromium HUD-vs-engine reconciliation across all 7 stages (`scripts/test_v1_v7_browser_e2e.mjs`, `jsUpdateMsP95=1.0ms`, `geometries=66`, `0` errors; upgraded Dashboard `#s-rehab-pct` to show `100% dumps (site %)`).
- ✅ **V9 — TSF Robustness Verification:** independent plain-Python reference model (`tests/verify/tsf_reference_model.py`), per-TSF `tsf.flux` ledger (`mine/water.py`, `mine/haulage.py`, `mine/save.py`), 22-year multi-raise run, `dt` convergence, 365-day drought, 100-yr storm, randomized property-based stress (`tests/verify/test_v9_tsf_robustness.py`), plain-English report in `docs/VERIFICATION.md`, and Sim-vs-Reference SVG/PNG plots (`previews/pitcraft/v9_tsf_robustness.{svg,png}`).
- ✅ **V10 — Physical TSF Wet-Pool Evaporation & Full-Site Water Network Robustness:** upgraded TSF evaporation to conical wet supernatant pool (`1.0×`) + moist tailings beach (`0.25×`) (`mine/water.py`, `mine/haulage.py`, `pitcraft.toml`, `ASSUMPTIONS.md`), verified against hand calculations, 5-year interconnected multi-pond/pipe/channel/setpoint/TSF stress run, diversion channel 50% runoff cut, and PAF/ARD hydrated lime stoichiometry (`tests/verify/test_v10_site_water_network_robustness.py`).
- ✅ **V11 — Geotechnical Slope Stability, Wall FoS & Pit Pushback Robustness:** fixed real C⁰ Culmann FoS cliff across `alpha <= phi + 0.5` in `mine/geotech.py` (where widening berms previously dropped FoS `1.69 → 1.09`), verified monotonic geometry/pore-pressure invariants, live FoS halt & slope-flattening recovery, and all 4 cardinal lateral pit pushbacks (`tests/verify/test_v11_geotech_pushback_robustness.py`, `7/7` pass; `25/25` with Phase 10/11 regressions).
- ✅ **V12 — Subsurface 3D Resource Estimation, Ore-Domain Metallurgy & Drill-Infill Robustness:** fixed real IDW over-smoothing bug in `mine/subsurface.py` by capping each block to `max_samples = 12` nearest drill samples (`np.argpartition`, standard JORC/NI 43-101 IDW practice), restoring strict infill convergence (`RMSE 1.240 → 0.388 → 0.261 g/t` for `4 → 9 → 25` holes), and verified JORC class thresholds, cutoff grade-tonnage monotonicity across all 4 commodities, dynamic mined-block carving, ore-domain metallurgy penalties (Au sulfide on heap leach, Cu oxide on flotation, Fe silica dilution), and Au-Cu dual-metal conservation (`tests/verify/test_v12_subsurface_metallurgy_robustness.py`, `9/9` pass; `32/32` with subsurface/geology/plant/owner regressions).
- ✅ **V13 — Save/Load Round-Trip, Day-1 Restart & 30-Day Campaign Replay Integrity:** fixed real serialization & rewind gaps in `mine/save.py` and `mine/world.py` (`iron_revenue_penalty_usd`, `powder_factor`, `dispatch_mode`, campaign mission progress, `max_lifts`, `target_freeboard_m`, `target_depth_m`, `climate_profile`, `_last_construction_t`), and verified lossless mid-run/mid-expansion save/load, Day-1 rewind, and 30-day unattended multi-system replay stability (`tests/verify/test_v13_save_restart_replay_integrity.py`, `4/4` pass; `16/16` with save/restart/events/owner regressions).
- ✅ **V14 — Pit Shell Optimizer, Blueprint Mentor Rules & Contract Verification:** fixed real route-cost lookup bug in `mine/optimize.py` (`unit_cost_usd_t` → `cost_usd_t` + route-specific `default_recovery`, which previously overcharged Iron `$6/t` and Heap Leach `$7/t` pit optimization at `$18/t`), verified sloped-wall pit shell hand calc & slope-cone monotonicity, nested RF/Lane NPV curves across Gold/Copper/Iron, all 6 Blueprint Mentor rules + executable one-tap fixes, and `/api/tool` contracts (`tests/verify/test_v14_optimizer_mentor_contracts.py`, `7/7` pass; `25/25` with Mentor/tools/owner regressions).
- ✅ **V15 — Real DEM Terrain, 3D Auto-Router, Pad/Road Earthworks & Repose Dump Geometry:** fixed accordion sawtooth zigzags & parallel switchback duplication in `mine/autoroute.py` (C⁰ grade penalty + turn penalty + true trunk-and-branch T-junctions) and added symmetric convex Lipschitz `<= max_grade` longitudinal projection, sub-cell interpolation & parent-road protection to `mine/terrain.py:grade_road_corridor()` — dropping bundled Valley DEM auto-routed max grade from `20.89% → 8.49%` (clearing Blueprint Mentor's grade warning cleanly) and verifying DEM loaders, pad cut/fill balance, cliff detours, `37°` repose dump apex/expansion/reclaim conservation, and `RoadNetwork` Dijkstra symmetry (`tests/verify/test_v15_dem_autoroute_earthworks_robustness.py`, `7/7` pass; `44/44` with DEM/autoroute/roads/terrain/mentor/owner regressions).
- ✅ **V16 — Multi-Excavator Fleet Stress, Conveyor/Pipeline Gating & Living-Mine Feedback Robustness:** fixed real Cloudburst Option A bug in `mine/haulage.py` (`self.dewater_pit = True` → `self.dewatering_on = True`, which previously left pit dewatering OFF when students chose Pre-Emptive Dewatering Surge!), and verified physical `needs_conveyor` → `needs_pipeline` → `running` plant gating, 4-excavator/12-truck stress & CAPEX accounting, stockpile `80%`/`100%`/`<96%` hysteresis & `<4 h` low-feed/starvation alerts, and all 5 Living Mine events with exact expiration & cashflow closure (`tests/verify/test_v16_fleet_gating_events_robustness.py`, `4/4` pass; `11/11` with Phase 18A/owner regressions).
- ✅ **V17 — Campaign Missions (M1–M4), Starter Scenarios & Live Star-Scoring Integrity:** fixed real `wall_fos` key mismatch bug in `mine/missions.py` (`pit_wall_fos` → `wall_fos`, which previously defaulted FoS to `2.0` and awarded Star 3 even on collapsing pit walls `< 1.30`!), and verified all 16 live mission stats keys, `0/1/2/3★` rubrics, `M1 → M4` unlock chain & high-water `best_stars` persistence, all 3 commodity starter scenarios over 48 h, and all 4 mission launch configs (`tests/verify/test_v17_campaign_missions_robustness.py`, `9/9` pass; `15/15` with Phase 15/owner regressions).

## ⏸️ Later / Parked
- **18B — Underground Transition & Decline Portal:** Optional underground decline portal + stope hoisting loop when an open pit reaches high strip ratio.
- **18C — Interactive Soundscape, Visual Juice & Classroom Report Export:** Optional muted-by-default procedural WebAudio SFX, star-fanfare toast, and 1-click Classroom Engineering Report (PDF/HTML).
- **18D — Classroom Challenge Codes & Replay Ghost:** Shareable challenge codes (`seed_code + mission_id + target_score`) for classmate/lab comparisons.

## Open CEO Questions
- **Push Stages V16 and V17 to GitHub?** Both verification stages fixed real gameplay bugs (Cloudburst dewatering switch and campaign mission pit-wall safety scoring) with all automated tests passing — recommend approving a push to GitHub.
  - Details: Local commits (`18b86f2` V16 + V17) fix `mine/haulage.py:respond_market_event()` (`dewatering_on = True`) and `mine/missions.py:evaluate_mission()` (`wall_fos`), adding 13 new verification tests across `test_v16_fleet_gating_events_robustness.py` and `test_v17_campaign_missions_robustness.py` (`15/15` V17 suite green); Phase 18B/18C/18D remain parked.
