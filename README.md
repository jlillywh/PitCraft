# PitCraft

[![tests](https://github.com/jlillywh/PitCraft/actions/workflows/tests.yml/badge.svg)](https://github.com/jlillywh/PitCraft/actions/workflows/tests.yml)

A 3D physics-based mining engineering simulator in the browser (Phases 1–18A complete): explore a
seeded 3D Gold, Copper, or Iron deposit, plan your mine in 2D Blueprint Mode ($0 upfront CAPEX),
review your layout with the AI Blueprint Mentor, watch crews build your site in 3D, handle live
market/weather events, and operate a profitable, zero-discharge mine with exact mass, metal,
topsoil, water, and energy/carbon balances.

- **New to PitCraft?** Read the student quick-start guide: [`HOW_TO_PLAY.md`](HOW_TO_PLAY.md)
- **Engineering numbers & roadmap:** See [`ASSUMPTIONS.md`](ASSUMPTIONS.md), [`ROADMAP.md`](ROADMAP.md), and [`CHANGELOG.md`](CHANGELOG.md)

![PitCraft active 3D Gold CIL mine with stepped pit benches and spiral ramp, stepped waste-dump lifts, zero-collision two-way haul fleet, conveyor, processing plant, TSF decant pond, water pipes, and live 3-pillar dashboard](docs/media/hero-3d-mine.webp)

## Quick Tour (Blueprint → Staged 3D Build → Live Operations)

![PitCraft animated tour: 2D Blueprint planning, AI Mentor review, 3D staged construction crane, and orbiting live haulage operations](docs/media/pitcraft-tour.gif)

[▶ Watch the full-resolution 1200×750 screen-capture video (`pitcraft-demo.mp4`, 1.0 MB)](docs/media/pitcraft-demo.mp4)

### Screenshots

| 2D Blueprint Mode & AI Mentor | 3D Subsurface Orebody & Drillholes |
| :---: | :---: |
| ![2D Blueprint Mode with AI Blueprint Mentor review and one-tap fixes](docs/media/blueprint-mentor.webp) | ![3D Subsurface Orebody interpolated from exploration drillholes under translucent terrain](docs/media/subsurface-3d.webp) |
| Plan facilities, roads, conveyors & pipes at `$0` upfront CAPEX and get instant engineering grades + one-tap fixes. | Drill exploration grids to uncover the hidden deposit (`Inferred → Indicated → Measured`) and slice grade shells in 3D. |

| Site Water Balance & Seasonal Hydrology | Real Rolling Valley DEM Terrain |
| :---: | :---: |
| ![GoldSim-style Site Water Balance Flow Diagram with 0.0 m3 closure error](docs/media/water-balance.webp) | ![Open-pit mining on rolling Valley DEM topography with graded haul roads](docs/media/valley-dem.webp) |
| Closed `0.0 m³` site water ledger linking pit dewatering, contact ponds, TSF decant reclaim, and 100-yr design storms. | Load real elevation grids (`sample_valley.asc`, Esri ASCII, GeoTIFF) for hillside pits and grade-limited haulage. |

## Run
```bash
# Linux / macOS
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python manage.py runserver

# Windows PowerShell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
.\.venv\Scripts\python.exe manage.py runserver
```
Open http://127.0.0.1:8000/ (Three.js is vendored locally under `web/static/web/vendor/three/` — works fully offline).

## Run in GitHub Codespaces
On GitHub: **Code → Codespaces → Create codespace on main**. Setup installs everything.
Then in its terminal run `.venv/bin/python manage.py runserver` and open the forwarded port 8000.
Personal accounts get 120 free core-hours a month; stop the codespace when you're done.

## Enable the AI agent (`GEMINI_API_KEY`)
All typed commands work without an API key. To type plain-English requests into the console,
get a free Gemini API key from [Google AI Studio](https://aistudio.google.com) and set
`GEMINI_API_KEY` before starting the server (never commit keys):

- **For the current terminal session (Linux / macOS):**
  ```bash
  export GEMINI_API_KEY="AIza..."
  .venv/bin/python manage.py runserver
  ```
  (On Windows PowerShell: `$env:GEMINI_API_KEY="AIza..."`.)

- **In GitHub Codespaces secrets (persists across sessions):**
  1. On GitHub, open **Settings → Codespaces → Secrets → New secret**.
  2. Set **Name** to `GEMINI_API_KEY` and paste your key as the **Value**.
  3. Under **Repository access**, select **PitCraft**, then click **Add secret**.
  4. If a codespace is already running, reload or restart it so the secret is loaded into the environment.

- **Optional — Anthropic (paid):** To use Claude instead, set `provider = "anthropic"` under
  `[agent]` in `pitcraft.toml` and export `ANTHROPIC_API_KEY` (`export ANTHROPIC_API_KEY="sk-ant-..."`).

## 2-minute walkthrough (from a bare map)
PitCraft starts on bare green ground (`500 × 400 m`, origin at the SW corner; `x` east, `y` north;
live cursor coordinates appear in the top bar). Every step below works with the typed command shown
or, with `GEMINI_API_KEY` set (or `ANTHROPIC_API_KEY` if using Anthropic), the plain-English equivalent in parentheses:

1. **Build a pit:** Left-click the ground near `(120, 200)` (`P1`), then type:
   `pit here 100 80 20` *(or: `"build a pit here, 100 by 80 m, 20 m deep"`)*
   A dashed gold outline previews a 100 × 80 × 20 m stepped-wall pit (SW corner `(70, 160)`,
   70° batter, 4 m berm, 106,380 bank m³ / 287,226 t).
   Type `confirm` (or click **Confirm**) to build **pit 1**.
2. **Build a waste dump:** Left-click near `(380, 180)` (`P2`), then type:
   `dump here 120 100` *(or: `"build a dump here, 120 by 100 m"`)*
   A dashed white outline previews a 120 × 100 m dump (SW corner `(320, 130)`, 120,000 loose m³ per 10 m lift).
   Type `confirm` (or click **Confirm**) to build **dump 1**.
3. **Build a haul road:** Click **Clear points** so the pit and dump centres are cleared, then click
   3 points from the east edge of pit 1 to the west edge of dump 1 — for example `(175, 200)`,
   `(245, 250)`, `(315, 180)` (each end sits 5 m outside the footprint, within the 20 m access limit,
   and no segment crosses the pit). Type:
   `road` *(or: `"build a haul road along these points"`)*
   A dashed preview shows the 185 m road. Type `confirm` (or click **Confirm**) to build **haul road 1**.
4. **Assign the excavator and start:** Type:
   `assign 1 1` *(or: `"assign the excavator to pit 1 and dump 1"`)*
   This connects pit 1 to dump 1 on the 185 m haul with the default 3 trucks. Type `start` (or click
   **Start**) to watch trucks haul and dump, or jump ahead with `advance 1 h` and `status`
   (after 1 h with auto-blast on: 1,952 t dug, 1,884 t dumped in 21 loads, 19,277 bank m³ blasted in place,
   13,500 kg explosives, 0 t mass balance error).

### Blast and dig walkthrough (manual blasting)
To manage blasts manually instead of using auto-blast, follow steps 1–3 above, then:

1. **Turn off auto-blast:** Uncheck **Auto-blast** in the top bar or type `autoblast off`.
2. **Assign and try digging:** Type `assign 1 1` and `advance 10 min` (or click **Start**).
   `EX1` waits in `waiting_for_blast` with `0 t` dug because no rock has been blasted yet.
3. **Fire a production shot:** Type `blast 5000` *(or click **Blast** for the default 20,000 bank m³ shot)*:
   blasts **5,000 bank m³** (13,500 t, 6,500 loose m³ of rubble) using **3,375 kg** of explosives (`0.25 kg/t`)
   and colours the blasted cells orange-brown rubble on the pit bench.
4. **Mine the shot:** Type `advance 8 h` and `status`: the fleet mines and dumps the entire shot
   (**13,500 t dug and dumped in 151 loads**, 0 t mass balance error, 0 m³ pit volume error),
   then `EX1` returns to `waiting_for_blast`.
5. **Blast a strip or re-enable auto-blast:** Click **Clear points**, click two opposite corners inside
   the pit (e.g. `(110, 170)` and `(165, 230)`), and type `blast strip` (blasts **12,875 bank m³** / 34,762 t
   on the current bench using 8,691 kg explosives). Re-check **Auto-blast** (`autoblast on`) anytime to let
   the excavator blast automatically down through the stepped benches as trucks drive `ramp down` / `ramp up`.

### Explore and mine ore walkthrough (Phase 4)
Start from a fresh bare map (`reset`) to discover the hidden gold deposit (default `geology.seed = 42`) and separate ore from waste:

1. **Drill an exploration grid:** Click opposite corners `(100, 100)` and `(260, 260)` and type:
   `drill grid 80 50` *(or click individual points and click **Drill** / type `drill`)*
   Drills 9 vertical 50 m holes on 80 m spacing: 2 hit ore (`>= 0.8 g/t` cutoff), with **DH5** at `(180, 180)`
   peaking at **3.66 g/t** (25–30 m, 50 m of ore). Colour-coded assay core sticks appear on the map.
2. **Build pit, waste dump, and ore stockpile:**
   - Click **Clear points**, click `(180, 180)` and type `pit here 90 90 25`, then `confirm` (**pit 1**, 118,060 bank m³ / 318,762 t).
   - Click `(410, 290)` and type `dump here 100 100`, then `confirm` (**dump 1**, waste).
   - Click `(400, 100)` and type `stockpile here 80 80`, then `confirm` (**ore stockpile 2**).
3. **Connect roads:** Click **Clear points**, click `(230, 180)`, `(300, 180)`, `(355, 290)` → `road` → `confirm` (193 m main haul to waste dump 1).
   Click **Clear points**, click `(300, 180)`, `(355, 100)` → `road` → `confirm` (97 m branch to ore stockpile 2).
4. **Assign with ore routing and run:** Type `assign 1 1 2` (193 m waste haul, 167 m ore haul, 0.8 g/t cutoff) and `advance 48 h` + `status`:
   **67,023 t of ore @ 1.10 g/t (2,379.3 oz contained gold)** is routed to ore stockpile 2 and **26,827 t of waste**
   to dump 1 (strip ratio **0.40 : 1**, 0 t mass balance error, 0 g gold balance error). Adjust cutoff anytime with `cutoff 1.2`.
5. **Add a processing plant (Phase 5):** Click `(280, 330)` and type `plant here` → `confirm` (or drag a box with the **Plant** toolbar button) before advancing 48 h, then type `economics`:
   mills **8,000 t** at 4,000 t/day (92% recovery), pouring **284.4 oz Au** (**$739,454** revenue vs. **$522,786** opex = **+$216,668** net cashflow, **$1,838/oz**).
6. **Add a Tailings Storage Facility (Phase 6):** Click `(70, 310)` and type `tsf here 100 80 15` → `confirm` (or drag a box with the **TSF (Tailings)** toolbar button) before advancing, then type `water`:
   tracks tailings beach settling, supernatant pond level & freeboard, reclaim water back to the plant, pit dewatering (`dewater on|off`), river discharge, and closed `0 m³` water / `0 t` solids balance errors.
7. **Try real terrain and voice (Phase 7):** Switch **Terrain** in the top bar from `Flat` to `Valley DEM` (or type `dem sample`, or `dem path/to/site.asc` / `.tif` with optional `rasterio`) to explore and mine across a rolling ~40 m valley/ridge landscape, and click **Voice** in the console (Chrome/Edge) to speak commands or plain-English requests.
8. **Switch mineral presets, processing routes & PAF/ARD (Phase 8):** Pick **Deposit** in the top bar (`Gold`, `Gold-Copper`, `Copper`, `Iron`, or type `deposit copper`), select a **Plant** processing route (`CIL Gold Mill`, `Heap Leach`, `Flotation`, or `Iron Beneficiation`, or type `plant here flotation`), and draw an engineered **PAF Dump** (`paf dump here 80 80`, assigned via `assign PIT DUMP SP PAF` or the **Assign & Cutoff** panel) to segregate Potentially Acid Forming sulfide waste and cut ARD lime treatment costs by 90%. Click **Save / Load** (`save NAME` / `load NAME`) anytime to save and resume your mine.
9. **Inspect rock strata and build the 3D subsurface orebody from your drillholes (Phase 9):** Drill exploration holes and click **Core Log** in the top bar to view the stratigraphic column (Alluvium/Overburden, Oxidized Saprolite, Transition, Fresh Sulfide bedrock), rock quality (`RQD %`), alteration halos, `NAF`/`PAF` geochemistry, and geologist notes. Once you have drilled at least **4 holes**, click **Subsurface 3D** to generate the 3D interpolated orebody (`Inferred` → `Indicated` → `Measured` as you drill infill holes), orbit beneath the translucent ground, toggle **Grade Shell (Smooth)** (`MarchingCubes`) or **Block Model (Voxels)** (`InstancedMesh`), color by **Grade**, **Ore Domain / Strata**, or **PAF / NAF**, drag the **Cutoff** and **E–W / N–S / Depth** cross-section sliders, or check **Compare vs. true deposit (spoiler)** to audit your drilled model against ground truth.

*(To load the pre-placed Phase 1 starter mine instead of bare ground, set `start = "demo"` under
`[scenario]` in `pitcraft.toml`.)*

## Developer Guide (Setup, Run & Test)

### 1. Local Setup
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```
No Node build step is required for the web app (plain ES-module JavaScript + Three.js via import map). Node.js (with Playwright Chromium) is only needed for optional browser E2E & visual audits.

### 2. Run Locally
```bash
.venv/bin/python manage.py runserver 127.0.0.1:8000
```
Open http://127.0.0.1:8000/. All configuration lives in `pitcraft.toml` (loaded by `mine/config.py`).

### 3. Architecture
- `mine/` — Pure-Python simulation engine (zero Django imports): `terrain.py`, `geology.py`, `subsurface.py`, `haulage.py` (SimPy cycles & ledgers), `plant.py`, `water.py`, `construction.py` (Blueprint & Stage 1–5 construction), `missions.py`, `events.py` (Living Mine News Ticker), `optimize.py`, `energy_blast.py`, `mentor.py`, `report.py` (Phase 13E CSV/Markdown/ZIP exports), `scenarios.py`, `save.py`, `tools.py`, `world.py`.
- `web/` — Thin Django JSON API views (`/api/state`, `/api/tick`, `/api/tool`, `/api/command`, `/api/say`, `/api/dem/upload`, `/api/export/{water.csv,economics.csv,timeseries.csv,report.md,bundle.zip}`), security middleware (`web/middleware.py`: nonce CSP + per-endpoint rate limits), and vendored Three.js front end (`web/static/web/js/app.js`).
- `tests/` — Pytest suite (500+ tests) covering physics, mass/water/topsoil closure, Blueprint staged construction, campaign scoring, optimization, mentor rules, exports, CSP/XSS security, and mobile/WCAG accessibility.

### 4. Test & Quality Gates
```bash
# Full Python unit & integration suite (500+ tests)
.venv/bin/python -m pytest

# Owner's hand-calculation checks only (never edit these to make tests pass)
.venv/bin/python -m pytest tests/test_my_checks.py -v

# Release dependency & security audit
.venv/bin/python scripts/release_security_audit.py

# Browser E2E, Blueprint, mobile/a11y, responsive & 3D laptop-GPU audits (requires Node + Chromium)
node scripts/test_phase14_blueprint_e2e.mjs
node scripts/test_phase15_onboarding_e2e.mjs
node scripts/modeler_audit.mjs --screenshots /tmp/pitcraft-audit
node scripts/pillar4_gui_audit.mjs
node scripts/test_mobile_blueprint_a11y_e2e.mjs
node scripts/student_bugbash_audit.mjs
node scripts/test_3d_experience_perf.mjs
node scripts/perf_longtask_audit.mjs
```
Tests also run on GitHub after every push (Actions tab).

### Your own checks
Add hand-calculation checks to `tests/test_my_checks.py` (or any new `tests/test_*.py` file).
Any function named `test_...` runs locally and on GitHub. Coding agents are told not to edit them.
Run only yours: `.venv/bin/python -m pytest tests/test_my_checks.py -v`.

## Working with coding agents
`AGENTS.md` has the project rules for any agent (Claude Code reads it through `CLAUDE.md`;
Antigravity through `.agent/rules/`). Each phase has a step-by-step plan in `docs/`.

## Controls
- **Graphical map toolbar (left panel):** Pick a mode to act directly on the 3D terrain — **Orbit** (default camera orbit + `P1`–`P10` markers), **Drill** (single click), **Drill Grid**, **Pit**, **Waste Dump**, **Ore Stockpile**, **Blast Strip** (left-drag a rectangle with live `W × L m` preview), **Haul Road** (click waypoints, double-click or press `Enter` to propose), and **Assign & Cutoff** (dropdown assignment + cutoff input). Press `Esc` to cancel or return to Orbit; right-drag pans and scroll zooms in all modes.
- Drag to orbit (in Orbit mode), right-drag to pan, scroll to zoom.
- Left-click the ground to drop numbered markers (`P1`–`P10`); use **Clear points** in the console to remove them.
- Pending build proposals appear as dashed outlines/lines with **Confirm** and **Cancel** buttons in the console.
- **Start / Pause**, **Speed**, **Drill**, **Drillholes** visibility, **Subsurface 3D**, **Blast**, **Auto-blast**, **Deposit** (`Gold` / `Gold-Copper` / `Copper` / `Iron`), **Terrain** (`Flat` / `Valley DEM`), **Save / Load**, and **Reset** are in the top bar; click **Voice** in the console to speak commands.
- Type commands or plain English in the console at the bottom left (`help` lists all commands):
  - Simulation, terrain & projects: `start`, `pause`, `speed 300`, `advance 1 h`, `deposit gold|gold_copper|copper|iron`, `dem flat|sample|PATH`, `save [NAME]`, `load NAME`, `saves`, `reset`, `status`, `help`
  - Fleet: `trucks 5`, `add truck [N]`, `remove truck [N]`
  - Exploration: `drill [DEPTH]`, `drill all [DEPTH]`, `drill grid [SPACING] [DEPTH]`
  - Build & assign: `pit here W L [D]`, `topsoil here W L [LIFT]`, `dump here W L [LIFT]`, `paf dump here W L [LIFT]`, `stockpile here W L [LIFT]`, `plant here [W L] [ROUTE]`, `tsf here [W L [H]]`, `road`, `confirm`, `cancel`, `strip topsoil [PIT] [PILE]`, `strip overburden [PIT] [DUMP]`, `assign PIT DUMP [SP] [PAF]`, `cutoff GRADE`
  - Plant, economics & water/ARD: `plant rate TPD`, `budget USD`, `invest USD`, `economics`, `dewater on|off`, `ard treat on|off`, `water`
  - Blasting: `blast [VOLUME]`, `blast strip`, `autoblast on|off`
  - Demo pit tweaks (resets scenario): `pit W L [D]`, `depth D`

## License
MIT, see `LICENSE`.
