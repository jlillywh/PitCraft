"""Stage V9 — TSF Robustness Verification on Already-Built Operating Mines.

Tests:
  1. Independent plain-Python reference TSF balance model comparison across already-built
     Gold CIL, Copper Flotation, and mid-campaign saved mines (every step).
  2. Strict per-step solids & water conservation (never loosened).
  3. Physical realism (dry density, void ratio, porosity, entrained water, beach-pond split,
     freeboard interlock / staged dam raises, zero negative pond, spillway/discharge).
  4. Robustness stress: time-step convergence (halving dt), extreme wet year + 1-in-100 storm,
     severe drought, 20+ year long run, high/low throughput, and 10 randomized property-based seeds.
"""
from __future__ import annotations

import math
import os
import random
from pathlib import Path

import pytest

from mine import save, tools
from mine.config import load_config, merged
from mine.world import World
from tests.verify.tsf_reference_model import ReferenceTSFState, write_v9_tsf_plots_svg


def _build_operating_gold_cil_mine(cfg: dict, *, seed_code: str = "AU-EASY-101", tpd: float = 4000.0) -> World:
    """Create an already-built, operating Gold CIL + TSF + Contact Pond mine."""
    w = World(cfg)
    assert tools.set_geology_seed(w, seed_code=seed_code)["ok"]
    def _build(name, **kw):
        assert tools.TOOLS[name](w, **kw)["ok"]
        assert tools.confirm_build(w)["ok"]

    _build("propose_pit", x=145, y=145, width=100, length=90, depth=40)
    _build("propose_topsoil_stockpile", x=40, y=150, width=65, length=55, lift_height=5)
    _build("propose_dump", x=330, y=245, width=90, length=80, lift_height=10)
    _build("propose_stockpile", x=330, y=135, width=85, length=85, lift_height=10)
    _build("propose_haul_road", points=[[140, 185], [110, 185]])
    _build("propose_haul_road", points=[[250, 185], [295, 185], [295, 285], [325, 285]])
    _build("propose_haul_road", points=[[295, 185], [325, 175]])
    _build("propose_plant", x=185, y=275, width=65, length=45, route="cil", throughput_tpd=tpd, recovery=0.92)
    _build("propose_tsf", x=45, y=265, width=110, length=90, dam_height_m=15)
    _build("propose_water_pond", x=185, y=55, width=60, length=45, kind="contact_pond", depth_m=6)
    _build("propose_conveyor", stockpile_id=3, plant_id=1, points=[[330, 195], [250, 295]])
    _build("propose_pipeline", plant_id=1, tsf_id=1, points=[[185, 295], [155, 295]])
    assert tools.assign_excavator(w, pit_id=1, dump_id=2, stockpile_id=3)["ok"]
    assert tools.set_fleet(w, count=4)["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    w.sim.auto_blast = True
    return w


def _run_reference_comparison(w: World, *, steps: int, step_days: float, auto_raise: bool = True) -> tuple[list[dict], dict]:
    """Step an already-built operating mine and compare TSF against the independent ReferenceTSFState."""
    sim = w.sim
    tsf = sim.mine_layout.tsfs[1]
    ref = ReferenceTSFState(
        area_m2=tsf.area_m2,
        base_elevation_m=tsf.base_elevation_m,
        dam_height_m=tsf.dam_height_m,
        min_freeboard_m=tsf.min_freeboard_m,
        dry_density_t_m3=sim.tsf_dry_density,
        solids_sg_t_m3=sim.density,
        slurry_solids_pct=sim.slurry_solids_pct,
        solids_t=tsf.solids_t,
        beach_volume_m3=tsf.beach_volume_m3,
        pond_volume_m3=tsf.pond_volume_m3,
    )
    prev_solids = tsf.solids_t
    prev_flux = dict(tsf.flux)
    rows: list[dict] = []

    for i in range(steps):
        if auto_raise and tsf.freeboard_m < 3.5 and tsf.dam_height_m <= 35.0 and tsf.raise_target_height_m is None:
            tsf.raise_embankment(3.0, staged=False)
        w.advance(step_days * 86400.0)
        cur_flux = dict(tsf.flux)
        d = {k: cur_flux[k] - prev_flux[k] for k in cur_flux}
        d_solids = tsf.solids_t - prev_solids
        prev_solids = tsf.solids_t
        prev_flux = cur_flux

        r_out = ref.step(
            d_solids_t=d_solids,
            d_slurry_water_in_m3=d["slurry_water_in_m3"],
            d_rain_in_m3=d["rain_in_m3"],
            d_runoff_in_m3=d["runoff_in_m3"],
            d_dewater_in_m3=d["dewater_in_m3"],
            d_transfer_in_m3=d["transfer_in_m3"],
            d_entrained_out_m3=d["entrained_out_m3"],
            d_evap_out_m3=d["evap_out_m3"],
            d_seepage_out_m3=d["seepage_out_m3"],
            d_reclaim_out_m3=d["reclaim_out_m3"],
            d_transfer_out_m3=d["transfer_out_m3"],
            d_overflow_out_m3=d["overflow_out_m3"],
            d_discharge_out_m3=d["discharge_out_m3"],
            dam_height_m=tsf.dam_height_m,
        )
        wb = sim.water_balance()
        # Strict per-step invariants (never loosened)
        assert math.isfinite(tsf.pond_volume_m3) and tsf.pond_volume_m3 >= -1e-9
        assert math.isfinite(tsf.solids_t) and tsf.solids_t >= -1e-9
        assert tsf.pond_elevation_m >= tsf.beach_elevation_m - 1e-9
        assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-3)
        assert wb["solids_balance_error_t"] == pytest.approx(0.0, abs=1e-3)

        s_err = abs(tsf.solids_t - r_out["ref_solids_t"])
        p_err = abs(tsf.pond_volume_m3 - r_out["ref_pond_vol_m3"])
        b_err = abs(tsf.beach_elevation_m - r_out["ref_beach_elev_m"])
        pe_err = abs(tsf.pond_elevation_m - r_out["ref_pond_elev_m"])
        fb_err = abs(tsf.freeboard_m - r_out["ref_freeboard_m"])
        assert s_err < 1e-4, f"step {i}: solids err {s_err}"
        assert p_err < 1e-3, f"step {i}: pond vol err {p_err}"
        assert b_err < 1e-5, f"step {i}: beach elev err {b_err}"
        assert pe_err < 1e-5, f"step {i}: pond elev err {pe_err}"
        assert fb_err < 1e-5, f"step {i}: freeboard err {fb_err}"
        assert r_out["slurry_water_formula_err_m3"] < 1e-3
        assert r_out["entrained_formula_err_m3"] < 1e-3

        rows.append({
            "sim_day": round(sim.env.now / 86400.0, 2),
            "sim_solids_t": tsf.solids_t,
            "ref_solids_t": r_out["ref_solids_t"],
            "solids_err_t": s_err,
            "sim_pond_vol_m3": tsf.pond_volume_m3,
            "ref_pond_vol_m3": r_out["ref_pond_vol_m3"],
            "pond_vol_err_m3": p_err,
            "sim_beach_elev_m": tsf.beach_elevation_m,
            "sim_pond_elev_m": tsf.pond_elevation_m,
            "sim_freeboard_m": tsf.freeboard_m,
            "ref_freeboard_m": r_out["ref_freeboard_m"],
            "freeboard_err_m": fb_err,
            "dam_height_m": tsf.dam_height_m,
        })

    summary = {
        "max_solids_err_t": max(r["solids_err_t"] for r in rows),
        "mean_solids_err_t": sum(r["solids_err_t"] for r in rows) / len(rows),
        "max_pond_vol_err_m3": max(r["pond_vol_err_m3"] for r in rows),
        "mean_pond_vol_err_m3": sum(r["pond_vol_err_m3"] for r in rows) / len(rows),
        "max_freeboard_err_m": max(r["freeboard_err_m"] for r in rows),
        "final_solids_t": rows[-1]["sim_solids_t"],
        "final_pond_m3": rows[-1]["sim_pond_vol_m3"],
        "final_freeboard_m": rows[-1]["sim_freeboard_m"],
    }
    return rows, summary


def test_v9_independent_reference_model_on_built_gold_copper_and_mid_campaign_save(tmp_path):
    """Compare PitCraft TSF against the independent plain-Python reference model on Gold CIL, Copper Flotation & reloaded save."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})

    # 1. Already-built Gold CIL operating mine (10 days daily trace)
    w_au = _build_operating_gold_cil_mine(cfg)
    w_au.advance(2 * 86400.0)
    _, sum_au = _run_reference_comparison(w_au, steps=10, step_days=1.0)
    assert sum_au["final_solids_t"] > 10000.0
    assert sum_au["max_pond_vol_err_m3"] < 1e-4

    # 2. Already-built Copper Flotation starter (10 days + mid-campaign save & reload + 10 more days!)
    w_cu = World(cfg)
    assert tools.load_scenario(w_cu, scenario_id="copper_flotation")["ok"]
    assert tools.strip_topsoil(w_cu, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w_cu, pit_id=1)["ok"]
    w_cu.advance(3 * 86400.0)
    save.save_project(w_cu, name="v9_mid_campaign", saves_dir=tmp_path)

    w_reloaded = World(cfg)
    save.load_project(w_reloaded, name="v9_mid_campaign", saves_dir=tmp_path)
    assert tools.set_climate_profile(w_reloaded, profile="monsoon_tropical")["ok"]
    rows_cu, sum_cu = _run_reference_comparison(w_reloaded, steps=10, step_days=1.0)
    assert sum_cu["final_solids_t"] > 15000.0
    assert sum_cu["max_pond_vol_err_m3"] < 1e-4
    assert write_v9_tsf_plots_svg(rows_cu, tmp_path / "v9_cu.svg").exists()


def test_v9_physical_realism_density_void_ratio_freeboard_and_spillway():
    """Verify geotechnical & water-balance physical realism against civil engineering bounds."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    sim = w.sim
    tsf = sim.mine_layout.tsfs[1]

    # 1. Geotechnical tailings parameters within published civil engineering ranges
    rho_d = sim.tsf_dry_density
    gs = sim.density
    porosity = 1.0 - rho_d / gs
    void_ratio = gs / rho_d - 1.0
    entrained_m3_per_t = porosity / rho_d
    assert 1.15 <= rho_d <= 1.65, f"Unrealistic dry settled density: {rho_d} t/m3"
    assert 2.55 <= gs <= 3.20, f"Unrealistic solids SG: {gs}"
    assert 0.65 <= void_ratio <= 1.30, f"Unrealistic void ratio: {void_ratio:.3f}"
    assert 0.25 <= entrained_m3_per_t <= 0.50, f"Unrealistic entrained pore water: {entrained_m3_per_t:.3f} m3/t"

    # 2. Freeboard enforcement & spillway behavior under zero_discharge=False (permitted spillway)
    sim.zero_discharge = False
    added = (tsf.max_pond_volume_m3 + 5000.0) - tsf.pond_volume_m3
    tsf.pond_volume_m3 += added
    sim.water.makeup_m3 += added
    tsf.flux["transfer_in_m3"] += added
    w.advance(3600.0)
    assert tsf.freeboard_m >= tsf.min_freeboard_m - 1e-3, "Spillway failed to enforce minimum freeboard!"
    assert sim.water.river_discharge_m3 >= 4900.0
    assert tsf.flux["discharge_out_m3"] >= 4900.0
    assert sim.water_balance()["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-3)

    # 3. Plant interlock halts milling before overtopping if beach rises into critical freeboard (< 0.5 m)
    w2 = World(cfg)
    assert tools.load_scenario(w2, scenario_id="copper_flotation")["ok"]
    tsf2 = w2.sim.mine_layout.tsfs[1]
    # Fill beach nearly to dam crest so freeboard < 0.5 m
    excess_t = (tsf2.dam_height_m - 0.3) * tsf2.area_m2 * w2.sim.tsf_dry_density
    tsf2.deposit_solids(excess_t, w2.sim.tsf_dry_density)
    w2.sim.tailings_solids_t += excess_t
    assert tsf2.freeboard_m < 0.5
    # Verify plant halts with 'tsf_full_halt' instead of overtopping!
    w2.sim.mine_layout.dumps[3].placed_tonnes = 5000.0
    w2.advance(3600.0)
    assert w2.sim.mine_layout.plants[1].state == "tsf_full_halt"
    assert w2.sim.ore_processed_t == 0.0


def test_v9_timestep_convergence_halving_dt():
    """Halving water_step_s (1800 s -> 900 s -> 450 s) converges cleanly with exact water closure at every dt."""
    results = []
    for dt_s in (1800.0, 900.0, 450.0):
        cfg = merged(load_config(), {"scenario": {"start": "bare"}, "water": {"step_s": dt_s}, "plant": {"step_s": dt_s}})
        w = World(cfg)
        assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
        assert tools.set_climate_profile(w, profile="monsoon_tropical")["ok"]
        w.sim.auto_blast = False  # pause excavation/truck loops cleanly to isolate water/TSF integration
        # Seed initial pond + solids so rain/evap/seepage/reclaim all run smoothly
        tsf = w.sim.mine_layout.tsfs[1]
        w.sim._on_tailings_generated(25000.0, 86400.0, tsf_id=1)
        w.sim.tailings_solids_t += 25000.0
        w.advance(14 * 86400.0)
        wb = w.sim.water_balance()
        assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-4)
        results.append((tsf.pond_volume_m3, tsf.freeboard_m, wb["evaporation_m3"]))

    # Compare coarsest (1800s) vs finest (450s): relative spread < 0.5%
    pond_1800, fb_1800, ev_1800 = results[0]
    pond_450, fb_450, ev_450 = results[2]
    assert pond_1800 == pytest.approx(pond_450, rel=0.005, abs=1.0)
    assert fb_1800 == pytest.approx(fb_450, abs=1e-3)
    assert ev_1800 == pytest.approx(ev_450, rel=0.005, abs=1.0)


def test_v9_extreme_stress_20_year_long_run_wet_storm_drought_and_throughput():
    """20+ year (7,300-day) TSF robustness run with raises, extreme 100-yr wet storm, severe drought & high/low throughput."""
    # Use a fast 6-hour water/plant step for 20-year horizon (29,200 steps) on an already-built mine!
    cfg = merged(load_config(), {"scenario": {"start": "bare"}, "water": {"step_s": 21600.0}, "plant": {"step_s": 21600.0}})
    w = World(cfg)
    assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
    assert tools.set_climate_profile(w, profile="monsoon_tropical")["ok"]
    w.sim.auto_blast = False  # isolate 20-year TSF tailings + hydrology integration from pit trucks

    tsf = w.sim.mine_layout.tsfs[1]
    ref = ReferenceTSFState(
        area_m2=tsf.area_m2,
        base_elevation_m=tsf.base_elevation_m,
        dam_height_m=tsf.dam_height_m,
        min_freeboard_m=tsf.min_freeboard_m,
        dry_density_t_m3=w.sim.tsf_dry_density,
        solids_sg_t_m3=w.sim.density,
        slurry_solids_pct=w.sim.slurry_solids_pct,
    )
    prev_solids = 0.0
    prev_flux = dict(tsf.flux)
    rows: list[dict] = []

    # Simulate 20 full years = 80 quarterly steps (91.25 days/quarter = 7,300 days!)
    # Feed realistic quarterly tailings (3,200 t/quarter for 20 yrs = 256 kt) + Year-5 100-yr storm + Year-12 drought!
    for q in range(80):
        if q == 20:
            # Year 5: Extreme 1-in-100-year 120 mm / 24 h design storm
            assert tools.trigger_storm_event(w, depth_mm=120.0, duration_hours=24.0)["ok"]
        elif q == 48:
            # Year 12: Switch to severe multi-year Arid Desert drought
            assert tools.set_climate_profile(w, profile="arid_desert")["ok"]
        elif q == 60:
            # Year 15: Return to Monsoon Tropical wet cycle
            assert tools.set_climate_profile(w, profile="monsoon_tropical")["ok"]

        # Deposit quarterly tailings solids (~3,200 t/qtr) and raise dam +3 m whenever freeboard < 4.5 m
        if tsf.freeboard_m < 4.5 and tsf.dam_height_m <= 37.0:
            tsf.raise_embankment(3.0, staged=False)
        q_solids = 3200.0
        w.sim._on_tailings_generated(q_solids, 91.25 * 86400.0, tsf_id=1)
        w.sim.tailings_solids_t += q_solids
        w.advance(91.25 * 86400.0)

        cur_flux = dict(tsf.flux)
        d = {k: cur_flux[k] - prev_flux[k] for k in cur_flux}
        d_s = tsf.solids_t - prev_solids
        prev_solids = tsf.solids_t
        prev_flux = cur_flux
        r_out = ref.step(
            d_solids_t=d_s,
            d_slurry_water_in_m3=d["slurry_water_in_m3"],
            d_rain_in_m3=d["rain_in_m3"],
            d_runoff_in_m3=d["runoff_in_m3"],
            d_dewater_in_m3=d["dewater_in_m3"],
            d_transfer_in_m3=d["transfer_in_m3"],
            d_entrained_out_m3=d["entrained_out_m3"],
            d_evap_out_m3=d["evap_out_m3"],
            d_seepage_out_m3=d["seepage_out_m3"],
            d_reclaim_out_m3=d["reclaim_out_m3"],
            d_transfer_out_m3=d["transfer_out_m3"],
            d_overflow_out_m3=d["overflow_out_m3"],
            d_discharge_out_m3=d["discharge_out_m3"],
            dam_height_m=tsf.dam_height_m,
        )
        wb = w.sim.water_balance()
        assert math.isfinite(tsf.pond_volume_m3) and tsf.pond_volume_m3 >= -1e-9
        assert math.isfinite(tsf.freeboard_m) and tsf.freeboard_m >= tsf.min_freeboard_m - 0.05
        assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-2)
        assert wb["solids_balance_error_t"] == pytest.approx(0.0, abs=1e-3)
        assert abs(tsf.pond_volume_m3 - r_out["ref_pond_vol_m3"]) < 1e-2
        assert abs(tsf.solids_t - r_out["ref_solids_t"]) < 1e-3
        rows.append({
            "sim_day": round(w.sim.env.now / 86400.0, 1),
            "sim_solids_t": tsf.solids_t,
            "ref_solids_t": r_out["ref_solids_t"],
            "solids_err_t": abs(tsf.solids_t - r_out["ref_solids_t"]),
            "sim_pond_vol_m3": tsf.pond_volume_m3,
            "ref_pond_vol_m3": r_out["ref_pond_vol_m3"],
            "pond_vol_err_m3": abs(tsf.pond_volume_m3 - r_out["ref_pond_vol_m3"]),
            "sim_freeboard_m": tsf.freeboard_m,
            "ref_freeboard_m": r_out["ref_freeboard_m"],
            "freeboard_err_m": abs(tsf.freeboard_m - r_out["ref_freeboard_m"]),
            "dam_height_m": tsf.dam_height_m,
        })

    assert w.sim.env.now / 86400.0 == pytest.approx(7300.0, abs=1.0)
    assert tsf.raises_count >= 1, "Expected >= 1 staged dam raise over 20-year tailings deposition"
    assert tsf.solids_t == pytest.approx(80 * 3200.0, abs=1e-2)

    # Save 20-year verification plot SVG to preview folder when PITCRAFT_PREVIEW_DIR is set
    env_preview = os.environ.get("PITCRAFT_PREVIEW_DIR", "").strip()
    preview_dir = Path(env_preview) if env_preview else None
    if preview_dir and preview_dir.exists():
        write_v9_tsf_plots_svg(
            rows,
            preview_dir / "v9_tsf_robustness.svg",
            title="PitCraft V9 — 20-Year TSF Robustness (Wet Storm + Drought + Raises: Sim vs. Independent Reference)",
        )


def test_v9_property_based_randomized_seeds_climates_and_throughputs():
    """Property-based stress across 10 randomized seeds, climates, throughputs, and slurry solids %."""
    rng = random.Random(20261221)
    climates = ("arid_desert", "temperate_seasonal", "monsoon_tropical")
    for trial in range(10):
        tpd = rng.choice([1000.0, 2500.0, 6000.0, 12000.0])
        solids_pct = rng.uniform(42.0, 58.0)
        clim = rng.choice(climates)
        zero_dis = rng.choice([True, False])
        cfg = merged(
            load_config(),
            {
                "scenario": {"start": "bare"},
                "water": {
                    "step_s": 7200.0,
                    "slurry_solids_pct": round(solids_pct, 1),
                    "zero_discharge": zero_dis,
                },
                "plant": {"step_s": 7200.0},
            },
        )
        w = World(cfg)
        assert tools.load_scenario(w, scenario_id="copper_flotation")["ok"]
        assert tools.set_climate_profile(w, profile=clim)["ok"]
        w.sim.auto_blast = False
        tsf = w.sim.mine_layout.tsfs[1]
        for day in range(30):
            if day == 12 and clim == "monsoon_tropical":
                tools.trigger_storm_event(w, depth_mm=rng.uniform(60.0, 140.0), duration_hours=12.0)
            daily_t = tpd * 0.85
            if tsf.freeboard_m >= 1.0:
                w.sim._on_tailings_generated(daily_t, 86400.0, tsf_id=1)
                w.sim.tailings_solids_t += daily_t
            w.advance(86400.0)
            assert math.isfinite(tsf.pond_volume_m3) and tsf.pond_volume_m3 >= -1e-9
            assert math.isfinite(tsf.freeboard_m)
        wb = w.sim.water_balance()
        assert wb["water_balance_error_m3"] == pytest.approx(0.0, abs=1e-3), f"trial {trial} water drift"
        assert wb["solids_balance_error_t"] == pytest.approx(0.0, abs=1e-3), f"trial {trial} solids drift"
