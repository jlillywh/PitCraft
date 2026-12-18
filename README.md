# PitCraft

A 3D gold mine simulator in the browser. Phase 1: a haulage loop on flat ground.
See `ROADMAP.md` for where it is going and `ASSUMPTIONS.md` for the numbers.

## Run
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python manage.py runserver
```
Open http://127.0.0.1:8000/ (needs internet the first time to load Three.js from the CDN).

## Test
```bash
.venv/bin/python -m pytest
```

## Controls
- Drag to orbit, right-drag to pan, scroll to zoom.
- **Start / Pause**, the **Speed** list and **Reset** are in the top bar.
- Type commands in the console at the bottom left (`help` lists them):
  `start`, `pause`, `speed 300`, `advance 2 h`, `trucks 5`, `add truck`, `remove truck`,
  `pit 100 80 20`, `depth 25`, `reset`, `status`.
- Click the ground to log its coordinates (Phase 2 will send these to the agent).
