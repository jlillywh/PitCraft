"""Stage V27 — MineLayout Connectivity/Telemetry, Config Deep-Merge & SimTracer Verification.

Verifies:
1. `MineLayout.conveyor_telemetry()` accurately reflects `running` (100%), `tsf_freeboard_throttle`
   (50%), `low_feed` slurry turndown (75%), combined (37.5%), and `starved`/`tsf_full_halt` (0%).
2. `MineLayout.route_between()` rim-node fallback, `connected_stockpile_ids_for_plant()` ore-only
   filtering, and deterministic `sorted()` ID ordering of pits & dumps in `to_dict()`.
3. `mine.config.merged()` recursive deep-merge & reference immutability, `bucket_payload_t()`
   hand calculation, and 100% `pitcraft.toml` <-> `ASSUMPTIONS.md` parameter documentation parity.
4. `SimTracer` JSON/CSV export schema, `max_abs()`, and `is_monotonic_nondecreasing()` invariants.
"""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import pytest

from mine import tools
from mine.config import bucket_payload_t, kmh_to_ms, load_config, merged
from mine.layout import MineLayout
from mine.plant import ProcessingPlant
from mine.terrain import Dump, Pit, Terrain
from mine.trace import SimTracer
from mine.world import World

ROOT = Path(__file__).resolve().parent.parent.parent


def test_v27_conveyor_telemetry_reflects_tsf_throttle_and_low_feed_turndown():
    """Conveyor telemetry must reflect 50% TSF freeboard throttle and 75% low-feed turndown."""
    t = Terrain(300.0, 200.0, 1.0, 100.0)
    layout = MineLayout()
    sp = Dump(t, 40.0, 40.0, 50.0, 40.0, 10.0, tip_xy=(90.0, 60.0), kind="ore")
    sp.place(500.0, tonnes=900.0, gold_g=1800.0)
    sp_id = layout.add_dump(sp)
    pl = ProcessingPlant(rect=(140.0, 40.0, 60.0, 40.0), throughput_tpd=4000.0, route="cil")
    pl_id = layout.add_plant(pl)
    cid = layout.add_conveyor(sp_id, pl_id, [[90.0, 60.0], [140.0, 60.0]])

    # 1. Normal running -> 100% rate, 2.2 m/s belt
    pl.state = "running"
    pl.low_feed = False
    tel_run = layout.conveyor_telemetry(cid, sim_time_s=3600.0)
    assert tel_run["rate_tpd"] == pytest.approx(4000.0, abs=0.2)
    assert tel_run["belt_speed_m_s"] == pytest.approx(2.2, abs=0.05)
    assert tel_run["power_kw"] > 15.0

    # 2. TSF freeboard throttle -> 50% rate, 1.1 m/s belt (NOT 0.0!)
    pl.state = "tsf_freeboard_throttle"
    pl.low_feed = False
    tel_tsf = layout.conveyor_telemetry(cid, sim_time_s=3600.0)
    assert tel_tsf["rate_tpd"] == pytest.approx(2000.0, abs=0.2)
    assert tel_tsf["belt_speed_m_s"] == pytest.approx(1.1, abs=0.05)
    assert tel_tsf["power_kw"] > 15.0

    # 3. Running + low_feed on slurry route -> 75% rate
    pl.state = "running"
    pl.low_feed = True
    tel_low = layout.conveyor_telemetry(cid, sim_time_s=3600.0)
    assert tel_low["rate_tpd"] == pytest.approx(3000.0, abs=0.2)
    assert tel_low["belt_speed_m_s"] == pytest.approx(1.7, abs=0.1)

    # 4. Combined TSF throttle + low_feed -> 37.5% rate
    pl.state = "tsf_freeboard_throttle"
    pl.low_feed = True
    tel_both = layout.conveyor_telemetry(cid, sim_time_s=3600.0)
    assert tel_both["rate_tpd"] == pytest.approx(1500.0, abs=0.2)

    # 5. Halted / starved -> 0 rate, 0 belt speed, 0 kW
    for halted_state in ("starved", "tsf_full_halt", "needs_pipeline"):
        pl.state = halted_state
        tel_off = layout.conveyor_telemetry(cid, sim_time_s=3600.0)
        assert tel_off["rate_tpd"] == 0.0
        assert tel_off["belt_speed_m_s"] == 0.0
        assert tel_off["power_kw"] == 0.0


def test_v27_layout_rim_routing_ore_filtering_and_sorted_to_dict():
    """Verify MineLayout rim-node route fallback, ore-only conveyor filter & sorted to_dict IDs."""
    t = Terrain(400.0, 300.0, 1.0, 100.0)
    layout = MineLayout(access_m=20.0)

    # Insert pits and dumps out of ID order (3, 1, 2) -> to_dict() must still emit sorted IDs [1, 2, 3]
    for pid, x in ((3, 240.0), (1, 40.0), (2, 140.0)):
        layout.add_pit(Pit(t, x, 40.0, 50.0, 40.0, 15.0, 5.0, start_xy=(x + 25.0, 80.0)), pit_id=pid)
    layout.add_dump(Dump(t, 40.0, 160.0, 50.0, 40.0, 10.0, tip_xy=(65.0, 160.0), kind="waste"), dump_id=3)
    layout.add_dump(Dump(t, 140.0, 160.0, 50.0, 40.0, 10.0, tip_xy=(165.0, 160.0), kind="ore"), dump_id=1)
    layout.add_dump(Dump(t, 240.0, 160.0, 50.0, 40.0, 10.0, tip_xy=(265.0, 160.0), kind="topsoil"), dump_id=2)

    d = layout.to_dict()
    assert [p["id"] for p in d["pits"]] == [1, 2, 3]
    assert [dm["id"] for dm in d["dumps"]] == [1, 2, 3]

    # Route fallback without loading_points/tip_points: road near Pit 1 rim -> Dump 3 rim
    layout.add_road([[65.0, 85.0], [65.0, 155.0]])
    r = layout.route_between(1, 3)
    assert r is not None and r.length == pytest.approx(70.0, abs=1e-6)

    # Conveyor to a waste dump must be ignored by connected_stockpile_ids_for_plant
    pl_id = layout.add_plant(ProcessingPlant(rect=(310.0, 160.0, 50.0, 40.0), route="cil"))
    layout.add_conveyor(3, pl_id, [[90.0, 180.0], [310.0, 180.0]])  # waste dump 3
    layout.add_conveyor(1, pl_id, [[190.0, 180.0], [310.0, 180.0]])  # ore stockpile 1
    assert layout.connected_stockpile_ids_for_plant(pl_id) == [1]


def test_v27_config_deep_merge_immutability_and_assumptions_parity():
    """Config merged() must deep-merge immutably, match bucket payload hand calc, and keep ASSUMPTIONS.md 100% synced."""
    cfg = load_config()
    nested_override = {"haul_route": {"points_m": [[10.0, 20.0], [30.0, 40.0]]}, "water": {"step_s": 600.0}}
    m = merged(cfg, nested_override)

    # Original cfg untouched; mutating override does not mutate merged output
    assert cfg["water"]["step_s"] != 600.0
    nested_override["haul_route"]["points_m"].append([99.0, 99.0])
    assert len(m["haul_route"]["points_m"]) == 2
    assert m["water"]["rainfall_mm_day"] == cfg["water"]["rainfall_mm_day"]

    # Deep 2-level nested merge preserves sibling keys
    base = {"a": {"nested": {"x": 1, "y": 2}}}
    out = merged(base, {"a": {"nested": {"y": 20, "z": 30}}})
    assert out == {"a": {"nested": {"x": 1, "y": 20, "z": 30}}}
    assert base["a"]["nested"] == {"x": 1, "y": 2}

    # Derived helper hand calc
    ex, mat = cfg["excavator"], cfg["material"]
    exp_bucket = (ex["bucket_m3"] * ex["fill_factor"]) / mat["swell_factor"] * mat["bank_density_t_m3"]
    assert bucket_payload_t(cfg) == pytest.approx(exp_bucket, abs=1e-9)
    assert kmh_to_ms(36.0) == pytest.approx(10.0, abs=1e-9)

    # 100% pitcraft.toml <-> ASSUMPTIONS.md parameter parity
    assump_txt = (ROOT / "ASSUMPTIONS.md").read_text(encoding="utf-8")
    missing = [
        f"{sec}.{k}"
        for sec, vals in cfg.items()
        if isinstance(vals, dict)
        for k in vals
        if k not in assump_txt
    ]
    assert not missing, f"pitcraft.toml keys missing from ASSUMPTIONS.md: {missing}"


def test_v27_sim_tracer_json_csv_roundtrip_and_invariant_helpers(tmp_path):
    """SimTracer must record finite snapshots, detect monotonicity, and round-trip JSON & CSV cleanly."""
    w = World(load_config())
    assert tools.load_scenario(w, scenario_id="gold_heap_leach")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]

    tracer = SimTracer("V27_trace_test", scenario="gold_heap_leach")
    for _ in range(4):
        w.advance(3 * 3600.0)
        tracer.record_sim(w.sim)

    assert len(tracer.rows) == 4
    assert tracer.is_monotonic_nondecreasing("dug_t") is True
    assert tracer.is_monotonic_nondecreasing("sim_time_s") is True
    assert tracer.max_abs("mass_balance_error_t") < 1e-4
    assert tracer.max_abs("water_balance_error_m3") < 1e-3

    jpath = tracer.write_json(tmp_path / "trace.json")
    cpath = tracer.write_csv(tmp_path / "trace.csv")

    jdata = json.loads(jpath.read_text(encoding="utf-8"))
    assert jdata["stage"] == "V27_trace_test" and jdata["count"] == 4
    with cpath.open("r", encoding="utf-8") as fh:
        crows = list(csv.DictReader(fh))
    assert len(crows) == 4
    for r in crows:
        assert math.isfinite(float(r["dug_t"]))
        assert math.isfinite(float(r["cash_balance_usd"]))
