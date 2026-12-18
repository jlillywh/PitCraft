# PitCraft

[![tests](https://github.com/jlillywh/PitCraft/actions/workflows/tests.yml/badge.svg)](https://github.com/jlillywh/PitCraft/actions/workflows/tests.yml)

A 3D gold mine simulator in the browser. Phase 2: start from bare ground, click the map,
and build a pit, waste dump and haul roads with typed commands or an AI agent.
See `ROADMAP.md` for where it is going and `ASSUMPTIONS.md` for the numbers.

## Run
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python manage.py runserver
```
Open http://127.0.0.1:8000/ (needs internet the first time to load Three.js from the CDN).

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
   A dashed gold outline previews a 100 × 80 × 20 m pit (SW corner `(70, 160)`, 160,000 bank m³ / 432,000 t).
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
   (after 1 h: ~1,952 t dug, ~1,884 t dumped in 21 loads, 0 t mass balance error).

*(To load the pre-placed Phase 1 starter mine instead of bare ground, set `start = "demo"` under
`[scenario]` in `pitcraft.toml`.)*

## Test
```bash
.venv/bin/python -m pytest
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
- Drag to orbit, right-drag to pan, scroll to zoom.
- Left-click the ground to drop numbered markers (`P1`–`P10`); use **Clear points** in the console to remove them.
- Pending build proposals appear as dashed outlines/lines with **Confirm** and **Cancel** buttons in the console.
- **Start / Pause**, the **Speed** list and **Reset** are in the top bar.
- Type commands or plain English in the console at the bottom left (`help` lists all commands):
  - Simulation: `start`, `pause`, `speed 300`, `advance 1 h`, `reset`, `status`, `help`
  - Fleet: `trucks 5`, `add truck [N]`, `remove truck [N]`
  - Build & assign: `pit here W L [D]`, `dump here W L [LIFT]`, `road`, `confirm`, `cancel`, `assign PIT DUMP`
  - Demo pit tweaks (resets scenario): `pit W L [D]`, `depth D`

## License
MIT, see `LICENSE`.
