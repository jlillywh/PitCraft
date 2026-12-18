# PitCraft roadmap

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

## 🔜 Phase 4 – Geology and exploration
Hidden synthetic ore body (seeded block model, one or two zones, grade decreasing from centre).
Drilling reveals grades at drill holes. Ore vs waste routing by cutoff grade. Ore stockpile.

## ⬜ Phase 5 – Processing and economics
Plant throughput and recovery, gold produced, costs and revenue dashboard.

## ⬜ Phase 6 – Water and tailings
Slurry to the tailings facility, solids settling into a beach, pond level, reclaim to the plant,
pit dewatering, discharge to the river. Full water and solids balance checks.

## ⬜ Phase 7 – Real terrain and voice
Load a real DEM (rasterio). Voice input with browser speech recognition.
