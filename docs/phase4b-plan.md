# Phase 4b plan: graphical map toolbar

Goal: let the player select tools from a compact on-screen toolbar and draw pits, waste dumps,
ore stockpiles, haul roads, drillholes, drill grids, and blast strips directly on the 3D map
with live rubber-band previews, plus one-click excavator assignment — while staying 100% in sync
with typed commands and the AI agent.

Read `AGENTS.md` first. Do the tasks **in order**; each ends with all tests passing and one
commit `Phase 4b task N: <title>`.

## Ground rules
- Keep `mine/` free of Django imports; keep views thin.
- Plain JavaScript + Three.js only — no frameworks, no build step.
- Graphical actions go through `mine.tools` (same validation, proposals, and confirmation flow
  as typed commands and the AI agent).
- All existing tests (including `tests/test_my_checks.py`) must continue to pass unchanged.

## Task 1: Structured tool endpoint (`POST /api/tool`)
- Add `POST /api/tool` in `web/views.py` and `web/urls.py` accepting `{"name": "<tool>", "args": {...}}`.
- Dispatches against `mine.tools.TOOLS` (rejecting unknown tool names or non-dict args with HTTP 400).
- Returns `{"ok": bool, "reply": str, "result": dict, "reset": bool}` so the graphical toolbar
  can propose footprints, drill, blast strips, assign excavators, and set cutoff directly with
  exact coordinates without mutating `world.clicks`.

Tests (`tests/test_toolbar.py`):
- `POST /api/tool` invokes `propose_pit`, `propose_stockpile`, `propose_haul_road`, `drill`,
  `drill_grid`, `blast_strip`, `assign_excavator`, and `set_cutoff`, returning expected results
  and leaving `world.clicks` untouched.
- Bad JSON, unknown tool names, and non-dict args return HTTP 400; GET returns 405.

## Task 2: Graphical map drawing toolbar (`web/`)
- Add a compact `#toolbar` dock (left side) with tool buttons:
  - `Orbit` (default — normal left-drag orbit + left-click waypoint markers)
  - `Drill` (single click on map drills a vertical hole at cursor)
  - `Drill Grid` (left-drag rectangle on map drills a grid with live spacing/hole-count preview)
  - `Pit` (left-drag rectangle proposes a pit with live `W × L m` preview + depth/batter/berm inputs)
  - `Waste Dump` (left-drag rectangle proposes a waste dump + lift height input)
  - `Ore Stockpile` (left-drag rectangle proposes an ore stockpile + lift height input)
  - `Haul Road` (click waypoints on map with live rubber-band polyline + Finish / Undo / Esc)
  - `Blast Strip` (left-drag rectangle inside a pit blasts a strip on the current bench)
  - `Assign` (inline popover with Pit / Waste Dump / Optional Ore Stockpile dropdowns + Cutoff input)
- While any draw tool is active:
  - Left-drag draws on the map instead of orbiting (`controls.enableRotate = false`), while
    right-drag pan and scroll zoom stay active.
  - Pressing `Escape` cancels an in-progress draw or returns to `Orbit` mode.
  - Drawn footprints and roads submit via `POST /api/tool` and immediately show the existing
    dashed 3D proposal preview + Confirm / Cancel bar.
- `node --input-type=module --check < web/static/web/js/app.js` must pass.

Tests (`tests/test_toolbar.py`):
- `GET /` renders `#toolbar`, all tool buttons, inline parameter panel, and assign bar.
- `app.js` passes `node --input-type=module --check`.

## Task 3: Docs
- Update `ROADMAP.md` (record Phase 4b done), `README.md` (graphical map toolbar controls),
  and `DECISIONS.md`.
