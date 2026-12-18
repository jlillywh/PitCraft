# Phase 8 plan: mineral presets, ore domains, processing routes, and PAF/ARD waste rock

Goal: extend PitCraft from a single-domain gold simulator to a multi-commodity, geometallurgical
mine simulator supporting Gold, Gold-Copper, Copper, and Iron presets; rock weathering domains
(Overburden, Oxide, Transition, Sulfide); multiple processing routes (CIL Mill, Oxide Heap Leach,
Sulfide Flotation Concentrator, Iron Beneficiation); and PAF (Potentially Acid Forming) vs. NAF
waste rock segregation with Acid Rock Drainage (ARD) generation and lime neutralization.

Read `AGENTS.md` first. Do the tasks **in order**; each ends with all tests passing and one
commit `Phase 8 task N: <title>`.

## Ground rules
- Default config keeps `geology.deposit = "gold"` and preserves exact Phase 1–7 behaviour so
  all 166 existing tests (including `tests/test_my_checks.py`, never edit it) pass unchanged.
- All conservation laws close to `< 1e-6` at every instant:
  - Total mass: `dug_t == on_trucks_t + waste_dumped_t + ore_stockpiled_t + ore_processed_t`.
  - Waste rock split: `waste_dumped_t == naf_waste_t + paf_waste_segregated_t + paf_waste_unsegregated_t`.
  - Per-element metal balances (`Au` g, `Cu` t, `Fe` t):
    `dug == on_trucks + waste + stockpiled + recovered + tailings`.
  - Acidity balance: `ard_acidity_kg == ard_neutralized_kg + ard_untreated_kg`.
  - Water & tailings solids balances continue to close to `< 1e-6`.
- No new dependencies (pure Python + NumPy + SimPy).

## Task 1: Mineral presets and ore domains (`mine/geology.py`, `pitcraft.toml`, `mine/tools.py`, `mine/commands.py`)
- Config `[geology]`: add `deposit = "gold"` (`"gold"`, `"gold_copper"`, `"copper"`, `"iron"`),
  `overburden_depth_m = 4.0`, `oxide_depth_m = 18.0`, `transition_depth_m = 26.0`.
- Config `[economics]`: add `copper_price_usd_t = 9000.0`, `iron_price_usd_t = 110.0`,
  `lime_cost_usd_kg = 0.25`.
- `BlockModel`:
  - Preserves exact Phase 4 `grades_gt` (Au) for `deposit = "gold"` so existing tests match.
  - Adds `grades: dict[str, np.ndarray]` (`"Au"` g/t, `"Cu"` %, `"Fe"` %) populated per preset:
    - `"gold"`: two Au zones (3.5–4.5 g/t & 2.0–3.0 g/t), primary element `"Au"`.
    - `"gold_copper"`: Au zones + deeper/offset Cu porphyry zones (0.8–1.6% Cu), primary `"Au"`, co-product `"Cu"`.
    - `"copper"`: two Cu porphyry zones (1.4–2.2% Cu & 0.9–1.5% Cu), primary `"Cu"`.
    - `"iron"`: broad shallow hematitic iron ore zones (58–66% Fe), primary `"Fe"`.
  - Adds `domains: np.ndarray` (`uint8`: `0=overburden`, `1=oxide`, `2=transition`, `3=sulfide`)
    with gentle undulating weathering horizons; `is_paf_at(x, y, z)` is True for sulfide rock
    in gold / gold-copper / copper deposits (False for ironstone and oxidized/overburden rock).
  - Drillhole intervals include `domain`, `paf`, and active element grades (`grade_gt`, `cu_pct`, `fe_pct`).
- Tool `set_deposit(preset)` (with `TOOL_SPECS`) and command `deposit gold|gold_copper|copper|iron`
  (resets scenario onto the chosen deposit preset with appropriate default cutoff).

Tests (`tests/test_minerals_domains.py`):
- All four presets generate reproducible, localized deposits with expected primary element grades.
- Domain transitions progress overburden -> oxide -> transition -> sulfide with depth; PAF flag
  is True on sulfide in Au/Cu deposits and False on oxide/overburden and iron deposits.
- `set_deposit` tool and `deposit` command switch presets cleanly; `"gold"` keeps Phase 4 `seed=42` identical.

## Task 2: Processing routes & multi-metal ledger (`mine/plant.py`, `mine/terrain.py`, `mine/haulage.py`, `mine/tools.py`, `mine/commands.py`)
- Four processing routes in `mine/plant.py` (`PROCESSING_ROUTES`):
  - `"cil"` (Gold CIL/CIP Mill): 4,000 t/d, $18/t, slurry to TSF; Au recovery 92% (base/oxide), 85% transition, 72% sulfide.
  - `"heap_leach"` (Oxide Heap Leach Pad): 8,000 t/d, $7/t, no slurry tailings; Au 82% oxide / 45% transition / 20% sulfide; Cu SX-EW 72% oxide / 35% transition / 15% sulfide.
  - `"flotation"` (Sulfide Flotation Concentrator): 6,000 t/d, $14/t, slurry to TSF; Cu 88% sulfide / 72% transition / 35% oxide; Au 85% sulfide / 70% transition / 40% oxide.
  - `"beneficiation"` (Iron Crush-Screen & Beneficiation): 15,000 t/d, $6/t, 25% mass tailings reject to TSF; Fe 90% recovery across ore domains.
- `Dump` tracks `waste_class` (`"naf"` | `"paf"` | `"ore"`), `placed_metals: dict[str, float]`
  (`Au_g`, `Cu_t`, `Fe_t`), and `placed_domains: dict[str, float]`.
- `Pit.dig_with_geology(...)` returns `(bank_m3, metals_dict, domains_dict, paf_t)` with exact
  cell-by-cell integration (keeping `Pit.dig` and `Pit.dig_with_gold` backward-compatible).
- `MineSim` tracks multi-metal ledgers (`Cu` tonnes, `Fe` tonnes alongside `Au` grams), routes
  ore by primary grade cutoff (Au g/t, Cu %, Fe %, or NSR for gold_copper), computes multi-metal
  revenue and route-specific processing cost, and closes every element's metal balance to `< 1e-6`.
- Update `propose_plant(..., route=None)` and `plant here [W L] [ROUTE]`.

Tests (`tests/test_processing_routes.py`):
- CIL vs. Heap Leach on oxide vs. sulfide ore shows expected recovery and opex differences,
  with Heap Leach producing zero slurry tailings.
- Copper + Flotation and Iron + Beneficiation mines route ore, recover Cu tonnes / Fe tonnes,
  generate revenue, and close all mass, metal, tailings, and water balances to `< 1e-6`.
- Gold-Copper polymetallic mine recovers both Au oz and Cu tonnes with closed dual-metal balances.

## Task 3: PAF/ARD waste rock segregation & lime neutralization (`mine/water.py`, `mine/haulage.py`, `mine/tools.py`, `mine/commands.py`)
- Config `[water]`: add `ard_rate_kg_t_day = 0.004` (kg CaCO3 eq acidity per tonne exposed unsegregated
  PAF waste per day at baseline rainfall), `paf_cover_efficiency = 0.90` (90% ARD reduction on
  engineered PAF dump), `lime_stoich_ratio = 0.74` (kg hydrated lime per kg CaCO3 eq),
  `ard_treatment_on = true`.
- `propose_paf_dump` tool (with `TOOL_SPECS`, `type="paf_dump"`, `kind="waste"`, `waste_class="paf"`)
  and typed command `paf dump here W L [LIFT]`.
- `assign_excavator(pit_id, dump_id, stockpile_id=None, paf_dump_id=None)` and typed command
  `assign PIT DUMP [STOCKPILE] [PAF_DUMP]`: dispatches PAF waste (`sulfide` rock below cutoff)
  to `paf_dump_id` along `route_paf` when connected, and NAF waste to `dump_id`.
- `WaterBalance` tracks `naf_waste_t`, `paf_waste_segregated_t`, `paf_waste_unsegregated_t`,
  `ard_acidity_kg`, `ard_neutralized_kg`, `ard_untreated_kg`, `lime_consumed_kg`.
- Tool `set_ard_treatment(on)` + command `ard treat on|off`; lime cost enters `economics()`.

Tests (`tests/test_paf_ard.py`):
- Deep pit mining into sulfide rock segregates PAF waste to the PAF dump when assigned and
  reduces ARD acidity by ~90% compared to co-disposing in an unlined waste dump.
- Disabling ARD treatment leaves acidity untreated with zero lime cost; enabling it neutralizes
  acidity using `0.74 kg/kg` lime and records lime cost in `economics()`.
- Waste rock split, acidity balance, water balance, and all metal balances close to `< 1e-6`.

## Task 4: Save/load compatibility (`mine/save.py`)
- Persist and restore Phase 8 state (`deposit`, `Dump.waste_class`, `placed_metals`,
  `placed_domains`, `ProcessingPlant.route`, `active_paf_dump_id`, truck metals/domains/PAF,
  and ARD/lime water ledgers).
- Extend `tests/test_save_and_blast_vfx.py` with a Phase 8 polymetallic + PAF dump save/load round-trip.

## Task 5: Browser UI (`web/`)
- Top bar: **Deposit** preset dropdown (`Gold`, `Gold-Copper`, `Copper`, `Iron`).
- Toolbar:
  - **Plant** tool route selector (`CIL Mill`, `Heap Leach`, `Flotation`, `Iron Beneficiation`).
  - **PAF Dump** draw tool (`data-tool="paf_dump"`).
  - **Assign & Cutoff** panel adds optional **PAF Dump** selector.
- 3D rendering: distinct meshes per plant route (`cil`, `heap_leach`, `flotation`, `beneficiation`),
  purple-outlined PAF dump with liner berm & dark slate-purple fill tint, multi-element/domain
  drillhole labels.
- HUD: multi-commodity production (`Cu t`, `Fe t`, `Au oz`), **PAF / ARD** stats (NAF, PAF
  segregated/unsegregated, ARD acidity, lime used, untreated ARD warning, ARD treatment checkbox).
- `node --input-type=module --check < web/static/web/js/app.js` must pass.

## Task 6: Docs & verification
- Update `ROADMAP.md`, `ASSUMPTIONS.md` (every new config key verified), `README.md`, `DECISIONS.md`,
  and `QUESTIONS.md`. Run full pytest suite and JS syntax check.
