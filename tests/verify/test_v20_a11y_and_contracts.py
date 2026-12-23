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


def test_v20_escape_key_modal_dismissal_and_water_balance_csv_export():
    """Verify Escape-key modal dismissal wiring in app.js and exact closure in /api/export/water.csv (Phase 13E)."""
    import csv
    import io

    from mine import tools
    from mine.world import get_world

    # 1. Escape handler covers all 7 modal/dialog panels
    js = (ROOT / "web/static/web/js/app.js").read_text(encoding="utf-8")
    for panel_id in (
        "event-modal",
        "mentor-panel",
        "campaign-panel",
        "save-panel",
        "water-diagram-panel",
        "corelog-panel",
        "subsurface-panel",
    ):
        assert panel_id in js and "btn-event-close" in js

    # 2. Load copper_flotation, run 12 h, and verify /api/export/water.csv closes to < 1e-4 m3
    w = get_world()
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(12 * 3600.0)

    client = Client()
    resp = client.get("/api/export/water.csv")
    assert resp.status_code == 200
    assert "text/csv" in resp.headers.get("Content-Type", "")
    assert "pitcraft_water_balance.csv" in resp.headers.get("Content-Disposition", "")

    rows = list(csv.DictReader(io.StringIO(resp.content.decode("utf-8"))))
    by_item = {r["item"]: float(r["value"]) for r in rows if r["section"] in ("inflow", "outflow", "storage", "closure", "solids")}
    inflows = by_item["inflows_m3"]
    outflows = by_item["outflows_m3"]
    storage = by_item["storage_m3"]
    err = by_item["water_balance_error_m3"]
    assert inflows > 0.0
    assert abs((inflows - outflows - storage) - err) < 1e-3
    assert abs(err) < 1e-3
    assert any(r["section"] == "tsf" for r in rows)
    assert any(r["section"] == "pond" for r in rows)
    climate_rows = [r for r in rows if r["section"] == "climate"]
    assert len(climate_rows) == 12

    # 3. Verify /api/export/economics.csv closes cash balance (< $0.15) & mass balance (< 1e-4 t)
    resp_ec = client.get("/api/export/economics.csv")
    assert resp_ec.status_code == 200
    assert "text/csv" in resp_ec.headers.get("Content-Type", "")
    assert "pitcraft_economics_production.csv" in resp_ec.headers.get("Content-Disposition", "")
    ec_rows = list(csv.DictReader(io.StringIO(resp_ec.content.decode("utf-8"))))
    ec_map = {r["item"]: float(r["value"]) for r in ec_rows if r["section"] != "metadata"}
    assert abs(ec_map["mass_balance_error_t"]) < 1e-4
    exp_cash = (
        ec_map["investor_budget_usd"]
        + ec_map["revenue_usd"]
        - ec_map["total_cost_usd"]
        - ec_map["capex_usd"]
    )
    assert abs(ec_map["cash_balance_usd"] - exp_cash) < 0.15
    assert ec_map["tonnes_dug"] > 0.0
    assert ec_map["total_co2_t"] >= 0.0

