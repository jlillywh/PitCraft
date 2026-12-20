"""Pytest wrapper for the Modeler Journey & 3D Visual Physics Audit (scripts/modeler_audit.mjs)."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
AUDIT_SCRIPT = ROOT / "scripts" / "modeler_audit.mjs"


def _has_node_and_chrome() -> bool:
    if not shutil.which("node"):
        return False
    env_bin = os.environ.get("CHROME_BIN") or os.environ.get("CHROMIUM_BIN")
    if env_bin and Path(env_bin).exists():
        return True
    pw_dir = Path.home() / ".cache" / "ms-playwright"
    if pw_dir.exists():
        for d in pw_dir.glob("chromium-*"):
            if (d / "chrome-linux64" / "chrome").exists() or (d / "chrome-linux" / "chrome").exists():
                return True
    return any(Path(p).exists() for p in ("/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"))


def test_modeler_audit_script_syntax():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    proc = subprocess.run([node, "--check", str(AUDIT_SCRIPT)], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr


@pytest.mark.skipif(
    os.environ.get("PITCRAFT_RUN_E2E") != "1" or not _has_node_and_chrome(),
    reason="Set PITCRAFT_RUN_E2E=1 (with Chrome & localhost access) to run the live Modeler Journey Audit",
)
def test_modeler_journey_and_3d_visual_physics():
    proc = subprocess.run(
        ["node", str(AUDIT_SCRIPT)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
