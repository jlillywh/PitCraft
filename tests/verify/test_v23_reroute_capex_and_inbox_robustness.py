"""Stage V23 — Road/Pipe Rerouting CAPEX & Route-Sync, Route Profile Edge Cases & Dev Inbox Robustness.

Verifies:
1. Haul-road rerouting (both staged Blueprint and immediate `staged_blueprint=False`) updates
   `sim.route` to the new polyline immediately on completion and charges exact `delta_len * rate`
   CAPEX with ZERO 2x double-counting in `earthworks_capex_usd`.
2. Water-pipe rerouting rejects out-of-bounds, NaN/Inf, and malformed waypoints cleanly and
   charges exact `delta_len * rate` CAPEX with ZERO double-counting.
3. `Route.travel_profile()` handles degenerate zero-length polylines and satisfies exact
   uphill/downhill reversal invariants (`elev_gain(fwd) - elev_gain(rev) == z_end - z_start`,
   symmetric `max_grade_pct`, `t_uphill > t_downhill > t_flat`).
4. `mine/inbox.py` handles empty-message rejection, category sanitization, sequential IDs,
   partial `mark_all_read(up_to_id=...)`, and corrupt JSONL line resilience in isolated storage.
"""
from __future__ import annotations

import math

import numpy as np
import pytest

from mine import inbox, tools
from mine.config import load_config, merged
from mine.plant import estimate_road_capex_usd, estimate_water_pipe_capex_usd
from mine.route import Route
from mine.terrain import Terrain
from mine.world import World


def test_v23_haul_road_reroute_updates_active_route_and_zero_capex_double_count():
    """Rerouting a haul road (staged & immediate) must update sim.route and avoid CAPEX double-counting."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.propose_pit(w, x=120.0, y=150.0, width=70.0, length=60.0, depth=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=320.0, y=150.0, width=80.0, length=70.0, lift_height=10.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, points=[[195.0, 180.0], [315.0, 180.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=1)["ok"]

    # Reject malformed / NaN / out-of-bounds waypoints cleanly
    assert tools.reroute_haul_road(w, road_id=1, points=[[195.0]])["ok"] is False
    assert tools.reroute_haul_road(w, road_id=1, points=[[float("nan"), 180.0], [315.0, 180.0]])["ok"] is False
    assert tools.reroute_haul_road(w, road_id=1, points=[[-10.0, 180.0], [315.0, 180.0]])["ok"] is False

    old_len = w.sim.route.length
    capex_before = w.sim.economics()["capex_usd"]

    # 1. Staged Blueprint reroute to a longer dogleg (+~45 m)
    dogleg = [[195.0, 180.0], [255.0, 240.0], [315.0, 180.0]]
    new_len = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(dogleg, dogleg[1:]))
    exp_delta = estimate_road_capex_usd(cfg, max(0.0, new_len - old_len))

    rr = tools.reroute_haul_road(w, road_id=1, points=dogleg, staged_blueprint=True)
    assert rr["ok"] and rr["staged"] is True
    assert tools.approve_blueprint(w, start_sim=False)["ok"]
    w.advance(24 * 3600.0)

    # Active sim.route MUST now match the new dogleg length (not stuck on old 120 m straight line!)
    assert w.sim.route.length == pytest.approx(new_len, abs=1.0)
    capex_after = w.sim.economics()["capex_usd"]
    assert (capex_after - capex_before) == pytest.approx(exp_delta, abs=5.0)

    # 2. Immediate reroute (staged_blueprint=False) to an even longer dogleg -> exact single CAPEX delta
    capex_before2 = w.sim.economics()["capex_usd"]
    dogleg2 = [[195.0, 180.0], [255.0, 280.0], [315.0, 180.0]]
    new_len2 = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(dogleg2, dogleg2[1:]))
    exp_delta2 = estimate_road_capex_usd(cfg, max(0.0, new_len2 - new_len))
    rr2 = tools.reroute_haul_road(w, road_id=1, points=dogleg2, staged_blueprint=False)
    assert rr2["ok"] and rr2["staged"] is False
    assert w.sim.route.length == pytest.approx(new_len2, abs=1.0)
    assert (w.sim.economics()["capex_usd"] - capex_before2) == pytest.approx(exp_delta2, abs=5.0)


def test_v23_water_pipe_reroute_bounds_validation_and_zero_capex_double_count():
    """Water-pipe rerouting must validate bounds/NaN and never double-count CAPEX."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.propose_pit(w, x=150.0, y=150.0, width=70.0, length=60.0, depth=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_water_pond(w, x=240.0, y=60.0, width=40.0, length=40.0, kind="contact_pond")["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_water_pipe(w, points=[[185.0, 150.0], [250.0, 100.0]])["ok"]
    assert tools.confirm_build(w)["ok"]

    # Reject invalid / out-of-bounds / NaN waypoints cleanly
    assert tools.reroute_water_pipe(w, pipe_id=1, points=[[-20.0, 150.0], [250.0, 100.0]])["ok"] is False
    assert tools.reroute_water_pipe(w, pipe_id=1, points=[[185.0, 999.0], [250.0, 100.0]])["ok"] is False
    assert tools.reroute_water_pipe(w, pipe_id=1, points=[[float("inf"), 150.0], [250.0, 100.0]])["ok"] is False
    assert tools.reroute_water_pipe(w, pipe_id=1, points=[[185.0]])["ok"] is False

    old_len = float(w.layout.water_pipes[1]["length_m"])
    capex_before = w.sim.economics()["capex_usd"]
    new_pts = [[185.0, 150.0], [185.0, 75.0], [250.0, 100.0]]
    new_len = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(new_pts, new_pts[1:]))
    exp_delta = estimate_water_pipe_capex_usd(cfg, max(0.0, round(new_len, 1) - old_len))

    rp = tools.reroute_water_pipe(w, pipe_id=1, points=new_pts, staged_blueprint=True)
    assert rp["ok"] and rp["staged"] is True
    assert tools.approve_blueprint(w, start_sim=False)["ok"]
    w.advance(24 * 3600.0)

    assert float(w.layout.water_pipes[1]["length_m"]) == pytest.approx(new_len, abs=0.2)
    assert (w.sim.economics()["capex_usd"] - capex_before) == pytest.approx(exp_delta, abs=5.0)


def test_v23_route_travel_profile_edge_cases_and_reversal_invariants():
    """Route.travel_profile must handle zero-length routes and preserve uphill/downhill physics invariants."""
    t_flat = Terrain(200.0, 200.0, 1.0, 100.0)
    r_zero = Route([[50.0, 50.0], [50.0, 50.0]])
    p_zero = r_zero.travel_profile(t_flat, v_base=10.0)
    assert p_zero["travel_time_s"] == 0.0 and p_zero["grade_penalty_pct"] == 0.0

    # Linear +8% eastward ramp with a slight north bend
    xs = np.arange(200, dtype=np.float64) + 0.5
    t_ramp = Terrain(200.0, 200.0, 1.0, 100.0)
    t_ramp.heights = np.tile(100.0 + 0.08 * xs, (200, 1))
    t_ramp.original = t_ramp.heights.copy()

    r = Route([[20.0, 60.0], [100.0, 100.0], [180.0, 140.0]])
    p_up = r.travel_profile(t_ramp, v_base=10.0, k_up=10.0, k_dn=4.0, reverse=False)
    p_dn = r.travel_profile(t_ramp, v_base=10.0, k_up=10.0, k_dn=4.0, reverse=True)

    z0 = float(t_ramp.height_at(20.0, 60.0))
    z1 = float(t_ramp.height_at(180.0, 140.0))
    assert (p_up["elev_gain_m"] - p_dn["elev_gain_m"]) == pytest.approx(z1 - z0, abs=0.1)
    assert p_up["max_grade_pct"] == pytest.approx(p_dn["max_grade_pct"], abs=0.05)
    assert p_up["travel_time_s"] > p_dn["travel_time_s"] > p_up["flat_time_s"]


def test_v23_dev_inbox_persistence_partial_ack_and_corrupt_jsonl_resilience(tmp_path):
    """Dev inbox must reject empty messages, sanitize categories, ack partially, and survive corrupt lines."""
    p = tmp_path / "dev_inbox.jsonl"
    with pytest.raises(ValueError):
        inbox.append_message("   ", inbox_path=p)

    m1 = inbox.append_message("First note", category="unknown_cat", clicks=[[10.0, 20.0]], inbox_path=p)
    m2 = inbox.append_message("Second bug", category="bug_report", inbox_path=p)
    assert m1["id"] == 1 and m1["category"] == "note"
    assert m2["id"] == 2 and m2["category"] == "bug_report"

    # Inject a corrupted JSON line and a non-dict JSON line
    with p.open("a", encoding="utf-8") as f:
        f.write("{broken json\n[1, 2, 3]\n")

    all_msgs = inbox.list_messages(inbox_path=p)
    assert [m["id"] for m in all_msgs] == [1, 2]

    changed = inbox.mark_all_read(up_to_id=1, inbox_path=p)
    assert changed == 1
    unread = inbox.list_messages(unread_only=True, inbox_path=p)
    assert [m["id"] for m in unread] == [2]
