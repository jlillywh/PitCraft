# Phase 3 plan: blasting, bench design and ramps

Goal: rock must be blasted before it can be dug. Pits get stepped walls (batter faces and
berms). Trucks drive down a ramp to the excavator, so deeper benches mean longer cycles.

Read `AGENTS.md` first. Do the tasks **in order**; each ends with all tests passing and one
commit `Phase 3 task N: <title>`. Never call any real AI API (Gemini or Anthropic) or need a key.

## Ground rules
- The Phase 1 demo (`[pit]` section, `scenario.start = "demo"`) must behave **exactly** as now:
  vertical walls, no ramp, and auto-blasting with no delay. Then every existing test,
  including `tests/test_my_checks.py` (never edit it), passes unchanged.
  New behaviour applies to pits built with `propose_pit`, using defaults from a new `[pit_design]` section.
- Mass balance is extended, never loosened: for every pit,
  `design bank m3 = in-situ remaining + blasted-not-dug + dug`, and tonnes dug = on trucks + dumped.

## Task 1: Bench design (stepped walls)
Config `[pit_design]`: `bench_height_m = 5`, `batter_angle_deg = 70`, `berm_width_m = 4`,
`ramp = true` (used in task 3). The demo `[pit]` gets `batter_angle_deg = 90`,
`berm_width_m = 0`, `ramp = false`.
- Setback per bench `s = bench_height / tan(batter) + berm` (0 for 90° and berm 0).
- In `Pit`, cell's final depth: bench k (0-based) includes only cells at least `k * s`
  from the pit's outer edge (distance from the cell centre to the nearest rectangle side). So each bench
  footprint is the top rectangle inset by `k * s`. A bench with no cells left ends the pit early.
- `design_volume_m3` becomes the sum of the actual bench cells × cell area × bench thickness.
- `propose_pit` accepts optional `batter_angle_deg`, `berm_width_m` (defaults from config) and
  reports the design tonnes using the stepped volume.
Tests: a 100 × 80 × 15 m pit with s = 6 m has design volume
`(100·80 + 88·68 + 76·56) · 5` m³ to within one ring of cells (state the tolerance and why);
mining it out leaves a stepped profile (check heights along a cross-section); the demo pit
volume is unchanged (72,000 m³).

## Task 2: Blasting
Config `[blasting]`: `powder_factor_kg_t = 0.25`, `default_blast_bank_m3 = 20000`,
`auto_blast = true`. The demo always auto-blasts.
- `Pit` tracks, per cell in dig order, how much bank volume has been blasted but not dug.
  `Pit.blast(volume_m3)` blasts the next in-situ volume **in dig order** (whole cells, current
  bench first) and returns the bank m³ blasted. `Pit.blast_rect(x, y, w, l)` blasts the
  current-bench cells inside a rectangle. The excavator may only dig blasted volume.
- When the excavator has no blasted material: if `auto_blast`, blast
  `default_blast_bank_m3` immediately and carry on (keeps Phase 1 numbers identical);
  otherwise the excavator state is `"waiting_for_blast"` and trucks queue.
- Ledger: `blasted_bank_m3`, `explosives_kg` (= blasted tonnes × powder factor), and per-pit
  `in_situ_m3`, `blasted_in_place_m3`. Stats show blasted-in-place bank m³ and its loose
  volume (× swell), and explosives used.
- Tools (with `TOOL_SPECS`): `blast(pit_id, volume_m3=None)`, `blast_strip(pit_id, x, y, width, length)`,
  `set_auto_blast(on)`. Typed commands: `blast [VOLUME]`, `blast strip` (the last two
  clicked points are opposite corners), `autoblast on|off`. Blasting is immediate (no proposal step).
- Terrain diffs also report blasted cells so the browser can colour them (task 4).
Tests: the pit ledger closes at many random times; with `auto_blast = false` and no blast,
the excavator waits and nothing is dug; after `blast 5000`, digging stops at
5000 m³ (± one bucket); a strip blast only touches cells inside the strip on the current bench;
explosives = tonnes blasted × 0.25.

## Task 3: Ramps (in-pit haul)
For pits with `ramp = true`: each truck trip adds an in-pit leg between the pit's loading point
on the rim and the excavator's current position. Leg length = `max(horizontal distance,
depth below rim / ramp_grade)`. Config `[ramp]`: `grade = 0.10`,
`speed_loaded_kmh = 10`, `speed_empty_kmh = 20` (uphill loaded, downhill empty).
- New truck states `"ramp_down"` (empty, rim → excavator) and `"ramp_up"` (loaded, excavator → rim).
  `truck_pose` places trucks on the straight line between rim and excavator, with z
  interpolated from rim elevation to the bench floor. Loading happens at the excavator.
- Pits with `ramp = false` (the demo) behave exactly as now.
Tests: a hand-calculated single-truck cycle at a known bench depth (e.g. 10 m deep: leg ≥ 100 m)
matches the sim to within 1 s; cycle time increases as the pit deepens; the mass balance still closes.

## Task 4: Browser
- Colour blasted-not-dug cells as rubble (lighter, more orange-brown than in-situ pit rock).
- Show the new truck states in the fleet list. Show blasted inventory and explosives in the stats panel.
- A **Blast** button in the top bar (runs `blast`). An "Auto-blast" checkbox (runs `autoblast on|off`).
- Pit labels show batter and berm; stepped walls must be visible after mining a couple of benches.
- `node --input-type=module --check < web/static/web/js/app.js` must pass.

## Task 5: Docs
Update `ROADMAP.md` (Phase 3 done, list what was built; Phase 4 next), `ASSUMPTIONS.md`
(every new config value with a one-line reason), `README.md` (blast commands, a short
"blast and dig" walkthrough verified by a Python script using `mine.world` and `mine.commands`).
