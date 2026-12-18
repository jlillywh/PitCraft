"""Tests for Phase 2 Task 4: map click endpoints, click cap, and state/proposal exposure."""
import json

import django
import pytest

import mine.world as mw
from mine.config import load_config, merged
from mine.world import MAX_CLICKS, World


@pytest.fixture
def bare_client(monkeypatch):
    django.setup()
    from django.test import Client

    bare_cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    world = World(bare_cfg)
    monkeypatch.setattr(mw, "_world", world)
    return Client(enforce_csrf_checks=False), world


def test_click_endpoint_stores_and_exposes_in_state(bare_client):
    c, world = bare_client

    # Starts empty in full_state and tick
    assert c.get("/api/state").json()["clicks"] == []
    assert c.post("/api/tick", json.dumps({"real_dt": 0.0}), content_type="application/json").json()["clicks"] == []

    # Clicking appends [x, y] points
    r1 = c.post("/api/click", json.dumps({"x": 120.5, "y": 190.0}), content_type="application/json")
    assert r1.status_code == 200
    assert r1.json()["clicks"] == [[120.5, 190.0]]

    r2 = c.post("/api/click", json.dumps({"x": 250, "y": 210}), content_type="application/json")
    assert r2.status_code == 200
    assert r2.json()["clicks"] == [[120.5, 190.0], [250.0, 210.0]]
    assert world.clicks == [[120.5, 190.0], [250.0, 210.0]]

    # Both /api/state and /api/tick include clicks
    assert c.get("/api/state").json()["clicks"] == [[120.5, 190.0], [250.0, 210.0]]
    tick = c.post("/api/tick", json.dumps({"real_dt": 0.0}), content_type="application/json").json()
    assert tick["clicks"] == [[120.5, 190.0], [250.0, 210.0]]


def test_click_endpoint_caps_to_last_10_points(bare_client):
    c, world = bare_client

    for i in range(1, 16):
        r = c.post("/api/click", json.dumps({"x": i * 10, "y": i * 5}), content_type="application/json")
        assert r.status_code == 200

    expected = [[float(i * 10), float(i * 5)] for i in range(6, 16)]
    assert len(world.clicks) == MAX_CLICKS == 10
    assert world.clicks == expected
    assert c.get("/api/state").json()["clicks"] == expected


def test_clear_clicks_empties_points(bare_client):
    c, world = bare_client

    c.post("/api/click", json.dumps({"x": 100, "y": 100}), content_type="application/json")
    c.post("/api/click", json.dumps({"x": 200, "y": 200}), content_type="application/json")
    assert len(world.clicks) == 2

    r = c.post("/api/clicks/clear", json.dumps({}), content_type="application/json")
    assert r.status_code == 200
    assert r.json()["clicks"] == []
    assert world.clicks == []
    assert c.get("/api/state").json()["clicks"] == []
    assert c.post("/api/tick", json.dumps({"real_dt": 0.0}), content_type="application/json").json()["clicks"] == []


def test_click_endpoint_rejects_bad_input(bare_client):
    c, world = bare_client

    assert c.get("/api/click").status_code == 405
    assert c.get("/api/clicks/clear").status_code == 405

    for payload in ["not json", "{}", json.dumps({"x": 10}), json.dumps({"x": "bad", "y": 20}),
                    json.dumps({"x": True, "y": 20}), json.dumps({"x": float("nan"), "y": 10})]:
        r = c.post("/api/click", payload, content_type="application/json")
        assert r.status_code == 400
    assert world.clicks == []


def test_click_propose_confirm_cancel_via_http(bare_client):
    c, world = bare_client

    # Click a point and propose a pit via /api/command
    c.post("/api/click", json.dumps({"x": 120, "y": 190}), content_type="application/json")
    r = c.post("/api/command", json.dumps({"text": "pit here 100 80 20"}), content_type="application/json").json()
    assert "proposed pit" in r["reply"].lower()

    tick = c.post("/api/tick", json.dumps({"real_dt": 0.0}), content_type="application/json").json()
    assert tick["pending"]["type"] == "pit"
    assert tick["pending"]["rect"] == pytest.approx([70.0, 150.0, 100.0, 80.0])
    assert tick["clicks"] == [[120.0, 190.0]]

    # Confirm builds the pit and clears pending
    r = c.post("/api/command", json.dumps({"text": "confirm"}), content_type="application/json").json()
    assert "built pit 1" in r["reply"].lower()
    tick = c.post("/api/tick", json.dumps({"real_dt": 0.0}), content_type="application/json").json()
    assert tick["pending"] is None
    assert len(tick["layout"]["pits"]) == 1

    # Clear clicks, place two points outside the pit, propose a road, then cancel
    c.post("/api/clicks/clear", json.dumps({}), content_type="application/json")
    c.post("/api/click", json.dumps({"x": 175, "y": 190}), content_type="application/json")
    c.post("/api/click", json.dumps({"x": 320, "y": 190}), content_type="application/json")
    r = c.post("/api/command", json.dumps({"text": "road"}), content_type="application/json").json()
    assert "proposed haul road" in r["reply"].lower()
    tick = c.post("/api/tick", json.dumps({"real_dt": 0.0}), content_type="application/json").json()
    assert tick["pending"]["type"] == "road"
    assert tick["pending"]["points"] == [[175.0, 190.0], [320.0, 190.0]]

    r = c.post("/api/command", json.dumps({"text": "cancel"}), content_type="application/json").json()
    assert "cancelled" in r["reply"].lower()
    tick = c.post("/api/tick", json.dumps({"real_dt": 0.0}), content_type="application/json").json()
    assert tick["pending"] is None
    assert tick["layout"]["roads"] == []
