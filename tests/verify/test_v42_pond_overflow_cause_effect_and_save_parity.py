"""Stage V42 — Per-Pond Overflow Telemetry, Cause-and-Effect Alerts & Save/Restart Parity.

Verifies:
1. When a WaterPond exceeds usable capacity under heavy rainfall/storm/runoff, `WaterPond`
   records exact cumulative `overflow_m3` and active `last_overflow_m3_day`, while site
   water balance remains strictly closed (`|water_balance_error_m3| < 1e-4`).
2. `MineSim.feedback_alerts()` emits a structured Cause -> Effect -> Fix `pond_overflow_<id>`
   alert citing live inflow vs evaporation drivers and concrete fixes (`Diversion Channel`,
   `Evaporation Pond (1.35x evap)`), and `water_network_state()` marks the overflowing pond
   node as `status == "crit"` with `overflow_m3` / `last_overflow_m3_day`.
3. `MineSim.feedback_alerts()` emits a `pond_high_<id>` warning when a pond is 85–98% full
   before overflowing.
4. `engineering_tutor(topic="overflow")` diagnoses the exact overflowing pond, volume, and
   `1.35x` Evaporation Pond factor.
5. `save_project()` / `load_project()` preserves `overflow_m3` & `last_overflow_m3_day`
   losslessly, and `restart_simulation()` zeroes them cleanly on Day-1 rewind.
"""
from __future__ import annotations

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.save import load_project, save_project
from mine.world import World


def _build_pit_and_small_pond(w: World) -> None:
    assert tools.propose_pit(w, x=150, y=150, width=90, length=80, depth=20)["ok"]
    assert tools.confirm_build(w)["ok"]
    # Large waste dump pad so heavy rain generates realistic contact runoff into the small pond
    assert tools.propose_dump(w, x=320, y=220, width=110, length=100, lift_height=10)["ok"]
    assert tools.confirm_build(w)["ok"]
    # Small contact pond (25x20x2.5 m, min_freeboard 0.8 m -> 850 m3 usable capacity)
    assert tools.propose_water_pond(
        w, x=280, y=140, width=25, length=20, kind="contact_pond", depth_m=2.5,
    )["ok"]
    assert tools.confirm_build(w)["ok"]


def test_v42_pond_overflow_tracks_volume_emits_cause_effect_alert_and_closes_balance():
    """Overflowing pond must record overflow_m3, trigger cause-and-effect Advisor + crit node, and conserve water."""
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    _build_pit_and_small_pond(w)
    assert tools.set_climate(w, rainfall_mm_day=80.0, evaporation_mm_day=1.0)["ok"]
    assert tools.trigger_storm_event(w, depth_mm=150.0, duration_hours=12.0)["ok"]

    w.advance(36 * 3600.0)

    pond = w.layout.water_ponds[1]
    assert pond.overflow_m3 > 100.0
    assert pond.last_overflow_m3_day > 10.0

    # Strict water balance closure
    wb = w.sim.water_balance()
    assert abs(wb["water_balance_error_m3"]) < 1e-4

    # Snapshot layout exposes capacity_m3 + overflow_m3 + last_overflow_m3_day
    pdict = pond.to_dict(1)
    assert pdict["capacity_m3"] == pytest.approx(pond.usable_capacity_m3, abs=0.2)
    assert pdict["overflow_m3"] == pytest.approx(pond.overflow_m3, abs=0.2)
    assert pdict["last_overflow_m3_day"] == pytest.approx(pond.last_overflow_m3_day, abs=0.2)

    # Cause -> Effect -> Fix Advisor alert
    alerts = w.sim.feedback_alerts()
    ov_alerts = [a for a in alerts if a["id"] == "pond_overflow_1"]
    assert len(ov_alerts) == 1
    a = ov_alerts[0]
    assert a["severity"] in ("halt", "throttle")
    assert "Contact Water Pond 1" in a["source"]
    assert "overflowing" in a["cause"].lower()
    assert "evap" in a["cause"].lower()
    assert "Diversion Channel" in a["fix"]
    assert "1.35x" in a["fix"]

    # Water Network Diagram marks overflowing pond as 'crit'
    wn = w.sim.water_network_state()
    pnodes = [n for n in wn["nodes"] if n["id"] == "pond:1"]
    assert len(pnodes) == 1
    assert pnodes[0]["status"] == "crit"
    assert pnodes[0]["overflow_m3"] > 100.0
    assert pnodes[0]["last_overflow_m3_day"] > 10.0

    # Engineering Tutor names the overflowing pond & 1.35x evap factor
    tut = tools.engineering_tutor(w, topic="overflow")
    assert tut["ok"] is True
    msg = tut["message"]
    assert "Contact Water Pond 1" in msg
    assert "overflowed" in msg
    assert "1.35x" in msg


def test_v42_pond_high_level_warning_before_overflow():
    """Pond filled to 90% without overflowing must emit pond_high_1 warning (not overflow)."""
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    _build_pit_and_small_pond(w)
    pond = w.layout.water_ponds[1]
    pond.volume_m3 = 0.90 * pond.usable_capacity_m3

    alerts = w.sim.feedback_alerts()
    ids = {a["id"] for a in alerts}
    assert "pond_high_1" in ids
    assert "pond_overflow_1" not in ids
    hi = next(a for a in alerts if a["id"] == "pond_high_1")
    assert hi["severity"] == "throttle"
    assert "90%" in hi["cause"]


def test_v42_pond_overflow_save_load_and_restart_parity(tmp_path):
    """overflow_m3 and last_overflow_m3_day must survive Save/Load and reset cleanly on Restart Sim."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    _build_pit_and_small_pond(w)
    assert tools.set_climate(w, rainfall_mm_day=80.0, evaporation_mm_day=1.0)["ok"]
    w.advance(3 * 86400.0)

    pond = w.layout.water_ponds[1]
    ov_before = pond.overflow_m3
    rate_before = pond.last_overflow_m3_day
    assert ov_before > 50.0
    assert rate_before > 5.0

    # Save & Load round-trip
    save_project(w, "v42_pond_ov", saves_dir=tmp_path)
    w2 = World(cfg)
    load_project(w2, "v42_pond_ov", saves_dir=tmp_path)
    p2 = w2.layout.water_ponds[1]
    assert p2.overflow_m3 == pytest.approx(ov_before, abs=1e-6)
    assert p2.last_overflow_m3_day == pytest.approx(rate_before, abs=1e-6)
    assert abs(w2.sim.water_balance()["water_balance_error_m3"]) < 1e-4

    # Day-1 Restart zeroes overflow telemetry cleanly
    assert tools.restart_simulation(w2)["ok"]
    p3 = w2.layout.water_ponds[1]
    assert p3.overflow_m3 == pytest.approx(0.0)
    assert p3.last_overflow_m3_day == pytest.approx(0.0)
    assert all(a["id"] != "pond_overflow_1" for a in w2.sim.feedback_alerts())
