# PitCraft End-to-End Simulation Verification Report (V1–V7)

Every mine-building stage is verified against strict conservation invariants, independent hand calculations, deterministic seeded scenarios (Gold, Copper, Iron + campaign missions), and per-step machine-readable traces (`mine/trace.py` → JSON/CSV). Tolerances are never loosened; any real simulation defect uncovered is fixed with a dedicated regression test and logged below.

## Stage Matrix

| Stage | Scope | Test Suite | Status |
|---|---|---|---|
| **V1** | Blueprint: placement rules, overlaps, ore sterilization, CAPEX & schedule vs. hand calc, seeded determinism | `tests/verify/test_v1_blueprint.py` | ✅ PASS (5/5) |
| **V2** | Staged Construction: dependency order, durations, equipment, cost burn, nothing built early, concurrent expansions | `tests/verify/test_v2_construction.py` | 🔜 Next |
| **V3** | Mining & Haulage: dug = hauled = delivered, grade-limited DEM cycle times, dispatch KPIs | `tests/verify/test_v3_haulage.py` | ⬜ Pending |
| **V4** | Processing: recovery, metal & stockpile balances, throughput limits, Kuz-Ram fragmentation | `tests/verify/test_v4_processing.py` | ⬜ Pending |
| **V5** | Water & Tailings: per-step closed water balance, TSF capacity vs. tonnage, seasonal hydrology | `tests/verify/test_v5_water_tailings.py` | ⬜ Pending |
| **V6** | Economics, Energy & Carbon: cash flow, NPV/IRR, Scope 1/2 energy & carbon reconciled to physics | `tests/verify/test_v6_economics_energy.py` | ⬜ Pending |
| **V7** | Closure: rehab areas, topsoil salvage/re-spread conservation, closure bond & end state | `tests/verify/test_v7_closure.py` | ⬜ Pending |

---

## Stage V1 — Blueprint Verification (`tests/verify/test_v1_blueprint.py`)

| Check | Scenario / Seed | Expected / Hand Calc | Observed | Max Error | Result |
|---|---|---|---|---|---|
| Out-of-bounds, overlap & road-crossing rejection | `AU-EASY-101` | All 4 invalid placements rejected | Rejected cleanly | 0 | ✅ PASS |
| Ore-body sterilization detection | `AU-EASY-101` | `review_blueprint` flags `ore_sterilization` | Flagged with exact tonnes & value | 0 | ✅ PASS |
| Zero upfront CAPEX & `planned`-only status | `AU-EASY-101` (12 facilities) | `$0.00` CAPEX, `0` built tasks, all `planned` | `$0.00` CAPEX, `0` built, all `planned` | `$0.00` | ✅ PASS |
| Staged CAPEX preview vs. hand calculation | `AU-EASY-101` (roads, CIL plant, TSF, pond, conveyor, pipes) | Sum of `pitcraft.toml` unit rates | Matches hand sum | `< $10.00` (rounding) | ✅ PASS |
| Staged build schedule vs. hand calculation | `AU-EASY-101` (length/area-scaled + fixed durations) | `143.0 h` | `143.0 h` | `< 0.1 h` | ✅ PASS |
| Seeded determinism (Gold, Copper, Iron) | `AU-EASY-101`, `CU-EASY-404`, `FE-STD-303` | Bit-for-bit identical CAPEX, hours, Mentor grade | Identical across repeated runs | `0.0` | ✅ PASS |
| Machine-readable JSON/CSV trace & balance invariants | `SimTracer("V1_blueprint")` | `mass_err == 0.0`, `water_err == 0.0` | `0.0 t`, `0.0 m³` | `0.0` | ✅ PASS |

- **Code health finding fixed during V1:** Removed duplicate `BlueprintPlan.building_and_early_works_capex_spent_usd()` definition in `mine/construction.py`.
