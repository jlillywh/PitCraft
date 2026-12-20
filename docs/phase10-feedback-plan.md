# Phase 10 – Inter-Component Operational Feedback & Realistic Mine Process Coupling

## Educational Goal & Local-First Focus
PitCraft is a **local-first educational engineering simulator** for learning everything required to explore, design, build, run, and iteratively expand an open-pit **Gold**, **Copper**, or **Iron** mine (cloud/Heroku hosting is explicitly deferred to Phase 12 until local gameplay, operational feedback depth, and iterative living-mine workflows are dialed in).

Real mines are not static layouts or independent counters running in parallel — they are **coupled, living physical systems** where upstream access, intermediate stockpile buffers, processing plant limits, tailings/water safety, geotechnical wall stability, and working capital continuously feed back into operations, prompting the operator (or local embedded AI agent) to modify and expand the mine mid-run.

Each component below is designed to be implemented **one feedback loop at a time**, with:
- Clear physical engineering assumptions in `pitcraft.toml` and `ASSUMPTIONS.md`,
- Exact closed mass, metal, volume, and water balances (`0.0` error),
- Visible cause → effect → fix feedback in the 3D scene and HUD (**System Feedback / Bottleneck Monitor**),
- Targeted `pytest` coverage before moving to the next loop.

---

## Feedback Loop Map (Upstream ↔ Downstream)

```text
  [Pit Wall Geotech & Sump Water]
         │ (FoS < 1.10 or bench flooded -> hold/throttle pit)
         ▼
  [Pit Bench Progression & Ramp Access] ◄── (Ore stockpile ≥80% -> throttle; 100% -> halt ore)
         │                               ◄── (Waste / PAF / Topsoil dump full -> halt or ARD penalty)
         │  Haul Trucks (queue & bay congestion)
         ▼
  [ROM Ore Stockpile] ──► [Ore Conveyor] ──► [Processing Plant (CIL / Heap / Flotation / Benefic.)]
         ▲                                          │          ▲               ▲
         │ (Low feed < 4h -> mill turndown)         │          │               │
         └──────────────────────────────────────────┘          │               │
                                                               │ (Water short  │ (TSF freeboard < 2m -> throttle;
                                            [Slurry Pipeline]  │  -> throttle) │  < 0.5m -> halt slurry)
                                                    ▼          │               │
                                          [Tailings Facility (TSF)] ◄──► [Water Ponds / Pumps / Climate]
                                                    │
                                                    ▼
                                       [Cashflow / Working Capital]
```

---

## Staged Build Plan (One Component Feedback Loop at a Time)

### Increment 10.1 — Dump & Ore Stockpile Capacity Backpressure → Pit Dispatch
**Physical mechanism:**
- Every `Dump` (Ore Stockpile, Waste Dump, PAF Dump, Topsoil Pile) calculates a realistic **geometric design capacity** (`design_capacity_m3`, based on footprint, `max_lifts` / height limit, and 37° angle-of-repose pyramid frustum).
- Expose `fill_pct` (`0–100%`) and `capacity_state` (`normal` / `high` / `full`) per dump in `/api/state` and the map inspector.
- **Soft feedback (`≥ 80%` full, tunable `[feedback].stockpile_throttle_pct = 0.80`):**
  - Ore Stockpile signals pit excavators to **throttle ore loading** (slower dispatch / cycle factor, e.g. `0.5x` rate) and posts a clear advisory: *"Ore Stockpile 3 at 84% capacity — throttling pit excavators. Expand plant throughput, build a second stockpile, or slow pit fleet."*
- **Hard backpressure (`≥ 100%` full):**
  - Trucks cannot dump onto a full pad; excavators pause that material stream (`waiting_stockpile_full` / `waiting_dump_full`) until the Processing Plant draws down the stockpile via the Ore Conveyor or the user builds additional capacity.
  - **PAF Dump full:** either pauses sulfide mining (safe default) or warns that unsegregated diversion to NAF waste dump will trigger 10× ARD lime cost.
- **Educational lesson:** Why mine production (`t/day` mined) must match mill throughput (`t/day` milled) and why ROM stockpiles are finite buffers, not infinite black holes.

### Increment 10.2 — Realistic Pit Excavation Progression & Ramp/Access Gating
**Physical mechanism:**
- Enforce **physical bench & ramp access progression** inside `Pit`:
  - Bench `k + 1` cannot be blasted or dug until the **drop-cut / ramp corridor** on Bench `k` has been cleared and enough of Bench `k` (`min_bench_clearance_frac`, e.g. 60% or active strip width) provides safe working room for excavator + truck turnaround.
  - Dig cell ordering follows a **contiguous advancing bench face** radiating from the active wall-ramp foot (no jumping across uncut islands or tunneling underneath overhanging rock).
- **Geotechnical Wall-Stability Feedback (`FoS`):**
  - If `wall_fos < critical_fos` (`1.10`) — from overly steep batter/berm design or rising pore pressure (`ru`) when pit dewatering is off — the pit enters **`wall_stability_hold`** and halts excavation until dewatering lowers `ru` or walls are stabilized.
- **Pit Sump Flooding Feedback:**
  - If `pit_water_depth_m > max_operating_water_m` (`1.0 m`) — e.g. during a storm event with undersized/disabled dewatering pumps or missing diversion channels — the active bench floor enters **`bench_flooded`**, pausing excavators and trucks in the pit until pumps drain the sump below `0.5 m`.
- **Educational lesson:** Connects pit geometry, ramp design, blasting sequence, dewatering pumps, and diversion channels directly to whether the pit can physically operate.

### Increment 10.3 — TSF Freeboard & Process Water Feedback → Processing Plant
**Physical mechanism:**
- **TSF Freeboard Safety Interlock:**
  - When TSF freeboard drops below `min_freeboard_m` (`2.0 m`), the TSF signals the plant to **throttle throughput to 50%** (`tsf_freeboard_throttle`) and warns the operator to pump excess supernatant water to Contact/Evaporation Ponds or raise the embankment.
  - At critical freeboard (`< 0.5 m`), slurry discharge **halts completely** (`tsf_full_halt`) to prevent catastrophic tailings dam overtopping!
- **Process Water Scarcity Feedback:**
  - In dry/arid climates (or when reclaim pipeline/pumps are undersized), if available reclaim + pond water + permitted make-up supply is below plant slurry water demand, plant throughput scales proportionally (`water_limited`).
- **Educational lesson:** Directly demonstrates zero-discharge mine water balance — why storms, evaporation ponds, diversion channels, and reclaim pumps govern plant uptime.

### Increment 10.4 — Ore Domain & Commodity Metallurgy Feedback (Gold, Copper, Iron)
**Physical mechanism:**
- Track actual **ore domain mix** (`overburden`, `oxide`, `transition`, `sulfide`) and head grade entering the plant each step:
  - **Gold:** Oxide ore achieves high Heap Leach recovery (~85%) with zero tailings slurry, while fresh sulfide ore on a Heap Leach pad suffers severe recovery collapse (~20%) and flags *"Refractory sulfide ore on Heap Leach — switch to CIL Mill or raise cutoff"*.
  - **Copper:** Sulfide ore thrives in Flotation (~88% Cu recovery); oxidized copper in Flotation loses recovery (~35%) and flags domain mismatch.
  - **Iron:** Excess low-grade dilution drops Fe head grade below product spec threshold (`< 52% Fe`), increasing beneficiation tailings reject mass and lowering realized product price.
- **Stockpile Starvation Feedback:** When ROM stockpile buffer falls below `4 hours` of mill feed, plant automatically ramps down (`low_feed` → `starved`) and signals pit dispatch to prioritize ore benches or lower cutoff grade.
- **Educational lesson:** Teaches why geology (weathering profile, grade, sulfide vs. oxide) dictates processing route selection across Gold, Copper, and Iron mines.

### Increment 10.5 — Haulage Congestion, Dump Crest Bottlenecks & Fleet Advisor
**Physical mechanism:**
- Limit concurrent tipping bays per dump crest (derived from dump crest width ÷ truck bay spacing) and excavator loading bays (1 per excavator), making queue times and `$/t` haul cost respond realistically when a fleet is over-trucked or under-excavated.
- Surface a live **Bottleneck Advisor** when excavator queue time exceeds `25%` of cycle time (suggesting a 2nd excavator or bucket upgrade) or when excavators sit idle `> 35%` waiting for trucks (suggesting additional haul trucks).

### Increment 10.6 — Live "System Feedback & Bottleneck" Educational UI Panel
**UX design:**
- Compact, color-coded **Active Feedback Strip / Drawer** showing every active system constraint in real time:
  - Severity (`INFO` / `THROTTLE` / `HALT`)
  - **Source → Target** (e.g., `Ore Stockpile 3 → Pit 1 Excavators`)
  - **Cause & Impact** (e.g., `86% full → ore loading throttled to 50%`)
  - **Recommended Engineering Action** (e.g., `Expand Plant (+2k t/d) or add Ore Stockpile`)
- Visual 3D indicators: capacity ring / status tint on full stockpiles, flooded-sump alert badge on the pit, freeboard warning tint on TSF embankment.

---

## Suggested Order of Implementation
1. **10.1 Stockpile & Dump Capacity Backpressure → Pit Excavators** *(matches the exact example you raised and immediately teaches pit-to-mill balancing)*
2. **10.2 Pit Access Progression, Wall FoS Hold & Sump Flooding Gate** *(makes pit excavation physically grounded and couples geotech + water)*
3. **10.3 TSF Freeboard & Water Supply → Plant Throttle/Shutdown** *(completes the zero-discharge water feedback loop)*
4. **10.4 Gold / Copper / Iron Ore-Domain Metallurgy & Mill Starvation Feedback**
5. **10.5 Haulage Congestion & Live Educational Feedback UI Strip**
