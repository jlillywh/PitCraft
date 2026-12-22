"""Stage V43 — Multi-Facility Layout Telemetry & 3D Inspector Contract Parity.

Verifies:
1. `MineLayout.to_dict()` emits independent per-facility telemetry for multi-pit, multi-dump,
   multi-plant, multi-TSF, and water-pipe/pump sites (including per-pit `n_benches`,
   `removed_bank_m3`, `design_bank_m3`, `blasted_in_place_m3`, `progress`; per-TSF
   `pond_volume_m3`; per-pond `capacity_m3`, `overflow_m3`, `last_overflow_m3_day`;
   per-water-pipe `source`, `dest`, `last_flow_m3_day`).
2. `web/static/web/js/app.js` `describeComponent()` reads the canonical backend keys
   (`it.n_benches`, `it.removed_bank_m3`, `it.pond_volume_m3`, `it.capacity_m3`,
   `it.source`/`it.dest`, `it.ore_processed_t`) and `renderWaterBalanceDiagram()` renders
   active pond overflow rate.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.world import World


def test_v43_multi_facility_to_dict_emits_independent_per_facility_telemetry():
    """Second pit, dump, plant, TSF, and water pipe must expose independent per-facility metrics."""
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    for fn, kwargs in [
        (tools.propose_pit, dict(x=130, y=140, width=70, length=60, depth=15, batter_angle_deg=70, berm_width_m=4)),
        (tools.propose_pit, dict(x=140, y=40, width=60, length=55, depth=25, batter_angle_deg=70, berm_width_m=4)),
        (tools.propose_topsoil_stockpile, dict(x=40, y=140, width=60, length=50, lift_height=5)),
        (tools.propose_dump, dict(x=320, y=260, width=80, length=70, lift_height=10)),
        (tools.propose_dump, dict(x=320, y=160, width=75, length=65, lift_height=10)),
        (tools.propose_stockpile, dict(x=320, y=60, width=70, length=65, lift_height=10)),
        (tools.propose_plant, dict(x=185, y=275, width=65, length=45, route="cil", throughput_tpd=3000, recovery=0.92)),
        (tools.propose_tsf, dict(x=40, y=260, width=90, length=80, dam_height_m=15)),
        (tools.propose_tsf, dict(x=40, y=35, width=85, length=75, dam_height_m=12)),
        (tools.propose_water_pond, dict(x=215, y=45, width=45, length=40, kind="contact_pond", depth_m=4.0)),
        (tools.propose_haul_road, dict(points=[[125, 170], [105, 170]])),
        (tools.propose_haul_road, dict(points=[[205, 170], [315, 290]])),
        (tools.propose_haul_road, dict(points=[[205, 170], [315, 90]])),
        (tools.propose_conveyor, dict(stockpile_id=4, plant_id=1, points=[[320, 120], [250, 290]])),
        (tools.propose_pipeline, dict(plant_id=1, tsf_id=1, points=[[185, 295], [130, 295]])),
        (tools.propose_water_pipe, dict(points=[[135, 145], [215, 65]])),
        (tools.propose_pump, dict(x=135, y=145, capacity_m3_day=3000)),
    ]:
        r = fn(w, **kwargs)
        assert r["ok"], r
        assert tools.confirm_build(w)["ok"]

    assert tools.assign_excavator(w, pit_id=1, dump_id=2, stockpile_id=4)["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.advance(18 * 3600.0)

    lay = w.sim.layout()
    pits = {p["id"]: p for p in lay["pits"]}
    assert pits[1]["n_benches"] == 3
    assert pits[2]["n_benches"] == 5
    assert pits[1]["removed_bank_m3"] > 500.0
    assert pits[1]["design_bank_m3"] > pits[1]["removed_bank_m3"]
    assert pits[1]["progress"] > 0.0
    assert pits[2]["removed_bank_m3"] == pytest.approx(0.0)
    assert pits[2]["progress"] == pytest.approx(0.0)
    assert "blasted_in_place_m3" in pits[1]

    dumps = {d["id"]: d for d in lay["dumps"]}
    assert dumps[2]["tonnes"] > 0.0
    assert dumps[3]["tonnes"] == pytest.approx(0.0)

    tsfs = {t["id"]: t for t in lay["tsfs"]}
    assert "pond_volume_m3" in tsfs[1]
    assert "pond_volume_m3" in tsfs[2]
    assert tsfs[1]["solids_t"] >= 0.0
    assert tsfs[2]["solids_t"] == pytest.approx(0.0)

    ponds = {p["id"]: p for p in lay["water_ponds"]}
    assert ponds[1]["capacity_m3"] > 1000.0
    assert "overflow_m3" in ponds[1]
    assert "last_overflow_m3_day" in ponds[1]

    pipes = {p["id"]: p for p in lay["water_pipes"]}
    assert pipes[1]["source"] == "pit:1"
    assert pipes[1]["dest"] == "pond:1"
    assert "last_flow_m3_day" in pipes[1]


def test_v43_app_js_inspector_and_water_diagram_use_canonical_backend_keys():
    """Static contract test preventing regression to stale frontend inspector keys."""
    app_js = Path("web/static/web/js/app.js").read_text(encoding="utf-8")
    assert "it.n_benches ?? s.pit_benches" in app_js
    assert "it.removed_bank_m3 ?? s.pit_removed_bank_m3" in app_js
    assert "it.pond_volume_m3 ?? it.pond_m3" in app_js
    assert "it.capacity_m3 ?? it.usable_capacity_m3" in app_js
    assert "it.source || it.from_node" in app_js
    assert "it.dest || it.to_node" in app_js
    assert "it.ore_processed_t ?? s.ore_processed_t" in app_js
    assert "OVERFLOW +" in app_js
