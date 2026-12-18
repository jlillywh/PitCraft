# Phase 6 plan: water and tailings

Goal: model mine-wide water and tailings solids balances — slurry from the processing plant
settling into a tailings beach inside a Tailings Storage Facility (TSF), supernatant pond level
and freeboard, reclaim water pumped back to the plant, direct rainfall/evaporation/seepage,
pit groundwater inflow and dewatering, and controlled discharge to the river — with exact
closed water and solids balance checks.

Read `AGENTS.md` first. Do the tasks **in order**; each ends with all tests passing and one
commit `Phase 6 task N: <title>`.

## Ground rules
- Phase 1–5 behaviour and all existing tests (including `tests/test_my_checks.py`) must remain
  unchanged when no TSF is built (or water balance runs passively without breaking haulage/plant tests).
- Conservation laws must close to `< 1e-6` at every instant:
  - **Water balance (m³):**
    `external_inflows (makeup + rainfall + groundwater) - external_outflows (evaporation + seepage + entrained_pore_water + river_discharge) == storage (tsf_pond + pit_water)`.
    Internal transfers (TSF reclaim to plant, pit dewatering to TSF) cancel across the site boundary.
  - **Tailings solids balance (t):**
    `plant_tailings_solids_t == tsf_solids_t + uncontained_tailings_t`, and
    `tsf_beach_volume_m3 == tsf_solids_t / dry_density_t_m3 == terrain.volume_change(tsf.cells)`.
- Every tunable value lives in `pitcraft.toml` (`[tailings]` and `[water]`) and `ASSUMPTIONS.md`.
- No new dependencies.

## Task 1: Tailings facility & water balance engine (`mine/water.py`, `mine/layout.py`, `mine/haulage.py`, `mine/tools.py`, `mine/commands.py`)
Config `[tailings]`:
- `default_width_m = 120.0`
- `default_length_m = 100.0`
- `dam_height_m = 15.0`
- `min_freeboard_m = 2.0`
- `slurry_solids_pct = 45.0` (45% solids by mass -> 1.222 m³ water / t solids)
- `dry_density_t_m3 = 1.40` (settled tailings beach dry density; entrained pore water = `1/1.40 - 1/2.70 = 0.344 m³/t`)
- `reclaim_pump_m3_day = 6000.0` (max reclaim pump rate back to plant)

Config `[water]`:
- `rainfall_mm_day = 2.5` (average daily precipitation, ~912 mm/yr)
- `evaporation_mm_day = 4.5` (average daily pan/pond evaporation, ~1,642 mm/yr)
- `tsf_seepage_m3_day = 30.0` (liner/basal seepage loss when pond is wet)
- `pit_inflow_m3_day_per_m = 25.0` (groundwater inflow per metre of excavated pit depth)
- `dewatering_capacity_m3_day = 2000.0` (pit sump dewatering pump capacity)
- `dewatering_on = true` (default pit dewatering state)
- `step_s = 300.0` (continuous water balance integration step, flushed on `run_for`)

Core classes (`mine/water.py`):
- `TailingsFacility`: rectangular basin on `Terrain` (`cells`), embankment `dam_height_m`,
  `min_freeboard_m`, settled `solids_t`, `beach_volume_m3`, `beach_elevation_m`,
  `pond_volume_m3`, `pond_elevation_m`, `freeboard_m`. `deposit_solids(solids_t, dry_density)`
  raises TSF basin terrain cells uniformly so terrain volume equals `beach_volume_m3`.
- `WaterBalance`: tracks cumulative external inflows (`makeup_m3`, `rainfall_m3`, `groundwater_m3`),
  external outflows (`evaporation_m3`, `seepage_m3`, `entrained_m3`, `river_discharge_m3`),
  internal transfers (`reclaim_m3`, `dewater_to_tsf_m3`), and storage (`tsf_pond_m3`, `pit_water_m3`),
  providing `check()` with `water_balance_error_m3` and `solids_balance_error_t`.
- Tools (with `TOOL_SPECS`): `propose_tsf`, `set_dewatering(on)`, `water_balance_summary()`.
- Typed commands: `tsf here [W L [H]]`, `dewater on|off`, `water`.
- Integrate into `MineSim` (`ensure_water_process`, exact flush in `run_for`, stats, snapshot, `describe_mine`).

Tests (`tests/test_water_tailings.py`):
- Hand-calculated 24 h slurry discharge (4,000 t solids at 45% solids, 1.40 t/m³ dry density,
  G_s 2.70): verify exact slurry water, entrained pore water, supernatant release, beach rise,
  reclaim water reducing fresh make-up, and zero water/solids balance error.
- Pit groundwater inflow + dewatering on vs. off (standing water accumulates when off;
  pumps to TSF or river when on).
- Pond freeboard cap triggers controlled river discharge while keeping water balance error `< 1e-6`.
- Full integrated mine (pit + dump + stockpile + plant + TSF) over 7 days closes mass, pit
  volume, gold, tailings solids, and water balances all to `< 1e-6`.

## Task 2: Browser 3D TSF, pond/pit water visuals, toolbar button & Water HUD (`web/`)
- Render `layout.tsfs` in 3D: perimeter embankment walls around the basin, pale grey-tan
  settled tailings beach cells on the terrain, and a translucent blue supernatant pond surface
  mesh at `pond_elevation_m` with a label (`TSF 1 · pond RL 102.4 m · freeboard 12.6 m`).
- Render standing pit water mesh inside a pit when `pit_water_m3 > 0`.
- Pending TSF proposal draws dashed blue rectangle.
- Add **TSF** draw tool to `#toolbar` (with embankment height input).
- Add **Water & Tailings** section in `#stats`: tailings solids (t), TSF pond (m³ & freeboard m),
  reclaim vs. make-up water (m³), pit dewatering / sump water (m³), river discharge (m³), and
  water balance error (m³).
- `node --input-type=module --check < web/static/web/js/app.js` must pass.

## Task 3: Docs
- Update `ROADMAP.md` (Phase 6 done, Phase 7 next), `ASSUMPTIONS.md` (every `[tailings]` and
  `[water]` key with one-line reason + sanity check), `README.md` (TSF/water commands +
  verified walkthrough), and `DECISIONS.md`.
