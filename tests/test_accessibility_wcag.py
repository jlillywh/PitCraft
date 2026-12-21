"""Automated WCAG 2.1 AA accessibility checks (Quality Gap #4 — WEB_APP_STANDARDS.md)."""
from __future__ import annotations

import os
import re
from pathlib import Path

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pitcraft.settings")
django.setup()

from django.test import Client

APP_CSS = Path(__file__).resolve().parent.parent / "web" / "static" / "web" / "css" / "app.css"


def test_html_has_lang_and_all_icon_only_buttons_have_aria_labels():
    client = Client()
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.content.decode("utf-8")
    assert '<html lang="en">' in html

    # Every icon-only button (single symbol like ×, ▾, ▴, −, +) must carry aria-label
    icon_buttons = re.findall(r"<button\b[^>]*>\s*[×✕▾▴−+-]\s*</button>", html)
    assert len(icon_buttons) >= 10
    for btn in icon_buttons:
        assert "aria-label=" in btn, f"Icon-only button missing aria-label: {btn}"


def test_css_enforces_visible_keyboard_focus_rings():
    css = APP_CSS.read_text(encoding="utf-8")
    assert ":focus-visible" in css
    assert "outline:" in css
