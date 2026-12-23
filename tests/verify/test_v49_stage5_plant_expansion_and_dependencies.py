"""Stage V49 — Stage 5 Blueprint Plant Mill Expansion, Target-Facility Dependencies & Plant Inspector Parity.

Verifies:
1. `draft_blueprint_expansion(kind="plant_expansion", target_id=1, add_tpd=2000)` stages a
   Stage 5 expansion without changing throughput before approval; after `approve_blueprint()`,
   CAPEX burns progressively with ZERO 2x double-count upon completion (`repriced_in_layout`),
   and throughput increases cleanly from 3,000 -> 5,000 t/day at 100%.
2. Stage 5 expansions drafted in Blueprint Mode BEFORE their target facility is built (e.g.,
   `tsf_raise` or `plant_expansion`) depend on that target facility's Stage 4 task so they
   NEVER start raising/expanding an unbuilt facility.
3. `set_plant_rate(world, throughput_tpd=..., plant_id=...)` updates a single plant cleanly
   on multi-plant sites without throwing `TypeError`.
4. Plant Inspector in `web/static/web/js/app.js` no longer calls the broken `plant_expand`
   upgrade kind and instead uses `draft_blueprint_expansion` (`kind: 'plant_expansion'`).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.world import World


def test_v49_stage5_blueprint_plant_expansion_gate_progressive_capex_and_zero_double_count():
    """Blueprint plant_expansion must stay gated until approved, burn WIP CAPEX, and never double-count."""
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert tools.propose_plant(w, x=200, y=285, width=70, length=45, route="cil", throughput_tpd=3000, recovery=0.92)["ok"]
    assert tools.confirm_build(w)["ok"]

    capex_base = w.sim.economics()["capex_usd"]
    assert w.layout.plants[1].throughput_tpd == pytest.approx(3000.0)

    # Draft Stage 5 plant expansion (+2,000 t/d) without approving
    r_draft = tools.draft_blueprint_expansion(
        w, kind="plant_expansion", target_id=1, add_tpd=2000.0, approve_now=False,
    )
    assert r_draft["ok"], r_draft
    exp_capex = float(r_draft["preview"]["capex_usd"])
    assert exp_capex > 1_000_000.0

    # Advancing time BEFORE approval changes nothing (throughput & CAPEX unchanged)
    w.advance(24 * 3600.0)
    assert w.layout.plants[1].throughput_tpd == pytest.approx(3000.0)
    assert w.sim.economics()["capex_usd"] == pytest.approx(capex_base, abs=1.0)

    # Approve and advance halfway (10 h of 20 h build) -> progressive WIP CAPEX, throughput not yet jumped
    assert tools.approve_blueprint(w, start_sim=False)["ok"]
    w.advance(10 * 3600.0)
    assert w.layout.plants[1].throughput_tpd == pytest.approx(3000.0)
    capex_mid = w.sim.economics()["capex_usd"]
    assert capex_mid == pytest.approx(capex_base + 0.5 * exp_capex, abs=5000.0)

    # Complete remaining 12 h -> throughput increases to 5,000 t/d & total CAPEX == base + 1x exp_capex (no 2x!)
    w.advance(12 * 3600.0)
    assert w.layout.plants[1].throughput_tpd == pytest.approx(5000.0)
    assert w.sim.economics()["capex_usd"] == pytest.approx(capex_base + exp_capex, abs=1.0)
    assert w.sim.expansion_actions_count >= 1


def test_v49_stage5_expansion_waits_for_target_stage4_facility_build():
    """A Stage 5 TSF raise drafted during 2D Blueprint planning must wait until Stage 4 TSF finishes."""
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert tools.set_blueprint_mode(w, enabled=True)["ok"]
    assert tools.propose_tsf(w, x=45, y=260, width=100, length=90, dam_height_m=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.draft_blueprint_expansion(w, kind="tsf_raise", target_id=1, raise_m=3.0, approve_now=False)["ok"]
    assert tools.approve_blueprint(w, start_sim=False)["ok"]

    tsf_build = next(t for t in w.sim.blueprint.tasks if t.kind == "tsf")
    tsf_raise = next(t for t in w.sim.blueprint.tasks if t.kind == "tsf_raise")
    assert tsf_build.id in tsf_raise.depends_on

    # Advance through Stage 1 Early Works + halfway through Stage 4 TSF -> TSF raise must STILL be 0% planned!
    ew_s = sum(t.duration_s for t in w.sim.blueprint.tasks if t.stage == 1)
    w.advance(ew_s + 0.5 * tsf_build.duration_s)
    assert tsf_build.status == "building"
    assert tsf_raise.status == "planned"
    assert tsf_raise.elapsed_s == pytest.approx(0.0)
    assert w.layout.tsfs[1].dam_height_m == pytest.approx(15.0)

    # Finish TSF build + TSF raise -> dam rises cleanly to 18.0 m
    w.advance(0.5 * tsf_build.duration_s + tsf_raise.duration_s + 3600.0)
    assert tsf_build.status == "built"
    assert tsf_raise.status == "built"
    assert w.layout.tsfs[1].dam_height_m == pytest.approx(18.0)


def test_v49_set_plant_rate_accepts_plant_id_and_app_js_wires_blueprint_plant_expansion():
    """set_plant_rate(plant_id=...) must target one plant on multi-plant sites and app.js must use Blueprint expansion."""
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert tools.propose_plant(w, x=190, y=285, width=65, length=45, route="cil", throughput_tpd=3000)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_plant(w, x=280, y=285, width=65, length=45, route="heap_leach", throughput_tpd=4000)["ok"]
    assert tools.confirm_build(w)["ok"]

    r = tools.set_plant_rate(w, throughput_tpd=5500.0, plant_id=2)
    assert r["ok"], r
    assert w.layout.plants[1].throughput_tpd == pytest.approx(3000.0)
    assert w.layout.plants[2].throughput_tpd == pytest.approx(5500.0)

    app_js = Path("web/static/web/js/app.js").read_text(encoding="utf-8")
    assert "kind: 'plant_expand'" not in app_js
    assert "kind: 'plant_expansion'" in app_js
