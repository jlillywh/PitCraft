# Phase 5 plan: processing and economics

Goal: build a gold processing plant that reclaims ore from the ore stockpile(s) at a configured
throughput (t/day), applies metallurgical recovery to produce poured gold (oz), generates
tailings solids (ready for Phase 6), and tracks realistic operating costs, gold revenue, and
net cashflow in USD.

Read `AGENTS.md` first. Do the tasks **in order**; each ends with all tests passing and one
commit `Phase 5 task N: <title>`.

## Ground rules
- Phase 1–4 behaviour and all existing tests (including `tests/test_my_checks.py`) must remain
  unchanged when no processing plant is built.
- Mass and metal balances close at every instant:
  - Ore mass: `ore_dumped_t = ore_stockpiled_t + ore_processed_t` (and `dug_t = on_trucks_t + waste_dumped_t + ore_stockpiled_t + ore_processed_t`).
  - Gold metal: `gold_dug_g = gold_on_trucks_g + gold_waste_g + gold_stockpiled_g + gold_recovered_g + gold_tailings_g`.
  - Processing recovery: `gold_recovered_g = gold_processed_g * recovery`, `gold_tailings_g = gold_processed_g * (1 - recovery)`.
  - Tailings solids: `tailings_solids_t = ore_processed_t` (gold is parts per million).
- Every tunable value lives in `pitcraft.toml` (`[plant]` and `[economics]`) and `ASSUMPTIONS.md`.
- No new dependencies.

## Task 1: Processing plant and economics model (`mine/plant.py`, `mine/terrain.py`, `mine/layout.py`, `mine/haulage.py`, `mine/tools.py`, `mine/commands.py`)
Config `[plant]`:
- `default_width_m = 60.0`
- `default_length_m = 40.0`
- `throughput_tpd = 4000.0` (tonnes ore processed per 24 h day)
- `recovery = 0.92` (92% CIL/CIP metallurgical gold recovery)
- `step_s = 300.0` (SimPy process tick interval for continuous plant feed)

Config `[economics]`:
- `gold_price_usd_oz = 2600.0` (spot gold price, USD / troy oz)
- `mining_cost_usd_t = 3.20` (load + pit ops per total tonne dug)
- `haul_cost_usd_tkm = 0.35` (haulage operating cost per tonne-km)
- `explosives_cost_usd_kg = 1.50` (drilling & blasting consumables per kg explosives)
- `processing_cost_usd_t = 18.00` (crushing, grinding, leaching, reagents per tonne ore milled)
- `ga_cost_usd_day = 15000.0` (site G&A overhead per simulated day once active)
- `drilling_cost_usd_m = 120.0` (exploration RC/diamond drilling cost per metre drilled)

Core logic:
- `Dump.reclaim(tonnes: float, density: float, swell: float) -> tuple[float, float]`:
  reclaims up to `tonnes` from an ore stockpile (`kind == "ore"`), decrementing `placed_tonnes`,
  `placed_gold_g` proportionally (`avg_grade_gt * taken_t`), and lowering stockpile terrain cells
  in reverse placement order so `placed_loose_m3` stays exact (`placed_tonnes / density * swell`)!
- `ProcessingPlant` (`mine/plant.py`): footprint `rect = (x, y, width, length)`, `throughput_tpd`,
  `recovery`, `running`, cumulative `ore_processed_t`, `gold_processed_g`, `gold_recovered_g`,
  `gold_tailings_g`, `tailings_solids_t`, `active_time_s`, `state` (`"idle"`, `"running"`, `"starved"`).
- `MineSim` runs a SimPy plant process (`_plant_loop`) stepping every `plant.step_s` seconds when
  a plant exists: reclaims up to `throughput_tpd / 86400 * dt` tonnes from ore stockpiles,
  recovers gold, records tailings solids, and updates live economics (`revenue_usd`,
  `mining_cost_usd`, `blasting_cost_usd`, `haul_cost_usd`, `processing_cost_usd`,
  `drilling_cost_usd`, `ga_cost_usd`, `total_cost_usd`, `net_cashflow_usd`, `cost_per_oz_usd`).
- Tools (with `TOOL_SPECS`): `propose_plant`, `set_plant_rate(tpd)`, `economics_summary()`.
- Typed commands: `plant here [W L]`, `plant rate TPD`, `economics`.
- Update `MineLayout` (`plants: dict[int, ProcessingPlant]`), `describe_mine()`, `agent_prompt.md`,
  `mass_balance()`, and `stats()`.

Tests (`tests/test_plant_economics.py`):
- Hand-calculated plant feed over 24 h at 4,000 t/day and 92% recovery matches `ore_processed_t`,
  `gold_recovered_oz`, `gold_tailings_g`, and stockpile depletion.
- Mass balance (pit + trucks + waste + stockpile + processed), terrain stockpile volume, and
  gold balance (pit + trucks + waste + stockpile + recovered + tailings) all close to `< 1e-6`.
- Economics hand check: revenue = `gold_recovered_oz * gold_price`, costs sum cleanly,
  `net_cashflow = revenue - total_cost`.
- Phase 1 demo without a plant is unaffected (`ore_processed_t == 0`, all existing tests pass).

## Task 2: Browser 3D plant, Economics HUD, and toolbar button (`web/`)
- Render built `layout.plants` in 3D as an industrial mill complex (crusher/mill hall, CIL leach
  tanks, gold room, label with throughput and status `running`/`starved`).
- Pending plant proposal draws dashed cyan/teal rectangle.
- Add **Plant** draw tool to `#toolbar` (drag rectangle or click to propose a 60 × 40 m plant).
- Add **Plant & Economics** section in `#stats`: plant status & rate, ore milled, gold poured (oz),
  revenue ($), operating cost ($), net cashflow ($), and unit cost ($/oz).
- `node --input-type=module --check < web/static/web/js/app.js` must pass.

## Task 3: Docs
- Update `ROADMAP.md` (Phase 5 done, Phase 6 next), `ASSUMPTIONS.md` (every `[plant]` and
  `[economics]` key with one-line reason + sanity check), and `README.md` (plant/economics
  commands + verified walkthrough).
