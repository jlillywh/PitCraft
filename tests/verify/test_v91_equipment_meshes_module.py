"""Stage V91: Verify equipment_meshes.js standalone ES module extraction & zero syntax/contract regressions."""
from __future__ import annotations

from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]


def test_v91_equipment_meshes_extracted_and_syntax_clean():
    eq_js = ROOT / "web" / "static" / "web" / "js" / "equipment_meshes.js"
    app_js = ROOT / "web" / "static" / "web" / "js" / "app.js"
    assert eq_js.is_file()
    eq_src = eq_js.read_text(encoding="utf-8")
    app_src = app_js.read_text(encoding="utf-8")

    for fn in (
        "makeTruckMesh",
        "makeWaterTruckMesh",
        "makeBlastDrillRigMesh",
        "makeDozer",
        "makeWheelLoader",
        "solveExcavatorIK",
        "makeExcavatorMesh",
    ):
        assert f"export function {fn}" in eq_src
        assert fn in app_src

    assert "from './equipment_meshes.js'" in app_src
    for p in (eq_js, app_js):
        proc = subprocess.run(["node", "--check", str(p)], capture_output=True, text=True)
        assert proc.returncode == 0, f"Syntax error in {p}: {proc.stderr}"
