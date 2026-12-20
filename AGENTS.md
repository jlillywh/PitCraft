# PitCraft

Instructions for any coding agent working in this repo (Claude Code, Antigravity, others).

A 3D gold mine simulator in the browser: "Minecraft for real mining engineering."
The user starts with bare ground, explores for ore, and builds and runs a mine
(pit, haul roads, stockpiles, waste dump, plant, tailings) by clicking on the
map and talking to an AI agent. The engineering should be credible (the owner is
a civil engineer, PE, who does mine water balance modelling), but simple, broad
assumptions are fine. Personal project.

## Stack (keep it simple, basic libraries only)
- Python backend: Django, NumPy (terrain grid, volumes), SimPy (equipment cycles).
- Front end: plain JavaScript + Three.js (ES modules from a CDN via an import map). No frameworks, no build step.
- Agent (Phase 2+): Anthropic Python SDK with tool use. The agent turns plain English plus clicked coordinates into tool calls.
- Terrain: heightmap at 1 m per cell. Real DEMs (rasterio) in Phase 7.

## Layout
- `pitcraft.toml` – every tunable value (one config file). Explained in `ASSUMPTIONS.md`.
- `mine/` – pure-Python simulation, no Django imports:
  - `config.py` load config, derived values (bucket payload)
  - `terrain.py` `Terrain` grid, `Pit` (bench-by-bench excavation), `Dump` (lift-by-lift placement)
  - `route.py` haul road polyline
  - `haulage.py` `MineSim`: SimPy load–haul–dump–return model, mass ledger, snapshots for the browser
  - `world.py` the running world (play/pause/speed, lock), module-level singleton
  - `commands.py` tool functions + typed-command parser (Phase 2 agent calls the same functions)
- `web/` – Django app: thin JSON views (`/api/state`, `/api/tick`, `/api/command`), template, static JS/CSS.
- `pitcraft/` – Django project settings (no database).
- `tests/` – pytest.

## Conventions
- Coordinates: x = east, y = north, z = elevation, metres, origin at the SW corner of the grid. `heights[j, i]` is the cell centred at ((i+0.5)·cell, (j+0.5)·cell). Three.js maps (x, y, z) → (x, z − zRef, −y).
- Volumes: in-place (bank) m³ in the pit, loose m³ on dumps/stockpiles (bank × swell). Masses in tonnes.
- Mass and volume must balance: dug = on trucks + dumped, and terrain volume change matches tonnes ÷ density (× swell for loose).
- The server owns simulation time. The browser polls `/api/tick` with real elapsed seconds; the server advances by `real_dt × speed`.

## Working rules
- Keep going without stopping to ask questions. When unsure, pick the simpler option, record it in `DECISIONS.md`, move on.
- Put real questions for the owner in `QUESTIONS.md`; they are answered in batches.
- Every assumption goes in `pitcraft.toml` (value) and `ASSUMPTIONS.md` (value + one-line reason).
- Write pytest tests for simulation and mass-balance logic. Tests passing is how a step counts as done.
- After any UI (`web/`) or 3D visual/physics (`mine/terrain.py`, `mine/haulage.py`) change, run the real-modeler browser audit (`node scripts/modeler_audit.mjs --screenshots /tmp/pitcraft-audit`) and inspect the rendered screenshots to catch layout, menu, buried-equipment, blast-safety, or dump-ramp issues before declaring the change ready.
- **Standing server rule:** After every commit, restart the live `:8001` dev server (`--noreload`, log `/tmp/pitcraft-8001.log`) and hit the changed feature once on `:8001` before reporting done.
- Small, working increments. Every phase ends with something to open in the browser and try.
- Keep `ROADMAP.md` updated as phases progress.
- Work from the phase plan in `docs/` (e.g. `docs/phase2-plan.md`): one task at a time, in order. After each task: run the tests, then commit with a short message naming the task. Don't start the next task with failing tests.
- Don't change public behaviour the plan doesn't ask for. Don't add dependencies beyond `requirements.txt` without recording why in `DECISIONS.md`.
- The owner's own checks live in `tests/test_my_checks.py`. Never edit or delete them to make a change pass; if one fails, fix the code or raise it in `QUESTIONS.md`.
- Never commit secrets. The Anthropic key comes from the `ANTHROPIC_API_KEY` environment variable only.

## Commands
- Set up: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`
- Run: `.venv/bin/python manage.py runserver` then open http://127.0.0.1:8000/
- Test: `.venv/bin/python -m pytest`
- Modeler UI & 3D Visual Audit: `node scripts/modeler_audit.mjs --screenshots /tmp/pitcraft-audit` (or full GUI E2E: `node scripts/e2e_gui.mjs`)
