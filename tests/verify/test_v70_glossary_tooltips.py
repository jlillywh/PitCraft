"""Stage V70 (Fallback Pool #2): Student Engineering Glossary & Tooltip Completeness Audit."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_v70_key_student_controls_and_kpis_have_plain_english_tooltips():
    html = (ROOT / "web" / "templates" / "web" / "index.html").read_text(encoding="utf-8")

    # Every primary toolbar & Blueprint action button must carry a descriptive title tooltip
    required_titled_ids = [
        "btn-bp-schedule",
        "btn-bp-mentor",
        "btn-bp-compare",
        "btn-bp-undo",
        "btn-subsurface",
        "btn-wb-storm",
        "btn-wb-export-csv",
        "btn-mentor-refresh",
        "btn-bp-save-a",
        "btn-bp-cmp-refresh",
    ]
    for elem_id in required_titled_ids:
        m = re.search(rf'<[^>]*id="{re.escape(elem_id)}"[^>]*>', html)
        assert m is not None, f"Missing expected control id={elem_id} in index.html"
        tag = m.group(0)
        tm = re.search(r'title="([^"]+)"', tag)
        assert tm is not None and len(tm.group(1).strip()) >= 12, (
            f"Control #{elem_id} is missing a plain-English student title tooltip: {tag}"
        )

    # All dialog modals must expose WCAG role="dialog" and aria-label
    for modal_id in (
        "bp-schedule-panel",
        "bp-compare-panel",
        "mentor-panel",
        "save-panel",
        "water-diagram-panel",
    ):
        m = re.search(rf'<[^>]*id="{re.escape(modal_id)}"[^>]*>', html)
        assert m is not None, f"Missing modal #{modal_id}"
        tag = m.group(0)
        assert 'role="dialog"' in tag, f"Modal #{modal_id} missing role='dialog'"
        assert 'aria-label="' in tag, f"Modal #{modal_id} missing aria-label"
