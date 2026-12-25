"""Stage V76: Visual blast-pattern drill rig & millisecond sequential detonation wave gate."""
from __future__ import annotations

from pathlib import Path
import pytest

from mine.config import load_config
from mine.world import World
from mine import tools


def test_v76_manual_strip_and_auto_blast_emit_echelon_millisecond_wave_patterns():
    w = World(load_config())
    assert tools.propose_pit(w, x=80.0, y=120.0, width=100.0, length=80.0, depth=20.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=280.0, y=120.0, width=90.0, length=80.0, lift_height=6.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, points=[[185.0, 160.0], [275.0, 160.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=1)["ok"]
    assert tools.set_auto_blast(w, on=False)["ok"]

    # 1. Manual production blast -> populates echelon pattern with 25 ms step delays
    vol1, kg1 = w.sim.blast_pit(1, 5000.0)
    assert vol1 > 4500.0 and kg1 > 0.0
    snap1 = w.sim.snapshot()
    pat1 = snap1["last_blast_pattern"]
    assert pat1 is not None
    assert pat1["seq"] == 1
    assert pat1["pit_id"] == 1
    assert pat1["burden_m"] == pytest.approx(5.0)
    assert pat1["spacing_m"] == pytest.approx(6.0)
    assert pat1["delay_step_ms"] == 25
    assert 4 <= pat1["hole_count"] <= 28
    assert len(pat1["holes"]) == pat1["hole_count"]

    delays = [h["delay_ms"] for h in pat1["holes"]]
    assert delays == sorted(delays), "Millisecond initiation delays must be monotonically non-decreasing"
    assert delays[-1] == pat1["duration_ms"]
    assert delays[-1] >= 25, "Multi-row blast must span >= 25 ms echelon delay"

    px, py, pw, pl = w.layout.pits[1].rect
    for h in pat1["holes"]:
        assert px <= h["x"] <= px + pw
        assert py <= h["y"] <= py + pl

    # 2. Manual blast_strip -> increments seq and stays inside strip footprint
    vol2, _ = w.sim.blast_strip(1, 90.0, 130.0, 45.0, 40.0)
    assert vol2 > 0.0
    pat2 = w.sim.snapshot()["last_blast_pattern"]
    assert pat2["seq"] == 2
    assert pat2["hole_count"] >= 1
    assert all(90.0 <= h["x"] <= 135.0 and 130.0 <= h["y"] <= 170.0 for h in pat2["holes"])

    # 3. Auto-blast during mining -> fires another sequenced pattern & preserves exact mass balance
    assert tools.set_auto_blast(w, on=True)["ok"]
    w.advance(16 * 3600.0)
    snap3 = w.sim.snapshot()
    assert snap3["last_blast_pattern"]["seq"] >= 2
    assert abs(snap3["stats"]["mass_balance_error_t"]) < 1e-4


def test_v76_frontend_drill_rig_collars_and_millisecond_wave_hooks_present():
    js = Path("web/static/web/js/app.js").read_text(encoding="utf-8")
    assert "collarCones" in js
    assert "waveHoles" in js
    assert "blastWaveHoles" in js
    assert "state.last_blast_pattern" in js
