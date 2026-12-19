"""Tests for zero-discharge water balance, pad runoff, water conveyance components,
climate controls, pit-as-default-sump containment, and map inspector UI."""

import django
import pytest

from mine import save as save_mod
from mine import tools
from mine.commands import run_command
from mine.config import load_config, merged
from mine.world import World


def _bare_world(extra: dict | None = None) -> World:
    over = {"scenario": {"start": "bare"}}
    if extra:
        over.update(extra)
    return World(merged(load_config(), over))


def test_zero_discharge_routes_pad_runoff_and_overflow_into_mine_pit():
    """With zero_discharge=True (default) and no water pond/TSF, surface runoff from
    dumps and rainfall/GW fill the mine pit as the default containment sump with zero
    river discharge and exact water balance."""
    w = _bare_world()
    assert w.sim.zero_discharge is True
    assert tools.propose_pit(w, cx=120.0, cy=120.0, width=80.0, length=80.0, depth=20.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=300.0, y=100.0, width=100.0, length=100.0)["ok"]
    assert tools.confirm_build(w)["ok"]

    # Heavy monsoon rain so runoff + direct rain + GW noticeably fills the pit
    res = tools.set_climate(w, rainfall_mm_day=20.0, evaporation_mm_day=2.0, zero_discharge=True)
    assert res["ok"]

    w.advance(3 * 86400.0)
    wb = w.sim.water_balance()
    s = w.sim.stats()

    # 10,000 m² dump × 0.02 m/d × 0.45 × 3 d = 270 m³ pad runoff routed to pit
    assert wb["runoff_in_m3"] == pytest.approx(270.0, rel=1e-3)
    assert wb["overflow_to_pit_m3"] >= 269.0
    assert wb["pit_water_m3"] >= 269.0
    assert wb["river_discharge_m3"] == pytest.approx(0.0, abs=1e-9)
    assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)
    # Also check pit water depth grows cleanly when heavily flooded
    w.advance(10 * 86400.0)
    assert w.sim.stats()["pit_water_depth_m"] > 0.1
    assert w.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)


def test_diversion_channel_cuts_pad_runoff_by_half():
    """Building an upgradient Diversion Channel intercepts clean water and cuts
    disturbed-pad surface runoff by 50%."""
    w_no_div = _bare_world()
    assert tools.propose_pit(w_no_div, cx=120.0, cy=120.0, width=80.0, length=80.0, depth=15.0)["ok"]
    assert tools.confirm_build(w_no_div)["ok"]
    assert tools.propose_dump(w_no_div, x=300.0, y=100.0, width=100.0, length=100.0)["ok"]
    assert tools.confirm_build(w_no_div)["ok"]
    assert tools.set_climate(w_no_div, rainfall_mm_day=20.0, evaporation_mm_day=2.0)["ok"]
    w_no_div.advance(2 * 86400.0)

    w_div = _bare_world()
    assert tools.propose_pit(w_div, cx=120.0, cy=120.0, width=80.0, length=80.0, depth=15.0)["ok"]
    assert tools.confirm_build(w_div)["ok"]
    assert tools.propose_dump(w_div, x=300.0, y=100.0, width=100.0, length=100.0)["ok"]
    assert tools.confirm_build(w_div)["ok"]
    assert tools.propose_channel(w_div, [[290.0, 210.0], [410.0, 210.0]], kind="diversion")["ok"]
    assert tools.confirm_build(w_div)["ok"]
    assert tools.set_climate(w_div, rainfall_mm_day=20.0, evaporation_mm_day=2.0)["ok"]
    w_div.advance(2 * 86400.0)

    wb0 = w_no_div.sim.water_balance()
    wb1 = w_div.sim.water_balance()
    assert wb1["diverted_runoff_m3"] == pytest.approx(wb0["runoff_in_m3"] * 0.5, rel=1e-3)
    assert wb1["runoff_in_m3"] == pytest.approx(wb0["runoff_in_m3"] * 0.5, rel=1e-3)
    assert wb1["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)


def test_drainage_channel_and_contact_pond_capture_runoff_instead_of_pit():
    """A Contact Water Pond + Drainage Channel captures pad runoff so it stays out of
    the mine pit, and water balance closes identically."""
    w = _bare_world()
    assert tools.propose_pit(w, cx=100.0, cy=120.0, width=70.0, length=70.0, depth=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=300.0, y=100.0, width=100.0, length=100.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_water_pond(w, x=220.0, y=100.0, width=50.0, length=50.0, kind="contact_pond", depth_m=4.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_channel(w, [[300.0, 150.0], [270.0, 130.0]], kind="drainage")["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.set_climate(w, rainfall_mm_day=25.0, evaporation_mm_day=2.0)["ok"]

    w.advance(2 * 86400.0)
    wb = w.sim.water_balance()
    pond = w.layout.water_ponds[1]

    assert wb["channel_flow_m3"] > 200.0
    assert pond.volume_m3 > 200.0
    assert wb["overflow_to_pit_m3"] == pytest.approx(0.0, abs=1e-6)
    assert wb["river_discharge_m3"] == pytest.approx(0.0, abs=1e-9)
    assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)


def test_evap_pond_enhanced_evaporation_and_water_pipe_pump_transfer():
    """Pressurized Water Pipe + Pump Station moves water from the pit to an Evaporation
    Pond, which evaporates at 1.35x pan rate while maintaining exact water conservation."""
    w = _bare_world()
    assert tools.propose_pit(w, cx=100.0, cy=120.0, width=80.0, length=80.0, depth=20.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_water_pond(w, x=250.0, y=100.0, width=80.0, length=80.0, kind="evap_pond", depth_m=3.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_water_pipe(w, [[140.0, 120.0], [255.0, 130.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_pump(w, x=145.0, y=120.0, capacity_m3_day=3000.0)["ok"]
    assert tools.confirm_build(w)["ok"]

    # Seed pit with 1,500 m³ storm water, disable auto-dewatering so pipe+pump does the transfer
    w.sim.water.pit_water_m3 += 1500.0
    w.sim.water.rainfall_m3 += 1500.0
    assert tools.set_dewatering(w, False)["ok"]
    assert tools.set_climate(w, rainfall_mm_day=0.0, evaporation_mm_day=10.0)["ok"]

    w.advance(2 * 86400.0)
    wb = w.sim.water_balance()
    evap_pond = w.layout.water_ponds[1]

    # Pipe + pump transferred water out of pit into evap_pond
    assert wb["pump_transfer_m3"] >= 1400.0
    assert wb["pit_water_m3"] < 50.0
    # 6400 m² × 0.01 m/d × 1.35 × 2 d ≈ 172.8 m³ evaporated from the evap pond alone
    assert wb["evaporation_m3"] > 150.0
    assert evap_pond.volume_m3 > 1000.0
    assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)


def test_tsf_overflow_routes_to_pit_under_zero_discharge():
    """When TSF freeboard is exceeded under zero_discharge=True, excess water routes
    into the mine pit rather than discharging to the river."""
    w = _bare_world()
    assert tools.propose_pit(w, cx=120.0, cy=120.0, width=80.0, length=80.0, depth=20.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_tsf(w, x=250.0, y=220.0, width=60.0, length=60.0, dam_height_m=4.0)["ok"]
    assert tools.confirm_build(w)["ok"]

    tsf = w.layout.tsfs[1]
    extra = tsf.max_pond_volume_m3 + 4000.0
    tsf.pond_volume_m3 += extra
    w.sim.water.rainfall_m3 += extra

    w.advance(3600.0)
    wb = w.sim.water_balance()
    assert wb["river_discharge_m3"] == pytest.approx(0.0, abs=1e-9)
    assert wb["overflow_to_pit_m3"] >= 3900.0
    assert wb["pit_water_m3"] >= 3900.0
    assert tsf.freeboard_m >= tsf.min_freeboard_m - 1e-6
    assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)


def test_water_conveyance_commands_capex_and_save_load(tmp_path):
    """Typed commands (`climate`, `zero_discharge`, `pond`), water CAPEX, and save/load
    all round-trip cleanly with zero balance error."""
    w = _bare_world()
    assert tools.propose_pit(w, cx=120.0, cy=120.0, width=80.0, length=80.0, depth=15.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=300.0, y=100.0, width=80.0, length=80.0)["ok"]
    assert tools.confirm_build(w)["ok"]

    w.add_click(220.0, 260.0)
    assert "proposed" in run_command(w, "pond here 50 40 contact_pond").lower()
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_channel(w, [[295.0, 140.0], [245.0, 240.0]], kind="drainage")["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_water_pipe(w, [[160.0, 120.0], [220.0, 240.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_pump(w, x=165.0, y=120.0, capacity_m3_day=2500.0)["ok"]
    assert tools.confirm_build(w)["ok"]

    assert "climate" in run_command(w, "climate 15 4").lower()
    assert "zero-discharge on" in run_command(w, "zero_discharge on").lower()

    w.advance(2 * 86400.0)
    s_before = w.sim.stats()
    assert s_before["water_infra_capex_usd"] > 200_000.0
    assert s_before["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)

    save_mod.save_project(w, "WaterMine", saves_dir=tmp_path)
    w2 = _bare_world()
    save_mod.load_project(w2, "WaterMine", saves_dir=tmp_path)

    assert len(w2.layout.water_ponds) == 1
    assert len(w2.layout.channels) == 1
    assert len(w2.layout.water_pipes) == 1
    assert len(w2.layout.pumps) == 1
    assert w2.sim.rainfall_mm_day == pytest.approx(15.0)
    assert w2.sim.evaporation_mm_day == pytest.approx(4.0)
    assert w2.sim.zero_discharge is True
    assert w2.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)

    w2.advance(86400.0)
    assert w2.sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-6)


def test_water_pond_cannot_overlap_existing_haul_road():
    """Placing a water pond (or other facility) on top of an existing haul road is rejected."""
    w = _bare_world()
    assert tools.propose_haul_road(w, [[295.0, 70.0], [295.0, 305.0]])["ok"]
    assert tools.confirm_build(w)["ok"]
    res = tools.propose_water_pond(w, x=275.0, y=235.0, width=40.0, length=35.0, kind="sediment_pond")
    assert res["ok"] is False
    assert "haul road" in res["message"].lower()
    # Moving completely off the road succeeds
    ok = tools.propose_water_pond(w, x=270.0, y=345.0, width=45.0, length=35.0, kind="sediment_pond")
    assert ok["ok"] is True


def test_browser_ui_has_water_conveyance_toolbar_climate_and_inspector():
    """Index HTML exposes the Water Conveyance toolbar category, climate controls,
    zero-discharge toggle, and floating hover/click map inspector."""
    django.setup()
    from django.test import Client

    client = Client(enforce_csrf_checks=False)
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.content.decode("utf-8")
    for token in (
        "Water Conveyance",
        'data-tool="water_pond"',
        'data-tool="diversion"',
        'data-tool="drainage"',
        'data-tool="water_pipe"',
        'data-tool="pump"',
        'id="climate-box"',
        'id="sel-climate"',
        'id="chk-zero-discharge"',
        'id="map-inspector"',
        'id="insp-title"',
        'id="insp-rows"',
    ):
        assert token in html
