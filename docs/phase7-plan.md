# Phase 7 plan: real terrain and voice

Goal: load real Digital Elevation Models (Esri ASCII Grid `.asc`, NumPy `.npy`/`.npz`, and
GeoTIFF `.tif`/`.tiff` via optional `rasterio`), ship a realistic sample valley/ridge DEM so
hilly terrain works out of the box, ensure excavation/dumping/3D raycasting work accurately
on non-flat ground, and add browser voice input via the Web Speech API.

Read `AGENTS.md` first. Do the tasks **in order**; each ends with all tests passing and one
commit `Phase 7 task N: <title>`.

## Ground rules
- Default config keeps `terrain.dem_path = ""` (flat 100 m ground), so every Phase 1–6 test
  including `tests/test_my_checks.py` passes unchanged.
- Do not require `rasterio` in `requirements.txt` (heavy native GDAL build); support `.asc`
  and `.npy`/`.npz` natively with NumPy and load `.tif`/`.tiff` through optional `rasterio`.
- All mass, volume, gold, tailings, and water balances must still close to `< 1e-6` on
  non-flat DEM terrain.

## Task 1: Real DEM loader and non-flat terrain support (`mine/dem.py`, `mine/terrain.py`, `mine/world.py`, `mine/tools.py`, `mine/commands.py`, `data/sample_valley.asc`)
- Config `[terrain]`: add `dem_path = ""` (empty = flat, `"sample"` = bundled `data/sample_valley.asc`,
  or path to `.asc`, `.npy`, `.npz`, `.tif`, `.tiff`).
- `mine/dem.py`:
  - `load_dem(path, target_nx, target_ny)`: reads Esri ASCII Grid (`.asc`), NumPy (`.npy`/`.npz`),
    or GeoTIFF (`.tif`/`.tiff` via optional `rasterio`), fills nodata with median elevation, and
    bilinearly resamples onto `(target_ny, target_nx)` (`float64`).
  - Bundle a compact, realistic Esri ASCII Grid `data/sample_valley.asc` (rolling valley & ridge,
    ~92 m to ~138 m elevation).
- `Terrain.from_config(cfg)`: loads DEM heights when `dem_path` is set; keeps `original = heights.copy()`.
- `World.full_state()`: includes `"original_b64"` alongside `"heights_b64"` so browser cut/fill
  shading stays exact on hilly terrain.
- Tools (with `TOOL_SPECS`): `load_dem(path)` (`"flat"`, `"sample"`, or raster path; resets scenario).
- Typed command: `dem flat | sample | PATH`.

Tests (`tests/test_dem.py`):
- Loading `data/sample_valley.asc` produces finite non-flat heights with expected relief and shape.
- Loading a temporary `.asc` and `.npy` file preserves elevations and handles `NODATA_VALUE`.
- Mining a stepped pit and hauling to a dump on the sample DEM closes mass, pit volume, dump
  volume, gold, and water balances to `< 1e-6`.
- `dem sample` and `dem flat` commands reset the scenario cleanly and expose `original_b64` in `/api/state`.

## Task 2: Browser non-flat terrain rendering & voice input (`web/`)
- `app.js`:
  - Hydrate `S.original` from `t.original_b64` when provided; apply subtle elevation shading on
    untouched ground so valleys and ridges read clearly in 3D.
  - Raycast `pick(ev)` against the 3D `S.terrain` mesh first (fallback to horizontal plane) so
    clicks and drag-drawn footprints land accurately on hills and valleys.
  - Drape `outline()` vertices over `heightAt(px, py) + lift` so outlines conform to slopes.
  - Add top-bar/console **Voice** mic button (`#btn-voice`) using browser `SpeechRecognition` /
    `webkitSpeechRecognition`, feeding spoken commands/English directly into `say()`, with
    graceful disable when unsupported.
  - Add **Terrain** selector (`Flat` / `Valley DEM`) in the top bar for instant 1-click switching!
- `node --input-type=module --check < web/static/web/js/app.js` must pass.

Tests (`tests/test_browser_phase7.py`):
- HTML has `#btn-voice` and `#sel-terrain`, JS passes Node syntax check, `/api/state` returns
  `original_b64` and non-flat heights after `dem sample`.

## Task 3: Final Docs & Questions
- Update `ROADMAP.md` (Phase 7 done — full roadmap complete!), `ASSUMPTIONS.md`, `README.md`,
  `DECISIONS.md`, and `QUESTIONS.md` (batch questions for the owner's review).
