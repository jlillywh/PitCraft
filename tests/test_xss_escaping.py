"""Automated XSS / innerHTML escaping regression tests (Quality Gap #2 — WEB_APP_STANDARDS.md)."""
from __future__ import annotations

from pathlib import Path

import pytest

from mine import save

APP_JS = Path(__file__).resolve().parent.parent / "web" / "static" / "web" / "js" / "app.js"


def test_app_js_escapes_dynamic_html_and_uses_dom_for_saves_and_inspector():
    src = APP_JS.read_text(encoding="utf-8")
    assert "function escHtml(" in src, "escHtml helper must be defined in app.js"
    # User-supplied save names must never be interpolated into innerHTML
    assert '<option value="${s.name}"' not in src
    # Inspector rows must use textContent/DOM nodes instead of raw <dt>${k}</dt><dd>${v}</dd>
    assert "<dt>${k}</dt><dd>${v}</dd>" not in src
    # Feedback strip alerts must escape all dynamic strings
    assert "${escHtml(a.source)}" in src
    assert "${escHtml(a.target)}" in src
    assert "${escHtml(a.cause)}" in src
    assert "${escHtml(a.effect)}" in src
    assert "${escHtml(a.fix)}" in src
    # Fleet status labels must be escaped
    assert "${escHtml(stateLabel(t.state))}" in src
    assert "${escHtml(stateLabel(exState))}" in src


def test_save_name_sanitization_strips_xss_and_path_traversal():
    for raw in ("<script>alert(1)</script>", "../../etc/passwd", "foo/bar", "a\"b'c"):
        clean = save.sanitize_name(raw)
        assert all(ch not in clean for ch in ("<", ">", "/", "\\", "..", '"', "'"))
        assert len(clean) <= 64
    for empty in ("   ", "<>///", "..."):
        with pytest.raises(ValueError):
            save.sanitize_name(empty)
