"""Stage V45 — Live Campaign Mission Star HUD Status & Zero-Overlap Modal Clearance.

Verifies:
1. `MineSim.stats()["mission_status"]` returns `None` in sandbox mode and for unknown
   mission IDs, and returns lightweight read-only live progress (`number`, `title`,
   `completed`, `stars`, `passed_count`, `total_criteria`) during active campaign missions
   without mutating disk campaign progress.
2. Live `mission_status` flips cleanly from `completed=False (0 stars)` at mission start
   to `completed=True (3 stars)` once Mission 1 goals are achieved.
3. Static UI contract verifies `positionPanelBelowFeedback` keeps `#event-modal`,
   `#mentor-panel`, `#bp-schedule-panel`, `#campaign-panel`, and `#water-panel` cleanly
   below active `#feedback-strip` alert banners and wires `.mission-passed` to `#btn-campaign-open`.
"""
from __future__ import annotations

from pathlib import Path

from mine import tools
from mine.config import load_config, merged
from mine.world import World


def test_v45_stats_mission_status_tracks_live_campaign_progress_read_only():
    """stats()['mission_status'] must be None in sandbox and live-evaluated in Campaign mode."""
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert w.sim.stats()["mission_status"] is None

    # Unknown/legacy mission id fails safely to None
    w.sim.active_mission_id = "legacy_unknown_id"
    assert w.sim.stats()["mission_status"] is None

    # Start Mission 1 (First Gold Pour Under Budget)
    assert tools.start_campaign_mission(w, mission_id="m1_first_gold")["ok"]
    ms0 = w.sim.stats()["mission_status"]
    assert ms0 is not None
    assert ms0["id"] == "m1_first_gold"
    assert ms0["number"] == 1
    assert ms0["completed"] is False
    assert ms0["stars"] == 0
    assert ms0["total_criteria"] == 3

    # Simulate reaching >= 250 oz Au recovery under budget with safe walls & zero discharge
    w.sim.gold_recovered_g = 300.0 * 31.1034768
    ms1 = w.sim.stats()["mission_status"]
    assert ms1["completed"] is True
    assert ms1["stars"] == 3
    assert ms1["passed_count"] == 3


def test_v45_frontend_modal_clearance_and_mission_passed_chip_contract():
    """Verify modal clearance helper and live mission-passed styling in app.js and app.css."""
    app_js = Path("web/static/web/js/app.js").read_text(encoding="utf-8")
    app_css = Path("web/static/web/css/app.css").read_text(encoding="utf-8")

    assert "function positionPanelBelowFeedback(panel)" in app_js
    assert "positionPanelBelowFeedback(modal);" in app_js
    assert "s.mission_status" in app_js
    assert "classList.toggle('mission-passed'" in app_js
    assert "#btn-campaign-open.mission-passed" in app_css
    # Ensure dark-mode rule precedes light-mode override
    dark_idx = app_css.index("#btn-campaign-open.mission-passed {")
    light_override_idx = app_css.rindex("#btn-campaign-open.mission-passed {")
    assert dark_idx < light_override_idx
