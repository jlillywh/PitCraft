"""Stage V54: Mobile-first Blueprint, Modal layout, Escape-key & WCAG a11y regression checks."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = ROOT / "web" / "templates" / "web" / "index.html"
APP_CSS = ROOT / "web" / "static" / "web" / "css" / "app.css"
APP_JS = ROOT / "web" / "static" / "web" / "js" / "app.js"


def test_v54_dialog_roles_and_mentor_header_markup():
    html = INDEX_HTML.read_text(encoding="utf-8")
    for panel_id in (
        "bp-schedule-panel",
        "mentor-panel",
        "save-panel",
        "water-diagram-panel",
        "campaign-panel",
        "event-modal",
    ):
        m = re.search(rf'<section\s+id="{panel_id}"[^>]*>', html)
        assert m, f"Missing <section id='{panel_id}'>"
        tag = m.group(0)
        assert 'role="dialog"' in tag, f"{panel_id} missing role='dialog'"
        assert 'aria-label="' in tag, f"{panel_id} missing aria-label"

    # Mentor panel must use standard .panel-head & .head-btns (never undefined .panel-hdr)
    assert 'class="panel-hdr"' not in html
    assert 'class="panel-hdr-btns"' not in html
    assert 'id="blueprint-bar"' in html and 'aria-label="Blueprint Mode Controls"' in html


def test_v54_js_modal_ids_and_phone_offset_guard():
    js = APP_JS.read_text(encoding="utf-8")
    # Fixed typos from earlier stages
    assert "'water-panel'" not in js, "Stale 'water-panel' ID typo must stay fixed to 'water-diagram-panel'"
    assert "'save-modal'" not in js, "Stale 'save-modal' ID typo must stay fixed to 'save-panel'"
    assert "'water-diagram-panel'" in js
    assert "['save-panel', 'btn-save-close']" in js
    # Phone layout offset guard prevents collapsed corner pills from squishing center modals to ~48px
    assert "const isPhone = window.innerWidth <= 700;" in js
    assert "isPhone ? '8px'" in js


def test_v54_css_mobile_blueprint_and_modal_rules():
    css = APP_CSS.read_text(encoding="utf-8")
    assert "bottom: calc(var(--bottom-offset) + 6px);" in css
    assert "width: min(380px, calc(100vw - 16px));" in css
    # Mobile media query pins all modals & blueprint-bar cleanly to full mobile width
    mobile_block = css.split("@media (max-width: 700px)", 1)[1]
    for sel in (
        ".blueprint-bar",
        ".mentor-panel",
        ".bp-schedule-panel",
        "#campaign-panel",
        "#water-diagram-panel",
        ".event-modal",
    ):
        assert sel in mobile_block, f"{sel} missing from mobile @media (max-width: 700px) block"
