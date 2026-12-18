# Phase 4 plan: geology and exploration

Goal: add a hidden synthetic gold deposit (seeded 3D block model with grade decreasing from
zone centres). The player explores by drilling holes to reveal gold grades, builds an ore
stockpile alongside the waste dump, and routes excavated rock as ore or waste by cutoff grade
while maintaining both mass and gold (metal) balance.

Read `AGENTS.md` first. Do the tasks **in order**; each ends with all tests passing and one
commit `Phase 4 task N: <title>`. Never call any real AI API (Gemini or Anthropic) or need a key.

## Ground rules
- The Phase 1 demo (`MineSim(cfg)`, `scenario.start = "demo"`) and all existing Phase 1–3 tests,
  including `tests/test_my_checks.py` (never edit it), must continue to pass unchanged.
- `assign_excavator(pit_id, dump_id, stockpile_id=None)` keeps its 2-argument behaviour:
  without an ore stockpile assigned, all excavated material hauls to `dump_id` as before.
- Mass and metal balances both close:
  - Mass: `dug_t = on_trucks_t + waste_dumped_t + ore_dumped_t` (with `dug_t = ore_dug_t + waste_dug_t`).
  - Gold: `gold_dug_g = gold_on_trucks_g + gold_ore_g + gold_waste_g`.
  - Pit volume: `design_bank_m3 = in_situ_m3 + blasted_in_place_m3 + dug_bank_m3`.
- The un-drilled block model is hidden: never expose un-drilled block grades in `/api/state`,
  `/api/tick`, or `describe_mine()`. Only drillhole assays and mined/stockpiled grades are visible.
- No new dependencies (pure Python + NumPy).

## Task 1: Synthetic ore body (`mine/geology.py`)
Config `[geology]`:
- `seed = 42`
- `block_size_xy_m = 5.0`
- `block_size_z_m = 5.0`
- `max_depth_m = 100.0`
- `cutoff_grade_gt = 0.8`
- `background_grade_gt = 0.05`

`BlockModel`:
- 3D NumPy array `grades_gt[kz, jy, ix]` over the map footprint and depth `0..max_depth_m`
  below `ground_elevation_m`.
- Seeded deterministic generator placing two ellipsoidal gold zones (a primary higher-grade
  zone peaking ~3.5–4.5 g/t and a secondary offset/deeper zone peaking ~2.0–3.0 g/t) with
  smooth Gaussian grade falloff from each zone centre plus subtle seeded spatial noise,
  floored at `background_grade_gt`.
- `grade_at(x, y, z) -> float`: grade (g/t Au) at world coordinates `(x, y, z)`; 0.0 outside
  map/depth bounds.
- `sample_drillhole(x, y, depth_m, interval_m=None) -> list[dict]`: vertical downhole assays
  from surface (`0 m`) to `depth_m` in `interval_m` steps (`from_m`, `to_m`, `z_mid`, `grade_gt`).
- `TROY_OZ_G = 31.1034768` constant and helper `grams_to_oz(g)`.

Tests (`tests/test_geology.py`):
- Reproducibility: same seed yields identical grid; different seeds yield different zone centres.
- Grade decreases radially from each zone centre; peak grade exceeds cutoff (`>= 2.0 g/t`);
  most blocks are below cutoff (`< 30%` ore) so exploration is meaningful.
- `sample_drillhole` intervals are contiguous, cover `[0, depth_m]`, and match `grade_at`.

## Task 2: Exploration drilling (`mine/geology.py`, `mine/layout.py`, `mine/tools.py`, `mine/commands.py`)
Config `[drilling]`:
- `default_depth_m = 50.0`
- `interval_m = 5.0`
- `max_depth_m = 100.0`
- `default_grid_spacing_m = 40.0`
- `max_grid_holes = 25`

- `Drillhole` dataclass (`id`, `x`, `y`, `collar_z`, `depth_m`, `intervals`, `max_grade_gt`,
  `avg_grade_gt`, `ore_metres(cutoff_gt)`). Stored in `MineLayout.drillholes` and serialized in
  `MineLayout.to_dict()["drillholes"]` (annotated with `ore_metres` at current cutoff).
- `MineSim` owns a `BlockModel` created from `cfg` and exposes `drill_hole(x, y, depth_m=None)`.
- Immediate tools (no proposal step) with `TOOL_SPECS`:
  - `drill(x, y, depth_m=None)`
  - `drill_grid(x, y, width, length, spacing_m=None, depth_m=None)`
  - `exploration_summary()` (drilled holes only; never peeks at un-drilled blocks)
- Typed commands: `drill [DEPTH]` (last clicked point), `drill all [DEPTH]` (every clicked
  point), `drill grid [SPACING] [DEPTH]` (rectangle from last two clicked points).
- Update `describe_mine()` and `mine/agent_prompt.md` with drilling and ore-body guidance.

Tests (`tests/test_drilling.py`):
- Drilling records collars and assays matching `BlockModel`; out-of-bounds/bad depths rejected.
- `drill_grid` creates the expected number of holes and enforces `max_grid_holes`.
- `/api/state` and `describe_mine()` expose drilled assays only (no un-drilled block grades).
- Typed commands (`drill`, `drill all`, `drill grid`) and agent tool specs work.

## Task 3: Ore stockpiles and cutoff routing (`mine/terrain.py`, `mine/layout.py`, `mine/haulage.py`, `mine/tools.py`, `mine/commands.py`)
- `Dump` gains `kind: str = "waste"` (`"waste"` or `"ore"`), `placed_tonnes`, `placed_gold_g`,
  and `avg_grade_gt`. `Dump.place(volume_m3, tonnes=0.0, gold_g=0.0)` updates volume, tonnes,
  and contained gold. `MineLayout.to_dict()["dumps"]` includes `kind`, `tonnes`, `gold_g`, `grade_gt`.
- `Pit.dig_with_gold(volume_m3, block_model, density, blasted_only=False) -> (bank_m3, gold_g)`:
  removes bank volume identically to `Pit.dig` while integrating exact grams of Au from the
  block model at each dug cell's `(cx, cy, z_mid)`.
- Build tool `propose_stockpile` (with `TOOL_SPECS`, `type = "stockpile"`, builds a
  `Dump(..., kind="ore")` on `confirm_build`) and typed command `stockpile here W L [LIFT]`.
- `MineSim.assign_excavator(pit_id, dump_id, stockpile_id=None, spawn_trucks=True)`:
  - Validates `stockpile_id` (if given) exists, has `kind == "ore"`, and has a road route from `pit_id`.
  - After loading, each truck computes `grade_gt = truck.gold_g / truck.payload_t`.
    If `stockpile` is assigned and `grade_gt >= cutoff_grade_gt`, the truck is tagged `"ore"`
    and hauls to the ore stockpile along `route_ore`; otherwise `"waste"` to `dump` along `route_waste`.
- Tool `set_cutoff(grade_gt)` (with `TOOL_SPECS`) and typed command `cutoff GRADE`.
  Update `assign PIT DUMP [STOCKPILE]` and `assign_excavator` tool spec.
- Extend `mass_balance()`, `stats()`, `truck_pose()` (`material`, `grade_gt`), and `status`:
  report `ore_dug_t`, `waste_dug_t`, `ore_dumped_t`, `waste_dumped_t`, `strip_ratio`,
  `gold_dug_g`, `gold_on_trucks_g`, `gold_ore_g`, `gold_waste_g`, `gold_balance_error_g`,
  `ore_grade_gt`, `ore_gold_oz`, `cutoff_grade_gt`.

Tests (`tests/test_ore_routing.py`):
- Pit placed over a known ore zone with both waste dump and ore stockpile routes high-grade
  loads to the stockpile and low-grade loads to the waste dump.
- Changing cutoff shifts loads between ore and waste; very high cutoff routes 100% to waste.
- Mass balance, pit volume balance, and gold balance all close (`< 1e-6`) at multiple times
  and at pit completion.
- Stockpile and waste dump loose volumes match `tonnes / density * swell`.
- Phase 1 demo and 2-argument `assign_excavator` remain unchanged.

## Task 4: Browser (`web/`)
- Render drillholes in 3D: vertical colour-coded assay core stick above each collar (banded
  by interval grade: grey-green barren, amber medium ore, bright gold high-grade) + label
  (`DH1: max 3.4 g/t, 15 m ore` or `DH2: barren`).
- Render ore stockpiles with an amber-gold outline, gold-ochre terrain tint on placed ore
  cells, and tonnage/grade label (`Ore stockpile 1 (1,240 t @ 2.35 g/t)`); pending stockpile
  previews use dashed amber.
- Tint loaded truck beds bright gold when carrying `"ore"` vs. brown for `"waste"`, and show
  an `ore` badge in the fleet list.
- Add a **Drill** button in the top bar (runs `drill`).
- Add a **Geology & Ore** section in the stats panel showing cutoff grade, ore/waste mined,
  strip ratio, stockpile tonnes & grade, contained gold (oz), and gold balance error.
- `node --input-type=module --check < web/static/web/js/app.js` must pass.

## Task 5: Docs
Update `ROADMAP.md` (Phase 4 done, list what was built; Phase 5 next), `ASSUMPTIONS.md`
(every new `[geology]` and `[drilling]` config value with a one-line reason + sanity check),
and `README.md` (drill, stockpile, cutoff commands and a verified "Explore and mine ore"
walkthrough checked by a Python script using `mine.world` and `mine.commands`).
