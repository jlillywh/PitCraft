"""Stage V74: Multi-Bench Pit Pushback Spiral Ramp Re-Tie & Zero-Overlap Verification."""
from __future__ import annotations

import math

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.traffic import check_vehicle_overlaps
from mine.world import World


@pytest.mark.parametrize("direction", ["north", "south", "west"])
def test_v74_lateral_pushback_reties_spiral_ramp_cleanly_with_zero_overlaps(direction: str):
    cfg = merged(load_config(), {"scenario": {"start": "bare"}, "economics": {"investor_budget_usd": 50_000_000.0}})
    w = World(cfg)
    assert tools.set_news_events(w, enabled=False)["ok"]

    def _build(fn, **kwargs):
        r1 = fn(w, **kwargs)
        assert r1["ok"], f"{fn.__name__} failed: {r1}"
        r2 = tools.confirm_build(w)
        assert r2["ok"], f"confirm failed: {r2}"

    _build(tools.propose_pit, x=140, y=150, width=90, length=80, depth=20, batter_angle_deg=70, berm_width_m=4)
    _build(tools.propose_dump, x=320, y=150, width=100, length=90, lift_height=8)
    _build(tools.propose_haul_road, points=[[235, 190], [315, 190]])
    assert tools.assign_excavator(w, pit_id=1, dump_id=1)["ok"]
    assert tools.set_fleet(w, count=5)["ok"]
    assert tools.set_auto_blast(w, on=True)["ok"]

    # Excavate down into Bench 2 (10 m deep)
    w.sim.run_for(48 * 3600)
    pit = w.layout.pits[1]
    wr_before = w.sim.build_pit_wall_ramp(pit, 1)
    assert wr_before is not None and wr_before["drop_m"] >= 4.5

    # Execute lateral pushback and verify spiral ramp re-ties cleanly inside new pit rect
    res = pit.pushback_lateral(direction, 15.0, start_xy=w.layout.loading_points[1])
    assert res["delta_volume_m3"] > 0.0
    wr_after = w.sim.build_pit_wall_ramp(pit, 1)
    assert wr_after is not None
    px, py, pw, pl = pit.rect
    wall_pts = wr_after["points"][1 : wr_after["foot_index"] + 1]
    for x, y, _ in wall_pts:
        assert px <= x <= px + pw
        assert py <= y <= py + pl
    for a, b in zip(wall_pts, wall_pts[1:]):
        horiz = math.hypot(b[0] - a[0], b[1] - a[1])
        if horiz > 0.5:
            assert (a[2] - b[2]) / horiz <= wr_after["grade"] + 0.015

    # Run another 12 h and confirm zero overlaps & exact mass/volume balance
    for _ in range(12):
        w.sim.run_for(3600)
        ex_p = w.sim.excavator_poses()
        tr_p = w.sim.truck_poses(excavator_poses=ex_p)
        assert check_vehicle_overlaps(tr_p, ex_p) == []

    mb = w.sim.mass_balance()
    assert abs(mb["error_t"]) < 1e-4
    assert abs(mb["pit_volume_error_m3"]) < 1e-2
