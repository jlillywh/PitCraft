"""Stage V48 — Blueprint Closure-Bond Honesty & Pre-Build Rehab / Plant-Expansion Guards.

Verifies:
1. In 2D Blueprint Mode (unapproved `planned` facilities), `lifecycle_economics()` reports
   `$0` closure bond and `0 m2` disturbed area on untouched ground (never charging a closure
   bond before facilities are built), and `cashflow_history` leaves `tsf_fb_m` as `None`.
2. Attempting to `rehabilitate_dump` or `buy_upgrade(kind="plant_expansion")` on unbuilt
   Blueprint facilities fails cleanly (`ok=False`) with plain-English Blueprint guidance.
3. After Blueprint approval and construction complete, closure bond reflects actual built
   disturbed area, `tsf_fb_m` records true TSF freeboard, and both `rehabilitate_dump` and
   `buy_upgrade(kind="plant_expansion")` execute cleanly.
"""
from __future__ import annotations

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.world import World


def test_v48_unbuilt_blueprint_has_zero_closure_bond_and_blocks_rehab_and_plant_expand():
    """Unapproved Blueprint facilities must incur $0 closure bond and block rehab/plant expansion."""
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    assert tools.set_blueprint_mode(w, enabled=True)["ok"]
    for fn, kwargs in [
        (tools.propose_pit, dict(x=155, y=150, width=85, length=75, depth=15, batter_angle_deg=70, berm_width_m=4)),
        (tools.propose_dump, dict(x=325, y=245, width=95, length=85, lift_height=10)),
        (tools.propose_plant, dict(x=195, y=285, width=70, length=45, route="cil", throughput_tpd=3000, recovery=0.92)),
        (tools.propose_tsf, dict(x=45, y=260, width=105, length=90, dam_height_m=15)),
    ]:
        assert fn(w, **kwargs)["ok"]
        assert tools.confirm_build(w)["ok"]

    # Untouched ground before approval -> $0 closure bond, $0 CAPEX, None tsf_fb_m
    w.sim.record_cashflow_point(force=True)
    st = w.sim.stats()
    assert st["closure_bond_usd"] == pytest.approx(0.0, abs=1e-6)
    assert st["capex_usd"] == pytest.approx(0.0, abs=1e-6)
    assert w.sim.cashflow_history[-1]["tsf_fb_m"] is None

    # Pre-build rehab and plant expansion fail cleanly
    r_reh = tools.rehabilitate_dump(w, dump_id=1, fraction=0.5)
    assert r_reh["ok"] is False
    assert "blueprint" in r_reh["message"].lower()

    r_exp = tools.buy_upgrade(w, kind="plant_expansion", add_tpd=2000.0, plant_id=1)
    assert r_exp["ok"] is False
    assert "blueprint" in r_exp["message"].lower()
    assert w.layout.plants[1].throughput_tpd == pytest.approx(3000.0)

    # Approve & complete construction -> closure bond, tsf_fb_m, rehab, and plant expansion unlock!
    assert tools.approve_blueprint(w, start_sim=False)["ok"]
    tot_s = (w.sim.blueprint.snapshot()["total_hours"] + 4.0) * 3600.0
    w.advance(tot_s)
    w.sim.record_cashflow_point(force=True)

    st_built = w.sim.stats()
    assert st_built["closure_bond_usd"] > 50_000.0
    assert w.sim.cashflow_history[-1]["tsf_fb_m"] is not None

    r_reh_ok = tools.rehabilitate_dump(w, dump_id=1, fraction=0.5)
    assert r_reh_ok["ok"] is True
    assert w.layout.dumps[1].rehab_frac == pytest.approx(0.5)

    r_exp_ok = tools.buy_upgrade(w, kind="plant_expansion", add_tpd=2000.0, plant_id=1)
    assert r_exp_ok["ok"] is True
    assert w.layout.plants[1].throughput_tpd == pytest.approx(5000.0)
