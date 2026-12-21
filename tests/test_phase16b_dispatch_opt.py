"""Tests for Phase 16b: Queue-Aware Dynamic Truck Dispatch vs Fixed Assignment."""
from __future__ import annotations

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.world import World


def _run_24h(mode: str) -> dict:
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="gold_heap_leach")["ok"]
    assert tools.set_dispatch_mode(w, mode=mode)["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(24 * 3600)
    return w.sim.stats()


def test_queue_aware_dispatch_outperforms_fixed_with_exact_mass_closure():
    st_fixed = _run_24h("fixed")
    st_qa = _run_24h("queue_aware")

    assert st_fixed["dispatch_mode"] == "fixed"
    assert st_qa["dispatch_mode"] == "queue_aware"
    assert st_qa["tonnes_dug"] > st_fixed["tonnes_dug"]
    assert st_qa["mass_balance_error_t"] == pytest.approx(0.0, abs=1e-5)
    assert st_qa["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)
    assert st_qa["dispatch_comparison"]["estimated_gain_pct"] > 0.0

    # Invalid mode rejected cleanly
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert tools.set_dispatch_mode(w, mode="teleport")["ok"] is False
