# Decisions

Choices made without asking, with the simpler option picked. Newest at the bottom.

## Phase 1 (2026-12-17)
1. **Server owns sim time.** The browser polls `/api/tick` about 10×/s with real elapsed seconds; the server advances SimPy by `real_dt × speed` (real_dt clamped to 1 s, so a backgrounded tab does not jump hours). Simpler than streaming or WebSockets.
2. **One in-memory world per server process.** No database, no sessions. Every browser tab sees the same mine. Fine for a single user; revisit if multi-user is ever wanted.
3. **Terrain sent once, then diffs.** `/api/state` sends the full grid as base64 float32; each tick sends changed cell indices + new heights. Diffs are consumed by whoever polls, so a second open tab can miss some (reload fixes it).
4. **Free digging in Phase 1.** No blasting state yet; the excavator digs in-place rock directly. The swell factor is still applied (bucket payload and dump volume) so the numbers don't change when blasting arrives in Phase 3.
5. **Material leaves the pit when the bucket digs it and is on the truck at once.** No "in the bucket" state, so the ledger is just dug = on trucks + dumped.
6. **Loading rule:** whole buckets until the truck is within half a bucket of rated payload (4 passes, 89.7 t). A partial last bucket only when the pit runs out.
7. **Vertical pit walls, bench by bench, digging outward from the loading point.** Real batters/berms and ramps are Phase 3. Trucks load at the rim; the excavator sits on the bench floor.
8. **Dump fills outward from the tip point in 10 m lifts on the same footprint** (no setbacks between lifts yet).
9. **No dump queue.** Assume enough tipping room for every truck; only the excavator is a shared resource.
10. **One fixed haul route, flat.** Truck speeds don't depend on grade or rolling resistance yet; that comes with ramps and real terrain.
11. **`pit W L [D]` resizes the pit and keeps its east edge 5 m from the loading point**, then resets the scenario. Moving the pit anywhere needs clicking and road building (Phase 2).
12. **Removing a truck retires it after its current cycle** rather than deleting it mid-haul, so no tonnes are lost.
13. **Config in TOML (`pitcraft.toml`)**, read with the standard library `tomllib`. Easy to edit, no extra dependency.
14. **Three.js from the jsDelivr CDN** with an import map (pinned to 0.170.0). No build step; needs internet on first load.
15. **Terrain mesh vertices sit at cell centres**, so a cell index is a vertex index and diffs map directly. Colours show what changed: green ground, tan-to-grey pit rock (darker with depth), grey waste.
16. **Git, on branch `main`.** Repository created at the owner's request (2026-12-17). `.venv/`, caches and `.env` are ignored.

## Repo setup (2026-12-17)
17. **`AGENTS.md` is the single rules file** for every coding agent; `CLAUDE.md` just imports it and `.agent/rules/pitcraft.md` points Antigravity at it.
18. **Phase plans live in `docs/phaseN-plan.md`** as ordered tasks with tests, so any agent can implement them one commit at a time.
19. **Codespaces and CI use Python 3.13** (Django 6.1 needs 3.12+). Local development is on 3.14.
20. **Codespaces hosts are allowed only when `CODESPACES=true`**, adding `.app.github.dev` to `ALLOWED_HOSTS` and CSRF trusted origins.
21. **Phase 2 agent model defaults to `claude-sonnet-5-5`** (in config): good tool use at lower cost than Opus.

## Phase 2 (2026-12-17)
22. **Road snapping and shortest-path lookup.** Every vertex of an added road is a node in `RoadNetwork`; only the end points of a new road snap to existing nodes within `snap_m` (checked before inserting the new road's vertices so short roads cannot collapse onto themselves). `shortest_path(a, b)` accepts either node IDs or `(x, y)` coordinates (resolved via `nearest_node` with `snap_m` by default) and returns a `Route` along network nodes.
23. **Layout format and bare-ground start.** `MineLayout` stores `pits`, `dumps`, `roads`, `loading_points` and `tip_points` (also mirroring `loading_point`/`tip_point` onto the `Pit`/`Dump` objects). `MineSim.from_layout` leaves the excavator unassigned and spawns no trucks until `assign_excavator(pit_id, dump_id)` is called; `excavator_pose()` returns `None` while unassigned so a bare start renders only green ground. `MineSim.layout()` returns `pits`, `dumps`, and `roads` lists and keeps `"route"` alongside them for backward compatibility with Phase 1 callers/tests (`test_http_endpoints`).
24. **T-junction splitting and build tools (`mine/tools.py`).** `RoadNetwork.add_road` checks vertex snapping (`nearest_node`) first and only calls `split_at` on existing road segments when an end point is not within `snap_m` of an existing vertex, updating both adjacency and road polylines. `propose_dump` applies the same 10–400 m side limits as `propose_pit` and defaults `lift_height` from `pitcraft.toml` (1–50 m). `propose_haul_road` rejects segments entering a pit's open interior (Liang-Barsky) while allowing rim-adjacent roads. `World` stores `pending` (exposed in `world.state()`) and `clicks` (populated via Task 4) so typed commands (`pit here W L [D]`, `road`, `confirm`, `cancel`, `assign PIT DUMP`) call `mine.tools` directly while leaving natural-language phrases like `"pit here"`, `"road along these"`, and `"assign"` as `"Unknown command"` for the Task 6 agent fallback.
25. **Map clicks and live layout/proposal syncing.** `World.add_click(x, y)` stores `[float(x), float(y)]` pairs capped to the last 10 (`MAX_CLICKS`), and `World.state()` exports `clicks` alongside `pending` so both `/api/state` and `/api/tick` keep browser markers and proposal previews in sync. In `app.js`, `updateLayout`, `updateClicks`, and `updatePending` compare serialized keys so confirmed builds and dashed `THREE.LineDashedMaterial` previews appear on the next tick without rebuilding unchanged meshes. Map clicks only register on primary mouse button (`ev.button === 0`) so OrbitControls right-click panning does not drop markers.
26. **Anthropic tool-use agent (`mine/agent.py`).** `World.agent_history` stores clean user/assistant text turns (capped to the last 10 messages and cleared on `World.reset()`) rather than raw `tool_use`/`tool_result` blocks, preventing orphaned tool blocks when trimming history while passing live `describe_mine()` and clicked points (`P1..Pn`) on every new request. `world.lock` is released across `client.messages.create` calls so browser `/api/tick` polling is never blocked during API latency. `run_agent` returns `{"reply", "tool_calls", "usage"}` and logs per-request token counts via `logging`.
