"""Stage V72 (Fallback Pool #3): Deterministic full-mine replay & export bundle byte-equality gate."""
from __future__ import annotations

import io
import zipfile

from mine import report, tools
from mine.config import load_config, merged
from mine.world import World


def _run_deterministic_mine() -> dict[str, bytes]:
    cfg = merged(load_config(), {"scenario": {"start": "bare"}, "geology": {"seed": 42}})
    w = World(cfg)
    assert tools.set_news_events(w, enabled=False)["ok"]
    assert tools.drill_grid(w, x=140, y=140, width=80, length=80, spacing_m=40, depth_m=40)["ok"]
    assert tools.propose_pit(w, x=150, y=150, width=80, length=70, depth=20)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=320, y=220, width=85, length=75, lift_height=10)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_stockpile(w, x=320, y=120, width=75, length=75, lift_height=10)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, points=[[235, 185], [285, 185], [285, 255], [315, 255]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, points=[[285, 185], [315, 155]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_plant(w, x=175, y=275, width=65, length=45, route="cil", throughput_tpd=4000)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_tsf(w, x=50, y=265, width=95, length=80, dam_height_m=14)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_conveyor(w, stockpile_id=2, plant_id=1, points=[[320, 155], [240, 295]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_pipeline(w, plant_id=1, tsf_id=1, points=[[175, 295], [145, 295]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=1, stockpile_id=2)["ok"]
    assert tools.set_auto_blast(w, on=True)["ok"]
    w.sim.run_for(24 * 3600)

    bundle = report.export_engineering_bundle_zip(w)
    files: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(bundle), "r") as zf:
        for name in sorted(zf.namelist()):
            files[name] = zf.read(name)
    return files


def test_v72_identical_seed_and_commands_produce_byte_identical_export_bundle():
    run1 = _run_deterministic_mine()
    run2 = _run_deterministic_mine()

    assert set(run1.keys()) == set(run2.keys())
    assert {
        "pitcraft_engineering_report.md",
        "pitcraft_water_balance.csv",
        "pitcraft_economics_production.csv",
        "pitcraft_timeseries.csv",
    }.issubset(set(run1.keys()))
    for name in sorted(run1.keys()):
        assert run1[name] == run2[name], f"Non-deterministic export drift in {name}"
        assert len(run1[name]) > 80
