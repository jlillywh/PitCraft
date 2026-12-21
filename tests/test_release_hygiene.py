"""Automated release hygiene tests (Quality Gap #6 — WEB_APP_STANDARDS.md)."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_changelog_deploy_log_readme_and_perf_audit_exist():
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## [0.17.0]" in changelog
    deploy_log = (ROOT / "DEPLOY_LOG.md").read_text(encoding="utf-8")
    assert "2d6ab74" in deploy_log
    assert "Staging" in deploy_log
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "manage.py runserver" in readme
    perf = (ROOT / "scripts" / "perf_longtask_audit.mjs").read_text(encoding="utf-8")
    assert "PerformanceObserver" in perf and "longtask" in perf
