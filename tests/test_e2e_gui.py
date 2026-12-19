"""End-to-end headless Chrome GUI test wrapper.

Run directly with:
    node scripts/e2e_gui.mjs
or via pytest with:
    PITCRAFT_E2E=1 .venv/bin/python -m pytest tests/test_e2e_gui.py -s
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
E2E_SCRIPT = ROOT / "scripts" / "e2e_gui.mjs"


@pytest.mark.skipif(
    os.environ.get("PITCRAFT_E2E", "").lower() not in ("1", "true", "yes"),
    reason="Set PITCRAFT_E2E=1 to run the full headless Chrome GUI E2E walkthrough (or run: node scripts/e2e_gui.mjs)",
)
def test_full_gui_e2e_walkthrough():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    proc = subprocess.run(
        [node, str(E2E_SCRIPT)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert proc.returncode == 0, f"E2E GUI failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "E2E GUI TEST PASSED" in proc.stdout
