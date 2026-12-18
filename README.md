# PitCraft

[![tests](https://github.com/jlillywh/PitCraft/actions/workflows/tests.yml/badge.svg)](https://github.com/jlillywh/PitCraft/actions/workflows/tests.yml)

A 3D gold mine simulator in the browser. Phase 1: a haulage loop on flat ground.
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
- **Start / Pause**, the **Speed** list and **Reset** are in the top bar.
- Type commands in the console at the bottom left (`help` lists them):
  `start`, `pause`, `speed 300`, `advance 2 h`, `trucks 5`, `add truck`, `remove truck`,
  `pit 100 80 20`, `depth 25`, `reset`, `status`.
- Click the ground to log its coordinates (Phase 2 will send these to the agent).

## License
MIT, see `LICENSE`.
