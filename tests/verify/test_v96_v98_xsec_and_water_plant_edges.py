"""Stages V96 & V98: Pit Cross-Section Elevation Profile API/UI & Water/Plant Edge-Case Coverage."""
from __future__ import annotations

from pathlib import Path
import pytest
from django.test import Client

from mine.config import load_config
from mine.plant import ProcessingPlant
from mine.terrain import Terrain
from mine.water import TailingsFacility, WaterPond
from mine.world import World
from mine import tools


def test_v96_cross_section_profile_api_and_ui():
    w = World(load_config())
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    w.advance(16 * 3600.0)
    t = w.sim.terrain
    pit = w.layout.pits[1]
    px, py, pw, pl = pit.rect
    prof = t.sample_profile(
        px - 20.0, py + pl * 0.5, px + pw + 20.0, py + pl * 0.5,
        samples=64, block_model=w.sim.block_model, cutoff_gt=w.sim.cutoff_grade_gt,
    )
    assert prof["ok"] is True
    assert len(prof["points"]) == 64
    assert prof["length_m"] == pytest.approx(pw + 40.0, abs=0.5)
    assert prof["max_cut_m"] > 1.0, "Excavated pit must show positive cut depth in profile"

    client = Client()
    r_ew = client.get("/api/cross_section?axis=ew")
    assert r_ew.status_code == 200 and r_ew.json()["ok"] is True
    r_custom = client.get("/api/cross_section?x0=50&y0=150&x1=350&y1=150&samples=40")
    assert r_custom.status_code == 200 and len(r_custom.json()["points"]) == 40
    assert client.get("/api/cross_section?x0=bad&y0=0&x1=10&y1=10").status_code == 400

    html = Path("web/templates/web/index.html").read_text(encoding="utf-8")
    js = Path("web/static/web/js/app.js").read_text(encoding="utf-8")
    assert 'id="xsec-panel"' in html and 'id="menu-cross-section"' in html
    assert "renderCrossSectionProfile" in js and "/api/cross_section" in js


def test_v98_water_multi_pond_overflow_cascade_and_dry_clamping():
    # 1. Zero-discharge multi-pond overflow cascade (Contact -> Evap -> Pit) with exact 0.0 m3 closure
    w = World(load_config())
    assert tools.propose_pit(w, x=60.0, y=60.0, width=80.0, length=70.0, depth=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=280.0, y=60.0, width=80.0, length=70.0, lift_height=6.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, points=[[145.0, 95.0], [275.0, 95.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=1)["ok"]
    assert tools.propose_water_pond(w, x=170.0, y=220.0, width=40.0, length=40.0, kind="contact_pond", depth_m=4.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_water_pond(w, x=230.0, y=220.0, width=45.0, length=40.0, kind="evap_pond", depth_m=4.0)["ok"]
    assert tools.confirm_build(w)["ok"]

    # Fill Contact Pond 1 near capacity, then hit with intense storm under zero_discharge=True
    w.advance(4 * 3600.0)
    p1 = w.layout.water_ponds[1]
    add_v = p1.usable_capacity_m3 * 0.99
    p1.volume_m3 += add_v
    w.sim.water.rainfall_m3 += add_v  # keep ledger balanced
    assert tools.trigger_storm_event(w, depth_mm=220.0, duration_hours=12.0)["ok"]
    w.advance(24 * 3600.0)
    wb = w.sim.water_balance()
    assert abs(wb["water_balance_error_m3"]) < 1e-4
    assert p1.overflow_m3 > 0.0
    assert w.layout.water_ponds[2].volume_m3 > 0.0
    assert wb["river_discharge_m3"] == 0.0

    # 2. Dry-season drawdown clamping: high evaporation + zero rain never drives pond/TSF volume < 0
    assert tools.set_climate(w, rainfall_mm_day=0.0, evaporation_mm_day=60.0, zero_discharge=True)["ok"]
    w.advance(10 * 86400.0)
    for wp in w.layout.water_ponds.values():
        assert wp.volume_m3 >= 0.0
    assert w.sim.water.pit_water_m3 >= 0.0
    assert abs(w.sim.water_balance()["water_balance_error_m3"]) < 1e-4


def test_v98_tsf_staged_raise_evap_pool_and_spigot_rotation():
    t = Terrain(240.0, 320.0, 1.0, 100.0)
    tsf = TailingsFacility(t, x=40.0, y=200.0, width=100.0, length=80.0, dam_height_m=12.0)
    assert tsf.wet_pool_fraction() == 0.0
    assert tsf.effective_evap_area_m2(beach_evap_factor=0.35) == 0.0
    tsf.pond_volume_m3 = tsf.area_m2 * 0.25  # shallow wet pool -> partial evap area
    evap_shallow = tsf.effective_evap_area_m2(beach_evap_factor=0.35)
    assert tsf.area_m2 * 0.35 < evap_shallow < tsf.area_m2
    assert tsf.active_spigot_index == 0

    # Deposit solids and verify full 0 -> 1 -> 2 -> 3 spigot rotation + pool fraction bounds
    tsf.deposit_solids(6_000.0, dry_density_t_m3=1.4)
    assert tsf.active_spigot_index == 1
    tsf.deposit_solids(5_000.0, dry_density_t_m3=1.4)
    assert tsf.active_spigot_index == 2
    tsf.deposit_solids(5_000.0, dry_density_t_m3=1.4)
    assert tsf.active_spigot_index == 3
    tsf.pond_volume_m3 = tsf.area_m2 * 3.0
    assert tsf.wet_pool_fraction() == 1.0
    assert tsf.effective_evap_area_m2(beach_evap_factor=0.35) == pytest.approx(tsf.area_m2)

    # Staged embankment raise progresses smoothly and stops cleanly at target
    h0 = tsf.dam_height_m
    tsf.raise_embankment(3.0, staged=True)
    assert tsf.dam_height_m == pytest.approx(h0)
    tsf.advance_embankment_raise(10 * 3600.0)
    assert h0 < tsf.dam_height_m < h0 + 3.0
    tsf.advance_embankment_raise(200 * 3600.0)
    assert tsf.dam_height_m == pytest.approx(h0 + 3.0, abs=1e-6)

    # WaterPond validation edge case
    with pytest.raises(ValueError):
        WaterPond(t, x=0.0, y=0.0, width=20.0, length=20.0, kind="invalid_kind")


def test_v98_plant_mixed_domain_recovery_and_iron_penalty_curves():
    # 1. Heap Leach penalizes sulfide ore vs oxide ore cleanly
    hl = ProcessingPlant(rect=(100.0, 100.0, 50.0, 40.0), throughput_tpd=5000.0, recovery=0.82, route="heap_leach")
    r_ox = hl.effective_recovery("Au", {"oxide": 100.0, "sulfide": 0.0})
    r_mix = hl.effective_recovery("Au", {"oxide": 50.0, "sulfide": 50.0})
    r_sul = hl.effective_recovery("Au", {"oxide": 0.0, "sulfide": 100.0})
    assert r_ox > r_mix > r_sul > 0.0

    # Zero ore returns zeroed dict cleanly
    z_res = hl.process_multi(0.0, {"Au_g": 0.0, "Cu_t": 0.0, "Fe_t": 0.0}, domains={}, dt_s=3600.0)
    assert z_res["ore_t"] == 0.0 and z_res["tailings_t"] == 0.0

    # Legacy single-element process() wrapper closes Au mass
    p_res = hl.process(100.0, 200.0, dt_s=3600.0)
    assert p_res["gold_recovered_g"] + p_res["gold_tailings_g"] == pytest.approx(200.0, abs=1e-6)

    # 2. Flotation favors sulfide over oxide
    fl = ProcessingPlant(rect=(100.0, 100.0, 50.0, 40.0), throughput_tpd=6000.0, recovery=0.88, route="flotation")
    assert fl.effective_recovery("Cu", {"sulfide": 100.0}) > fl.effective_recovery("Cu", {"oxide": 100.0})

    # 3. Iron beneficiation diluted feed (< 52% Fe) applies revenue penalty & higher tailings reject
    fe_pl = ProcessingPlant(rect=(100.0, 100.0, 50.0, 40.0), throughput_tpd=10000.0, recovery=0.90, route="beneficiation")
    out_dil = fe_pl.process_multi(1000.0, {"Au_g": 0.0, "Cu_t": 0.0, "Fe_t": 400.0}, domains={"oxide": 1000.0}, dt_s=3600.0)  # 40% Fe < 52% spec
    assert out_dil["fe_recovered_t"] > 0.0
    assert fe_pl.iron_revenue_penalty_usd > 0.0
    assert out_dil["tailings_t"] > 0.0
