"""Stages V81, V86 & V87:
- V81: ES-module split (`web/static/web/js/geometry_utils.js`) imported cleanly by `app.js`
- V86: Rotating 4-station TSF perimeter slurry spigot indexing (`active_spigot_index`)
- V87: Floating Pit Dewatering Sump Pump Pontoon & Rising Main 3D visual wiring
"""
from __future__ import annotations

from pathlib import Path

from mine.terrain import Terrain
from mine.water import TailingsFacility

ROOT = Path(__file__).resolve().parents[2]


def test_v81_geometry_utils_es_module_extracted_from_app_js():
    util_js = (ROOT / "web" / "static" / "web" / "js" / "geometry_utils.js").read_text(encoding="utf-8")
    app_js = (ROOT / "web" / "static" / "web" / "js" / "app.js").read_text(encoding="utf-8")
    for fn in ("decodeFloat32", "decodeUint8", "angleLerp", "fmt", "clock", "stateLabel", "ptToSegmentDist", "ptToPolylineDist"):
        assert f"export function {fn}" in util_js or f"export const {fn}" in util_js
        assert f"function {fn}(" not in app_js, f"Duplicate definition of {fn} still left in app.js"
    assert "from './geometry_utils.js'" in app_js


def test_v86_tsf_spigot_rotates_every_5000_tonnes_and_exposes_in_layout():
    t = Terrain(250.0, 250.0, 1.0, 100.0)
    tsf = TailingsFacility(t, 40.0, 40.0, 100.0, 80.0, dam_height_m=15.0)
    assert tsf.active_spigot_index == 0
    assert tsf.to_dict(1)["active_spigot_index"] == 0

    tsf.deposit_solids(5_500.0, dry_density_t_m3=1.4)
    assert tsf.active_spigot_index == 1
    assert tsf.to_dict(1)["active_spigot_index"] == 1

    tsf.deposit_solids(10_000.0, dry_density_t_m3=1.4)
    assert tsf.active_spigot_index == 3

    tsf.deposit_solids(5_000.0, dry_density_t_m3=1.4)
    assert tsf.active_spigot_index == 0  # wraps cleanly 0 -> 1 -> 2 -> 3 -> 0

    app_js = (ROOT / "web" / "static" / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert "tsf.active_spigot_index" in app_js
    assert "const spigFracs = [0.22, 0.41, 0.59, 0.78];" in app_js


def test_v87_pit_dewatering_sump_pontoon_and_rising_main_wired():
    app_js = (ROOT / "web" / "static" / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert "Floating Pit Dewatering Sump Pump Pontoon" in app_js
    assert "dewatering_on !== false" in app_js
    assert "pumpHouse" in app_js
