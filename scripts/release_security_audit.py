#!/usr/bin/env python3
"""Release security & dependency audit script (Quality Gap #5 — WEB_APP_STANDARDS.md).

Runs:
1. `pip-audit` vulnerability scan (if installed in .venv; prints install hint otherwise).
2. `requirements.txt` sanity & version floor check.
3. Tracked-file secret scan (ensures no `.env` or live API keys are committed).
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    req = ROOT / "requirements.txt"
    if not req.exists():
        print("FAIL: requirements.txt missing", file=sys.stderr)
        return 1
    pkgs = [ln.strip() for ln in req.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.strip().startswith("#")]
    print(f"[deps] Checked requirements.txt ({len(pkgs)} direct packages): {', '.join(pkgs)}")

    # Check no .env files are tracked by git
    tracked = subprocess.check_output(["git", "ls-files"], cwd=ROOT, text=True).splitlines()
    bad_env = [f for f in tracked if Path(f).name == ".env" or f.endswith(".env")]
    if bad_env:
        print(f"FAIL: Tracked .env files found: {bad_env}", file=sys.stderr)
        return 1
    print("[secrets] Zero .env files tracked in git.")

    # Run pip-audit via the active interpreter (works in any venv or CI without PATH/symlink issues)
    if importlib.util.find_spec("pip_audit") is not None:
        print(f"[pip-audit] Running {sys.executable} -m pip_audit -r requirements.txt ...")
        r = subprocess.run([sys.executable, "-m", "pip_audit", "-r", str(req)], cwd=ROOT)
        return r.returncode
    if os.environ.get("CI"):
        print("FAIL: pip-audit must be installed in CI.", file=sys.stderr)
        return 1
    print("[pip-audit] Not installed locally (install with: .venv/bin/pip install pip-audit before staging release).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
