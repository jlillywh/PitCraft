# How to Play PitCraft

**PitCraft** is a 3D physics-based mining engineering simulator built for students. Plan your mine in 2D Blueprint Mode ($0 upfront cost), review your engineering plan with the AI Blueprint Mentor, watch crews build your site in 3D, and run a profitable, zero-discharge operation across Gold, Copper, and Iron deposits.

---

## 1. Start a Mission or Pick a Seed
- Click **Campaign** in the bottom Console bar to start the 4-mission student campaign:
  1. **Mission 1 — First Gold Pour Under Budget** (`AU-EASY-101`): Learn 2D Blueprinting, staged construction, ore milling, and capital discipline.
  2. **Mission 2 — Zero-Discharge Wet Season** (`AU-STD-202`): Survive a tropical monsoon and 100-year storm with pit dewatering, contact water ponds, and zero off-site discharge.
  3. **Mission 3 — Hit 12,000 t/d With Your Fleet** (`FE-STD-303`): Match excavators, trucks, and Queue-Aware GPS dispatch on a high-tonnage iron ore deposit.
  4. **Mission 4 — Close the Mine With Positive NPV** (`CU-EASY-404`): Run a profitable copper operation, salvage topsoil, and rehabilitate waste dumps to cut your closure bond.
- Or pick a **Starter Scenario** (`Gold HL`, `Copper`, `Iron`) or share a **Seed Code** (like `AU-EASY-101`) with classmates to compare designs on the exact same hidden orebody!

## 2. Explore the Hidden Orebody
1. Click **Explore → Drill** (or pick **Drill** in the toolbar) and click on the map to drill exploration holes.
2. Click **Core Log** to inspect rock strata (Overburden, Oxide, Transition, Fresh Sulfide), grade, and `PAF/NAF` geochemistry.
3. After **4+ drillholes**, click **Subsurface 3D** to see your 3D interpolated orebody beneath the ground and decide where to place your pit.

## 3. Plan Your Mine in 2D Blueprint Mode ($0 Upfront CAPEX)
- Click **Blueprint 2D** in the top bar. Nothing is built and **$0 is spent** while you draft!
- Use the **DRAW** panel on the left to lay out:
  - **Pit** over the high-grade orebody
  - **Topsoil Pile** (to salvage topsoil before digging!)
  - **Waste Dump** (and **PAF Dump** if mining sulfide rock)
  - **Ore Stockpile**, **Processing Plant**, and **TSF (Tailings)** (required for CIL / Flotation mills)
  - **Haul Roads**, **Ore Conveyor**, **Slurry Pipe**, and **Water Ponds / Pipes**
- Click **Mentor Review** in the Blueprint bar! The **AI Blueprint Mentor** checks real engineering rules (ore sterilization, TSF capacity, haul road grade ≤ 10%, 100-year storm pond storage, wall stability FoS, topsoil salvage) and offers **one-tap fixes**.

## 4. Approve & Watch Staged 3D Construction
- Click **Approve & Build** in the Blueprint bar (or open **Schedule** to inspect every build stage and undo any unapproved item first).
- The camera glides smoothly into 3D as crews build your mine in real dependency order:
  1. **Stage 1:** Early Works (Laydown Yard, Site Office, Access Road)
  2. **Stage 2:** Roads, Conveyors & Water/Slurry Pipes
  3. **Stage 3:** Pad Site-Prep, Liners & Water Ponds
  4. **Stage 4:** Processing Plant & TSF Starter Dam (watch the amber scaffolding and slewing tower crane!)
  5. **Stage 5:** Mid-Run Blueprint Expansions (pit pushbacks, dump extensions, TSF raises, mill expansions, and road/pipe reroutes build progressively while operations keep running!)
- Use the **Speed** selector (`1x`..`60x`) or **Skip…** (`+1 hour`, `+6 hours`, `+1 day`, `+7 days`, `+30 days`) to fast-forward through construction or operations.

## 5. Run Operations & Solve Live Engineering Trade-Offs
- Click **Start** to run the mine! Watch haul trucks climb pit ramps, tip waste/ore, wheel loaders feed the conveyor, and the plant pour gold/copper/iron.
- Watch the top **System Feedback Banner** for live `Cause → Effect → Engineering Fix` alerts (e.g., stockpile full, pond overflow, pit sump flooding, storm surge, or wall FoS warnings), and respond to **Living Mine News Ticker** market & weather events (*Option A vs Option B* real trade-offs).
- Use the right-hand **Dashboard** to monitor **Cash Balance**, **NPV / IRR**, **Material & Water Balance** (always `0.0` mass and water error!), and **Mine Sequence**.
- Click any built facility on the 3D map to open the **Inspector** — deepen or push back your pit, expand your plant (+2,000 t/d), raise a TSF dam (+3 m), set pond water-level pumpdown targets, or rehabilitate waste dumps with salvaged topsoil.
- Toggle **Engineer View** in the Dashboard to unlock deeper tools: 3D Optimised Pit Shells & Lane Cutoff Curve, Queue-Aware GPS Dispatch KPIs, Kuz-Ram Blast Fragmentation (`P80`), and Scope 1/2 Energy & Carbon Intensity (`CO₂e / oz`), or use **File → Export Full Lab Bundle (ZIP)…** to download your Markdown report and closed Water/Economics/Time-Series CSVs.

## 6. Score & Iterate
- Click **Campaign → Check Score** to see your **0–3 Star** rating and plain-English *Why* breakdown for every criterion, unlock the next mission, or tweak your layout and replay for 3 stars!

## 5. Advanced Mine Engineering Tools (Milestone 3 & 4)
- **Pit Cross-Section Profile:** Open **View → Pit Cross-Section Profile…** to slice a live 2D elevation & ore-grade bench profile East–West, North–South, or between any two clicked map points (`P1 → P2`).
- **Multi-Excavator Independent Pits:** Buy a second excavator (`EX2`) and assign `EX1` to Pit 1 and `EX2` to Pit 2 (`assign_excavator(..., excavator_id=2)`) to run simultaneous zero-collision haul loops.
- **Live Fleet Traffic Telemetry:** Watch **Haul (km/h)**, **Queue %**, and **Yield** counters right above the Fleet list in the right Dashboard, and click any bottleneck alert pill (`Focus`) to pan directly to the facility.
- **Stepped Waste Dumps & Tall-Dump Switchbacks:** Waste dumps grow lift-by-lift with `3.5 m` catch berms; expanding a waste dump to 4–6 lifts automatically aligns a mid-slope switchback ramp (`<= 10%` grade).
- **Millisecond Blast Wave & Drill Rig:** Watch `DR1` paint orange stemming collars on the pit bench and fire a sequential 25 ms echelon detonation wave on manual, strip, or auto blasts.
