# PitCraft roadmap

> **Product Direction (Updated 2026-12-19):** PitCraft started as a local brainstorm prototype and has grown into a long-term **hosted educational 3D mining engineering simulator** (Gold, Copper, Iron). The roadmap now prioritizes **(1) hosting PitCraft cleanly on Jason's Heroku site** and **(2) elevating live chat/voice interaction with an embedded AI mining-engineer agent into a flagship core capability**, alongside realistic inter-component operational feedback loops.

Status key: ✅ done · 🔜 next · ⬜ not started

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
- Realistic 3D operations & CAD UI redesign (`mine/terrain.py`, `mine/haulage.py`, `mine/agent.py`, `web/`): 37° angle-of-repose dump lifts with spreading dozers, multi-bay hydraulic truck tipping, ground-level ROM Reclaim Hopper + Wheel Loader, 12 m wide 10%-grade wall-hugging pit spiral haul ramps with safety windrows, safe pre-strip startup sequence (`Strip Topsoil → Free-Dig OB → Start`), embedded local Antigravity CLI voice/chat agent, standard desktop top Menu Bar (`File`, `View`, `Explore`, `Operations`, `Simulation`), Row 2 Playback & Quick-Action bar, full-height physical-only left `DRAW` toolbar, and bottom-center Console bay.

## 🔜 Phase 10 – Inter-Component Operational Feedback & Realistic Mine Process Coupling
Step-by-step plan: `docs/phase10-feedback-plan.md`.
Turn PitCraft into a coupled educational mine systems simulator (Gold, Copper, Iron) where every component's physical capacity, access, safety, and water state feeds back into upstream and downstream operations:
- **10.1 Stockpile & Dump Capacity Backpressure → Pit Excavators:** Geometric pad capacities (`design_capacity_m3` with 37° repose), ≥ 80% soft excavator throttle with advisory, 100% hard backpressure pause until mill reclaim or new pad capacity relieves it.
- **10.2 Pit Access Progression, Wall FoS Hold & Sump Flooding Gate:** Contiguous bench/ramp access gating (no jumping ahead of unexcavated corridors), geotechnical wall-stability hold (`FoS < 1.10`), and flooded-bench pause (`pit_water_depth_m > 1.0 m`) until dewatering pumps recover the sump.
- **10.3 TSF Freeboard & Water Supply → Plant Throttle / Shutdown:** TSF freeboard `< 2.0 m` throttles mill throughput 50%, `< 0.5 m` halts slurry discharge to prevent overtopping; arid water scarcity scales plant rate proportionally.
- **10.4 Gold / Copper / Iron Metallurgy & Mill Starvation Feedback:** Weathering-domain mismatch penalties & alerts (e.g., refractory sulfide ore on Gold Heap Leach, oxide ore in Copper Flotation, Iron dilution), plus `< 4 h` ROM stockpile starvation turndown.
- **10.5 Haulage & Dump-Crest Congestion + Live Feedback Monitor:** Tipping-bay congestion limits, fleet-sizing bottleneck advisor, and a live **System Feedback Strip** showing *Source → Target → Impact → Engineering Fix* with 3D visual alerts.

## ⬜ Phase 11 – Interactive Component Editing, Dynamic Model Changes & Engineering UX
Real mining engineering is iterative: learners need to inspect, reconfigure, expand, and adapt an existing mine over time — and watch **equipment, pumps, and earthworks actually execute those changes in simulated time** (never instant teleporting edits).

### Dynamic In-Simulation Component Modification (Simulated Work)
- **Select-to-Edit Engineering Drawer:** Upgrade the read-only map inspector so clicking any built component opens a docked contextual **Configure / Modify** panel with live parameters, validation, and previewed impacts.
- **Pit Pushbacks & Lateral Expansion (Simulated Excavation):** Draw an expansion zone adjacent to an existing pit (or deepen target depth / change batter & berm angles). PitCraft stages a **Phase 2 Pushback** joined to the active pit: the existing void stays intact while topsoil stripping, blasting, wall-ramp re-anchoring, excavators, and haul trucks progressively mine out the pushback bench-by-bench over simulated time with exact mass/volume conservation.
- **Active Pond & TSF Water-Level Setpoints (Simulated Pumping):** Click any Contact Water Pond, Sediment Pond, Evaporation Pond, or TSF to set a **target water level or freeboard setpoint** (e.g., *"Lower pond by 1.5 m ahead of storm"*). Connected Pump Stations ramp up/down at real rated flow (`m³/day`) to move water to downstream ponds, TSF, or permitted discharge — visibly lowering the 3D water plane over hours/days and alerting if no downstream pipe/pump or receiving storage exists.
- **Pad Footprint Expansions & TSF Embankment Raises:** Draw a lateral extension onto a Waste Dump, Ore Stockpile, or PAF Dump, or schedule a staged **TSF Dam Raise** (`+3 m` crest lift) with CAPEX + construction duration, dynamically expanding design capacity to relieve Phase 10 backpressure alarms.
- **Haul Road & Conveyance Re-Routing:** Edit road/pipe/channel waypoints, widen bottleneck corridors, or relocate pump stations while preserving fleet continuity and exact material/water ledgers.

### Educational UX & Viewport Ergonomics
- **Live Delta Preview Before Confirming Changes:** Dragging a pit pushback, dam raise, or pad expansion previews real-time engineering deltas (`+42,000 t ore`, `+$1.4M CAPEX`, `New FoS 1.58 SAFE`, `+11 days mining`) before committing.
- **Spatial Process-Flow Highlighting:** Selecting any facility softly highlights its connected upstream & downstream network (e.g., selecting Plant 1 illuminates Ore Stockpile → Conveyor → Plant → Slurry Pipe → TSF → Reclaim Pipe) so learners visually grasp the complete flowsheet.
- **Workspace Layout Presets & Keyboard Shortcuts:** One-click presets in `View` (`Build Mode`, `Watch Operations`, `Water Balance`, `Geology X-Ray`), drag-resizable Console height, and shortcuts (`Space` Play/Pause, `1–4` Camera views, `Esc` Orbit).
- **Guided Educational Mode & "What-If" Checkpoints:** Toggleable step-by-step engineering hints for first-time learners plus one-click **Branch / Compare Snapshot** before risky changes (e.g., steepening pit walls or simulating a 45 mm/day storm) so students can experiment safely and compare KPIs.
- Realistic earthworks, safe startup & CAD-style UI (`mine/terrain.py`, `mine/haulage.py`, `web/`): 37° angle-of-repose sloped dump lifts, smooth dump access ramps, multi-bay side-by-side tipping, tracked dozers & ROM reclaim loader, 12 m wide 10%-grade wall-hugging pit spiral haul ramps, East haul-road dig alignment, above-grade equipment clamping, safe **Strip Topsoil → Free-Dig OB → Start** gating, vendored local Three.js `0.170.0`, embedded AI agent prototype (local Antigravity CLI + Gemini/Anthropic adapters), and CAD-style standard top Menu Bar (`File`, `View`, `Explore`, `Operations`, `Simulation`) with separate Quick-Action Bar and physical-only Drawing Toolbar.

## 🔜 Phase 10 – Inter-Component Operational Feedback & Living Mine Lifecycle
Detailed component plan: [`docs/phase10-feedback-plan.md`](docs/phase10-feedback-plan.md).
**Current focus (local-first agile development):** Couple mine components into true closed-loop operational feedback so students experience real upstream/downstream bottlenecks across **Gold, Copper, and Iron** mines—and can iteratively modify, expand, and rebalance a running mine in response.

Planned increments (one feedback loop at a time):
- **10.1 Stockpile & Dump Capacity Backpressure → Pit Dispatch:** Finite 37° geometric capacities on Ore Stockpiles, Waste Dumps, PAF Dumps, and Topsoil Piles; `≥ 80%` full throttles pit excavators, `100%` halts dumping until milled or expanded.
- **10.2 Pit Excavation Progression, Wall FoS & Sump Flooding Gating:** Contiguous ramp-fed bench access rules, `wall_fos < 1.10` geotechnical stability hold, and `pit_water_depth > 1.0 m` flooded-bench pause until dewatering pumps clear the sump.
- **10.3 TSF Freeboard & Process Water Feedback → Plant Throttle/Shutdown:** Freeboard `< 2.0 m` throttles mill throughput, `< 0.5 m` halts slurry discharge; water scarcity in arid climates scales throughput to available reclaim/pond water.
- **10.4 Gold / Copper / Iron Ore-Domain Metallurgy & Mill Starvation:** Weathering-domain mismatch penalties (e.g. refractory sulfide ore on Heap Leach, oxide Cu in Flotation, low-grade Fe dilution) and `< 4 h` ROM buffer plant turndown.
- **10.5 Iterative Mine Modifications, Expansions & Live Feedback UI:** Mid-simulation modifications (pit deepening/pushbacks, adding/reassigning stockpiles, dumps, roads, and water conveyance, dump crest bay limits, fleet bottleneck advisor) plus a live **Cause → Effect → Engineering Fix** System Feedback banner.

## 🔜 Phase 11 – Flagship Local Embedded AI Engineering Agent (Voice & Chat)
Elevate chatting and speaking with the local embedded AI mining-engineer agent (powered by local Antigravity CLI) into PitCraft's **core educational co-pilot** for building, inspecting, and iteratively modifying the mine.

Planned scope:
- **Dedicated Live Copilot Chat & Voice UX:** Responsive replies, clear tool-call transparency (with Confirm/Cancel guardrails), continuous pause-tolerant voice dictation, optional speaker TTS playback, and clickable engineering prompts (*"Walk me through building a gold mine"*, *"Why is my pit throttled?"*).
- **Context-Aware Engineering Tutor:** Agent reads live mine telemetry, geology/core logs, geotechnical FoS, water balance, cashflow, and Phase 10 operational bottlenecks to explain *why* events happen across Gold, Copper, and Iron flows—and drives the 3D camera + component inspector to highlight what it is explaining.
- **Iterative Co-Builder:** Proposes targeted mid-run expansions (new stockpile, road re-route, evaporation pond, pump station, fleet/plant upgrade) directly in response to live system feedback.

## ⬜ Phase 12 – Cloud / Heroku Hosting & Multi-User Web Deployment *(Deferred — Later Milestone)*
Explicitly deferred until local gameplay, educational process depth, and iterative living-mine workflows are dialed in.

Planned future scope:
- **Per-Session Isolated Worlds:** Replace the module-level `mine.world` singleton with session-scoped `World` instances (signed cookie / session ID registry with idle TTL eviction, memory caps, and thread safety).
- **Cloud Hosting Packaging (Heroku):** `Procfile` (`gunicorn`), `WhiteNoise` static serving (with vendored Three.js), environment-driven `DEBUG=0`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, HTTPS redirect, `/healthz` readiness probe, persistent DB/object saves, and bundled starter scenarios.
- **Cloud LLM Provider Parity & Safety:** Hosted Gemini/Anthropic API support via Config Vars, per-session rate limits, token/turn budgets, and optional Bring-Your-Own-Key (BYOK).
