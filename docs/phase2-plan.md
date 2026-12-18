# Phase 2 plan: agent and clicking

Goal: start from bare ground. The user clicks points on the map and types plain English
("build a pit here, 100 by 80 m, 20 m deep"); an AI agent turns that into tool calls that
propose a pit, dump or haul road. The user confirms, it is built, and the haulage loop runs on it.

Read `AGENTS.md` first. Do the tasks **in order**. Each task ends with: all tests pass
(`.venv/bin/python -m pytest`), then one commit named `Phase 2 task N: <title>`.
Record any judgement call in `DECISIONS.md`. If blocked, write the question in `QUESTIONS.md`
and take the simpler option.

## Ground rules
- `MineSim(cfg)` must keep building the Phase 1 demo layout from `pitcraft.toml`, so every
  existing test still passes unchanged. New behaviour comes in through new constructors/methods.
- Keep `mine/` free of Django imports. Views stay thin.
- Mass balance must still close: dug = on trucks + dumped, for every pit and dump combined.
- No new dependencies. Dijkstra is ~20 lines with `heapq`; don't add networkx.
- Tests must never call the real Anthropic API. Use a fake client (task 6).

## Task 1: Road network (`mine/roads.py`)
`RoadNetwork` with nodes (x, y) and undirected edges weighted by length.
- `add_road(points) -> road_id`: adds a polyline. An end point within `snap_m` (config
  `[roads] snap_m = 15`) of an existing node or road vertex joins that node instead of making a new one.
- `nearest_node(x, y, max_dist) -> node_id | None`.
- `shortest_path(a, b) -> Route | None` (Dijkstra, returns a `mine.route.Route` polyline).
- `to_list()` for the browser: list of polylines.

Tests (`tests/test_roads.py`): two roads sharing an end join into one network; path length equals
the hand-summed segment lengths; the shorter of two alternative paths is chosen; unconnected
points return None; snapping only happens within `snap_m`.

## Task 2: Mine layout and a bare-ground start
New `mine/layout.py` holding what has been built: `pits: dict[id, Pit]`, `dumps: dict[id, Dump]`,
`roads: RoadNetwork`, each pit's `loading_point` and each dump's `tip_point` (x, y).
- `MineSim.from_layout(cfg, terrain, layout)` builds a sim with **no** trucks running until a pit,
  a dump and a road connecting them exist and an excavator is assigned (task 3).
  The truck cycle uses `roads.shortest_path(loading_point, tip_point)` instead of the fixed route.
- Add config `[scenario] start = "bare"` (`"bare"` or `"demo"`). `World.reset()` uses it;
  `"demo"` gives the Phase 1 mine. `tests/conftest.py`'s `cfg` fixture must force `"demo"` so
  old tests are unaffected.
- Snapshot/`layout()` return lists (`pits`, `dumps`, `roads`) instead of single objects; update
  `web/static/web/js/app.js` `buildLayout` to draw all of them (pits gold outline, dumps white,
  roads as today). A bare start shows only green ground.

Tests: bare world has no trucks moving and zero tonnes after an hour; demo world matches Phase 1
numbers (reuse the existing tests).

## Task 3: Build tools with proposals (`mine/tools.py`)
Plain functions, each taking `world` plus keyword args and returning a dict
`{"ok": bool, "message": str, ...}`. These are what the agent calls.
Build tools do **not** build immediately: they create a *proposal* in `world.pending` (one at a time;
a new one replaces the old). `confirm_build()` builds it, `cancel_build()` drops it.

| Tool | Arguments | Checks |
|---|---|---|
| `propose_pit` | x, y (SW corner) or cx, cy (centre); width, length, depth | inside map; no overlap with pits/dumps; 10–400 m sides, 5–100 m deep |
| `propose_dump` | same footprint args; lift_height | inside map; no overlap |
| `propose_haul_road` | points: list of [x, y] (≥ 2) | inside map; doesn't cross a pit footprint |
| `confirm_build` / `cancel_build` | – | something is pending |
| `assign_excavator` | pit_id, dump_id | pit and dump exist and a road path connects them |
| `set_fleet` | count | 0–50 (reuse `commands.set_fleet`) |
| `start`, `pause`, `set_speed`, `status` | as in `commands.py` | – |
| `describe_mine` | – | returns a short text summary (ids, sizes, positions, what is running) |

T-junctions: if a new road's end point is within `snap_m` of the *middle* of an existing road
segment (not near a vertex), split that segment at the nearest point (add a `RoadNetwork.split_at`
method) so the roads join. Test it with a hand-computed path length.

Loading point: the point 5 m outside the pit edge nearest to the first road end. If no road is
within 20 m of a pit or dump edge, `assign_excavator` fails with a message saying a road is needed.
Each tool has a JSON-schema description in `TOOL_SPECS` (name, description, input_schema) for task 5.
Also add typed commands that call these (`pit here 100 80 20` uses the last clicked point as centre,
`road` uses all clicked points, `confirm`, `cancel`, `assign 1 1`).

Tests (`tests/test_tools.py`): each check rejects with a clear message; propose + confirm builds
and the terrain is unchanged until digging starts; propose + cancel leaves nothing; full flow
pit → dump → road → assign → run 2 h gives loads > 0 and a closed mass balance.

## Task 4: Clicks
- `POST /api/click {x, y}` appends to `world.clicks` (keep the last 10); `POST /api/clicks/clear`.
- Browser: each click drops a numbered marker (small pole + label `P1`, `P2`, …); clear button
  in the console. Clicks are included in `full_state`/tick state as `clicks`.
- Pending proposals are drawn as dashed outlines/lines (`THREE.LineDashedMaterial`), with
  **Confirm** and **Cancel** buttons shown in the console while something is pending.

Tests: click endpoint stores and caps points; clear empties them.

## Task 5: The agent (`mine/agent.py`)
`run_agent(world, user_text, client=None) -> dict(reply=str, tool_calls=list)`.
- Uses the Anthropic Python SDK Messages API with tool use: send `TOOL_SPECS`, execute each
  `tool_use` block by name against `mine.tools`, return `tool_result` blocks, loop until the model
  stops calling tools or `max_turns` (config `[agent] max_turns = 8`).
- Model from config `[agent] model = "claude-sonnet-5-5"`, `max_tokens = 1024`.
  Key from env var `ANTHROPIC_API_KEY` only. If missing, return a reply explaining how to set it.
- System prompt (keep it in `mine/agent_prompt.md`): what PitCraft is; coordinates (x east,
  y north, metres, origin SW corner, map size); always propose and ask the user to confirm,
  never call `confirm_build` unless the user said yes/OK/confirm; use clicked points
  P1..Pn when the user says "here"/"this point"; keep replies to 1–3 sentences.
  Each request includes `describe_mine()` and the clicked points as text.
- Keep the last 10 messages of conversation in `world.agent_history`.
- Log tokens used per request (from `response.usage`) and show them in the reply dict.

Tests (`tests/test_agent.py`) with a **fake client** object whose `messages.create` returns
scripted responses: a tool call to `propose_pit` then a text reply → a pit is pending;
an unknown tool name → a tool_result error, no crash; `max_turns` stops a loop that never ends;
no key → helpful message.

## Task 6: One console for both
`POST /api/say {text}`: try `run_command`; if the reply starts with "Unknown command", send the
text to `run_agent`. Also add the typed command `dump here W L [LIFT]` (centre on the last clicked point, calls `propose_dump`) to match `pit here`. The console shows agent replies in a different colour and a "thinking…"
line while waiting. Update `help`.

Tests: a known command never reaches the agent (fake agent asserts it isn't called); unknown text does.

## Task 7: Docs and a try-it script
Update `ROADMAP.md` (Phase 2 done, list what was built), `ASSUMPTIONS.md` (new config values),
`README.md` (how to set `ANTHROPIC_API_KEY`, a 2-minute walkthrough: click 2 corners → "pit here",
"confirm", click road points → "road along these", "dump here 120 by 100", "assign", "start").

## Done when
- From a bare map, a user can build pit, dump and road with clicks + English, confirm each,
  start the mine, and see trucks run on the road they drew.
- All tests pass locally and on GitHub Actions, including `tests/test_my_checks.py`.
