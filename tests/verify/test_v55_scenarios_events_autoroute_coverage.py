"""Stage V55: Deep behavioral test coverage for mine/scenarios.py, mine/events.py, and mine/autoroute.py."""
from __future__ import annotations

import numpy as np
import pytest

from mine.autoroute import (
    _douglas_peucker,
    _point_in_rect,
    evaluate_road_profile,
    plan_auto_haul_roads,
    route_between_portals,
)
from mine.config import load_config
from mine.events import DAY_S, EVENT_KINDS, HOUR_S, EventEngine, NewsEvent, _commodity_label
from mine.layout import MineLayout
from mine.scenarios import STARTER_SCENARIOS, load_starter_scenario
from mine.terrain import Terrain
from mine import tools
from mine.world import World


# ---------------------------------------------------------------------------
# 1. mine/scenarios.py
# ---------------------------------------------------------------------------

def test_v55_unknown_starter_scenario_rejected():
    w = World()
    res = load_starter_scenario(w, "platinum_mars_base")
    assert res["ok"] is False
    for sid in STARTER_SCENARIOS:
        assert sid in res["message"]


@pytest.mark.parametrize("sid,exp_dep,exp_route,exp_dumps,exp_tsfs", [
    ("gold_heap_leach", "gold", "heap_leach", 3, 0),
    ("copper_flotation", "copper", "flotation", 4, 1),
    ("iron_beneficiation", "iron", "beneficiation", 3, 1),
])
def test_v55_starter_scenarios_build_connect_and_simulate_cleanly(sid, exp_dep, exp_route, exp_dumps, exp_tsfs):
    w = World()
    res = load_starter_scenario(w, sid)
    assert res["ok"] is True
    assert res["scenario_id"] == sid
    assert res["reset"] is True

    with w.lock:
        assert w.cfg["geology"]["deposit"] == exp_dep
        assert w.sim.active_scenario == sid
        assert w.sim.auto_blast is True
        assert w.running is False
        assert len(w.layout.pits) == 1
        assert len(w.layout.dumps) == exp_dumps
        assert len(w.layout.plants) == 1
        assert w.layout.plants[1].route == exp_route
        assert len(w.layout.tsfs) == exp_tsfs
        assert len(w.layout.drillholes) >= 4
        # Every dump/stockpile/topsoil/PAF pad must have a valid haul route from Pit 1
        for did in w.layout.dumps:
            assert w.layout.route_between(1, did) is not None, f"{sid}: missing route Pit 1 -> Dump {did}"
        s0 = w.sim.stats()
        assert s0["cash_balance_usd"] > 0.0
        assert abs(s0["mass_balance_error_t"]) < 1e-6
        assert abs(s0["water_balance_error_m3"]) < 1e-6

    # Pre-strip and run +1 day: must mine, mill, pour metal, and keep exact balances
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"] is True
    assert tools.strip_overburden(w, pit_id=1)["ok"] is True
    with w.lock:
        w.sim.run_for(86400.0)
        s1 = w.sim.stats()
        assert s1["tonnes_dug"] > 5000.0
        assert abs(s1["mass_balance_error_t"]) < 1e-4
        assert abs(s1["water_balance_error_m3"]) < 1e-3
        assert abs(s1["gold_balance_error_g"]) < 1e-3


def test_v55_switching_starter_scenarios_resets_prior_state():
    w = World()
    assert load_starter_scenario(w, "copper_flotation")["ok"] is True
    assert len(w.layout.tsfs) == 1
    assert len(w.layout.dumps) == 4
    # Switching to gold_heap_leach must cleanly purge the TSF and PAF dump
    assert load_starter_scenario(w, "gold_heap_leach")["ok"] is True
    assert len(w.layout.tsfs) == 0
    assert len(w.layout.dumps) == 3
    assert w.cfg["geology"]["deposit"] == "gold"


# ---------------------------------------------------------------------------
# 2. mine/events.py
# ---------------------------------------------------------------------------

def test_v55_commodity_label_and_make_event_all_kinds():
    assert _commodity_label("gold") == ("Gold", "Au")
    assert _commodity_label("copper") == ("Copper", "Cu")
    assert _commodity_label("iron") == ("Iron Ore", "Fe")
    assert _commodity_label("gold_copper") == ("Gold-Copper", "Au/Cu")
    assert _commodity_label("unknown") == ("Gold", "Au")

    eng = EventEngine(seed=101, deposit="copper")
    for kind in EVENT_KINDS:
        ev = eng.make_event(kind, now_s=10.0 * DAY_S)
        assert ev.kind == kind
        assert ev.end_s > ev.start_s
        assert ev.option_a.get("label") and ev.option_b.get("label")
        assert ev.is_active(10.0 * DAY_S) is True
        assert ev.is_active(ev.end_s) is False

    with pytest.raises(ValueError, match="Unknown event kind"):
        eng.make_event("meteor_strike", now_s=0.0)


def test_v55_event_engine_deck_cycle_determinism_and_history_cap():
    e1 = EventEngine(seed=77, deposit="gold")
    e2 = EventEngine(seed=77, deposit="gold")
    seq1 = [e1.trigger(i * DAY_S).kind for i in range(10)]
    seq2 = [e2.trigger(i * DAY_S).kind for i in range(10)]
    assert seq1 == seq2
    # Each 5-event deck draw contains every EVENT_KIND exactly once
    assert set(seq1[:5]) == set(EVENT_KINDS)
    assert set(seq1[5:10]) == set(EVENT_KINDS)

    # Triggering 30 events caps history cleanly at 25
    for i in range(10, 35):
        e1.trigger(i * DAY_S)
    assert len(e1.events) == 25
    assert e1.events[-1].id == 35


def test_v55_event_engine_pacing_guards_and_multiplier_bounds():
    eng = EventEngine(seed=42, deposit="gold", enabled=True)
    # Disabled or not operating -> never triggers
    assert eng.maybe_trigger(20.0 * DAY_S, mine_operating=False) is None
    eng.enabled = False
    assert eng.maybe_trigger(20.0 * DAY_S, mine_operating=True) is None
    eng.enabled = True

    # Before early-game runway -> never triggers
    assert eng.maybe_trigger(2.0 * DAY_S, mine_operating=True) is None

    # Once past runway -> triggers first event
    ev1 = eng.maybe_trigger(10.0 * DAY_S, mine_operating=True)
    assert ev1 is not None
    assert eng.pending_event_id == ev1.id

    # Pending unanswered popup blocks new triggers
    assert eng.maybe_trigger(30.0 * DAY_S, mine_operating=True) is None

    # Resolve popup, but while ev1 is still active -> blocked
    eng.pending_event_id = None
    assert eng.maybe_trigger(ev1.start_s + 1.0 * HOUR_S, mine_operating=True) is None

    # Within 2.0 day post-event cooldown -> blocked even if next_schedule_s is forced low
    eng._next_schedule_s = ev1.end_s
    assert eng.maybe_trigger(ev1.end_s + 1.0 * DAY_S, mine_operating=True) is None

    # After 2.0 day cooldown + schedule -> triggers next event
    ev2 = eng.maybe_trigger(ev1.end_s + 2.5 * DAY_S, mine_operating=True)
    assert ev2 is not None and ev2.id == ev1.id + 1

    # Stacked breakdowns clamp availability_mult floor at 0.50
    e_stack = EventEngine(seed=9)
    now = 5.0 * DAY_S
    for _ in range(4):
        e_stack.trigger(now, kind="truck_breakdown")
    assert e_stack.availability_mult(now + 10.0) == pytest.approx(0.50)
    assert e_stack.availability_mult(now + 13.0 * HOUR_S) == pytest.approx(1.0)


def test_v55_event_engine_snapshot_and_roundtrip_serialization():
    cfg = load_config()
    eng = EventEngine(seed=55, deposit="gold_copper")
    ev = eng.trigger(6.0 * DAY_S, kind="metal_rally")
    ev.plant_rate_mult = 1.15
    ev.plant_wear_usd_t = 0.80

    snap = eng.snapshot(6.0 * DAY_S + 100.0, cfg)
    assert snap["price_mult"] == pytest.approx(1.18, abs=1e-3)
    assert snap["plant_rate_mult"] == pytest.approx(1.15, abs=1e-3)
    assert snap["spot_prices"]["gold_usd_oz"] == round(cfg["economics"]["gold_price_usd_oz"] * 1.18, 0)
    assert snap["pending_event"]["id"] == ev.id
    assert len(snap["active_events"]) == 1

    # Serialization round-trip preserves events, deck, next_id, and pending id
    raw = eng.to_dict()
    raw["deck"].append("invalid_bogus_kind")
    restored = EventEngine.from_dict(raw)
    assert restored.seed == 55
    assert restored.deposit == "gold_copper"
    assert restored.pending_event_id == ev.id
    assert "invalid_bogus_kind" not in restored._deck
    assert restored.plant_wear_usd_t(6.0 * DAY_S + 100.0) == pytest.approx(0.80)

    # None payload cleanly returns default engine
    fallback = EventEngine.from_dict(None, seed=12, deposit="iron")
    assert fallback.seed == 12 and fallback.deposit == "iron" and fallback.events == []


# ---------------------------------------------------------------------------
# 3. mine/autoroute.py
# ---------------------------------------------------------------------------

def test_v55_evaluate_road_profile_and_douglas_peucker():
    t = Terrain(100.0, 100.0, 1.0, 100.0)
    assert evaluate_road_profile(t, []) == {"length_m": 0.0, "max_grade_pct": 0.0, "avg_grade_pct": 0.0}
    assert evaluate_road_profile(t, [[10.0, 10.0]]) == {"length_m": 0.0, "max_grade_pct": 0.0, "avg_grade_pct": 0.0}

    # Linear 8% ramp eastward along x
    for i in range(t.nx):
        t.heights[:, i] = 100.0 + 0.08 * (i + 0.5)
    prof = evaluate_road_profile(t, [[10.0, 50.0], [60.0, 50.0]])
    assert prof["length_m"] == pytest.approx(50.0, abs=0.2)
    assert prof["max_grade_pct"] == pytest.approx(8.0, abs=0.5)
    assert prof["avg_grade_pct"] == pytest.approx(8.0, abs=0.5)

    # Douglas-Peucker simplifies collinear points cleanly
    simp = _douglas_peucker([(0.0, 0.0), (10.0, 0.1), (20.0, 0.0), (30.0, 15.0)], tol=1.0)
    assert simp[0] == (0.0, 0.0) and simp[-1] == (30.0, 15.0)
    assert len(simp) == 3


def test_v55_route_between_portals_detours_obstacles_and_unreachable_returns_none():
    t = Terrain(200.0, 160.0, 1.0, 100.0)
    obstacle = (80.0, 40.0, 40.0, 80.0)
    pts = route_between_portals(t, (40.0, 80.0), (160.0, 80.0), [obstacle], max_grade=0.10)
    assert pts is not None and len(pts) >= 3
    # No waypoint or segment midpoint may enter the obstacle footprint
    for x, y in pts:
        assert not _point_in_rect(x, y, obstacle, margin=0.0)
    for (ax, ay), (bx, by) in zip(pts[:-1], pts[1:]):
        assert not _point_in_rect(0.5 * (ax + bx), 0.5 * (ay + by), obstacle, margin=0.0)

    # Completely walled-off destination returns None cleanly
    wall = (90.0, 0.0, 20.0, 160.0)
    assert route_between_portals(t, (40.0, 80.0), (160.0, 80.0), [wall]) is None


def test_v55_route_between_portals_contours_around_steep_cliff():
    t = Terrain(240.0, 200.0, 1.0, 100.0)
    xs = (np.arange(t.nx) + 0.5)
    ys = (np.arange(t.ny) + 0.5)
    yy, xx = np.meshgrid(ys, xs, indexing="ij")
    # Tall steep central hill directly between (30, 100) and (210, 100) (>35% straight-line slope)
    t.heights = 100.0 + 30.0 * np.exp(-(((xx - 120.0) / 28.0) ** 2 + ((yy - 100.0) / 28.0) ** 2))

    straight = evaluate_road_profile(t, [[30.0, 100.0], [210.0, 100.0]])
    assert straight["max_grade_pct"] > 30.0

    pts = route_between_portals(t, (30.0, 100.0), (210.0, 100.0), [], max_grade=0.10)
    assert pts is not None
    prof = evaluate_road_profile(t, pts)
    assert prof["max_grade_pct"] <= 11.0
    assert prof["length_m"] > 180.0  # Contoured around the steep mound


def test_v55_plan_auto_haul_roads_empty_scoping_and_trunk_sharing():
    w = World()
    # Empty layout -> []
    assert plan_auto_haul_roads(w.sim.terrain, w.layout, w.cfg) == []

    # Build Pit 1 + Topsoil 1 + Waste Dump 2 + Ore Stockpile 3
    for fn, kw in [
        (tools.propose_pit, dict(x=120.0, y=130.0, width=70.0, length=60.0, depth=15.0)),
        (tools.propose_topsoil_stockpile, dict(x=30.0, y=130.0, width=55.0, length=50.0, lift_height=5.0)),
        (tools.propose_dump, dict(x=270.0, y=200.0, width=75.0, length=65.0, lift_height=10.0)),
        (tools.propose_stockpile, dict(x=270.0, y=70.0, width=70.0, length=65.0, lift_height=10.0)),
    ]:
        assert fn(w, **kw)["ok"] is True
        assert tools.confirm_build(w)["ok"] is True

    # Scoped to a single dump_id
    only_waste = plan_auto_haul_roads(w.sim.terrain, w.layout, w.cfg, pit_id=1, dump_ids=[2])
    assert len(only_waste) == 1 and only_waste[0]["dump_id"] == 2

    # Full plan connects all 3 dumps, non-topsoil ordered before topsoil
    all_plans = plan_auto_haul_roads(w.sim.terrain, w.layout, w.cfg)
    assert len(all_plans) == 3
    assert [p["dump_id"] for p in all_plans][-1] == 1  # topsoil planned last

    # Add planned roads into layout; subsequent call returns [] (already connected)
    for p in all_plans:
        assert tools.propose_haul_road(w, points=p["points"])["ok"] is True
        assert tools.confirm_build(w)["ok"] is True
    assert plan_auto_haul_roads(w.sim.terrain, w.layout, w.cfg) == []
    for did in (1, 2, 3):
        assert w.layout.route_between(1, did) is not None
