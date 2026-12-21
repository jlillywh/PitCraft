"""Stage V20 — WCAG 2.1 AA Accessibility, Landmark/Label Parity & Static Asset Hygiene Verification.

Verifies:
1. Rendered `/` HTML has `lang="en"`, `<main>`, `<header>`, `<nav>`, dialog roles,
   and zero duplicate DOM `id` attributes.
2. 100% of interactive `<button>`, `<input>`, `<select>`, and `<textarea>` controls
   have an accessible name (visible text, wrapping `<label>`, `<label for>`, `aria-label`,
   `aria-labelledby`, or `title`).
3. Zero inline `on*=` event handlers (strict CSP hygiene), CSP nonce present on `<script type="importmap">`.
4. `app.css` provides `:focus-visible` keyboard focus rings and light/dark theme variables.
"""
from __future__ import annotations

import os
import re
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

import django
from django.test import Client

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pitcraft.settings")
if not django.apps.apps.ready:
    django.setup()

ROOT = Path(__file__).resolve().parent.parent.parent


class _A11yAuditParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.in_label = 0
        self.label_fors: set[str] = set()
        self.ids: list[str] = []
        self.tags: set[str] = set()
        self.roles: set[str] = set()
        self.unlabeled_controls: list[tuple[str, str]] = []
        self.inline_handlers: list[tuple[str, str]] = []
        self._in_button = False
        self._btn_meta: tuple[str, bool] | None = None
        self._btn_text: list[str] = []
        self.unlabeled_buttons: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        d = {k: ("" if v is None else v) for k, v in attrs}
        self.tags.add(tag)
        if "id" in d and d["id"]:
            self.ids.append(d["id"])
        if "role" in d and d["role"]:
            self.roles.add(d["role"])
        for k in d:
            if k.lower().startswith("on"):
                self.inline_handlers.append((tag, k))

        if tag == "label":
            self.in_label += 1
            if d.get("for"):
                self.label_fors.add(d["for"])
        elif tag == "button":
            self._in_button = True
            has_attr_lbl = bool(d.get("aria-label") or d.get("aria-labelledby") or d.get("title"))
            self._btn_meta = (d.get("id", "<no-id>"), has_attr_lbl)
            self._btn_text = []
        elif tag in ("input", "select", "textarea"):
            if d.get("type") == "hidden":
                return
            if self.in_label > 0:
                return
            if d.get("id") and d["id"] in self.label_fors:
                return
            if d.get("aria-label") or d.get("aria-labelledby") or d.get("title"):
                return
            self.unlabeled_controls.append((tag, d.get("id", "<no-id>")))

    def handle_data(self, data: str) -> None:
        if self._in_button:
            self._btn_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "label" and self.in_label > 0:
            self.in_label -= 1
        elif tag == "button" and self._in_button:
            self._in_button = False
            if self._btn_meta is not None:
                bid, has_attr_lbl = self._btn_meta
                if not has_attr_lbl and not "".join(self._btn_text).strip():
                    self.unlabeled_buttons.append(bid)
            self._btn_meta = None


def test_v20_rendered_html_wcag_landmarks_unique_ids_and_100pct_labeled_controls():
    """Rendered / HTML must pass landmark, unique-ID, CSP-handler, and 100% accessible-name checks."""
    client = Client()
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.content.decode("utf-8")

    assert re.search(r'<html[^>]*\blang="en"', html), "Missing lang='en' on <html>"
    assert re.search(r'<script[^>]*type="importmap"[^>]*\bnonce="[^"]+"', html), "Importmap missing CSP nonce"

    p = _A11yAuditParser()
    p.feed(html)

    assert "main" in p.tags, "Missing <main> landmark"
    assert "header" in p.tags, "Missing <header> landmark"
    assert "nav" in p.tags, "Missing <nav> landmark"
    assert "dialog" in p.roles, "Missing role='dialog' on modals"

    dup_ids = {k: v for k, v in Counter(p.ids).items() if v > 1}
    assert not dup_ids, f"Duplicate DOM IDs found: {dup_ids}"
    assert not p.inline_handlers, f"Inline event handlers violate strict CSP: {p.inline_handlers}"
    assert not p.unlabeled_buttons, f"Unlabeled <button> elements: {p.unlabeled_buttons}"
    assert not p.unlabeled_controls, f"Unlabeled form controls: {p.unlabeled_controls}"


def test_v20_css_focus_visible_and_light_dark_theme_tokens():
    """CSS must provide visible keyboard focus rings and light/dark theme custom properties."""
    css = (ROOT / "web/static/web/css/app.css").read_text(encoding="utf-8")
    assert ":focus-visible" in css, "Missing :focus-visible keyboard focus styling in app.css"
    assert "body.theme-dark" in css or "[data-theme=" in css or "prefers-color-scheme" in css
    assert "#view {" in css
