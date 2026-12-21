"""Stage V11 — Geotechnical Slope Stability, Wall FoS & Pit Pushback Robustness Verification.

Verifies:
  1. Independent Culmann / Mohr-Coulomb planar wedge hand calculation vs mine/geotech.py.
  2. Monotonic geotechnical invariants across batter angle, berm width, depth & pore-water pressure (ru).
  3. Live Wall FoS safety interlock (halts over-steep wet pit, resumes cleanly after slope flattening + dewatering).
  4. Mid-run lateral pit pushbacks across all 4 cardinal directions conserving pit bank volume & mass balance.
"""
from __future__ import annotations

import math

import pytest

from mine import tools
from mine.config import load_config, merged
from mine.geotech import culmann_fos, evaluate_pit_stability, overall_slope_angle_deg
from mine.world import World


def _hand_culmann_fos(h: float, alpha_deg: float, c_kpa: float, phi_deg: float, gamma: float, ru: float) -> float:
    """Independent plain-Python Culmann planar-wedge Factor of Safety (zero mine/ imports)."""
    p = math.radians(phi_deg)
    def _w(a_deg: float) -> float:
        a = math.radians(a_deg)
        b = math.radians(min(0.5 * (a_deg + phi_deg), a_deg - 0.5))
        cot_b = 1.0 / math.tan(b)
        cot_a = 0.0 if abs(a_deg - 90.0) <= 1e-9 else 1.0 / math.tan(a)
        w_kn = 0.5 * gamma * h * h * max(cot_b - cot_a, 1e-6)
        L = h / math.sin(b)
        return (c_kpa * L + w_kn * math.cos(b) * (1.0 - ru) * math.tan(p)) / max(w_kn * math.sin(b), 1e-6)
    if alpha_deg <= phi_deg + 0.5:
        ab = min(89.5, phi_deg + 0.5)
        extra = max(0.0, (1.0 - ru) * math.tan(p) * (1.0 / max(math.tan(math.radians(alpha_deg)), 1e-4) - 1.0 / max(math.tan(math.radians(ab)), 1e-4)))
        return round(min(9.99, _w(ab) + extra), 2)
    return round(min(9.99, _w(alpha_deg)), 2)


def test_v11_independent_culmann_mohr_coulomb_hand_calculation():
    """Verify overall slope angle and Culmann FoS match independent hand calculations to < 0.02."""
    # Case 1: Standard stepped pit (5 m bench, 70 deg batter, 4 m berm)
    hand_sb = 5.0 / math.tan(math.radians(70.0)) + 4.0
    hand_osa = math.degrees(math.atan2(5.0, hand_sb))
    assert overall_slope_angle_deg(5.0, 70.0, 4.0) == pytest.approx(hand_osa, abs=1e-4)

    # Case 2: Steep 40 m wall (85 deg batter, 0.5 m berm) with c=35 kPa, phi=34 deg, ru=0.25
    osa_steep = overall_slope_angle_deg(5.0, 85.0, 0.5)
    hand_fos = _hand_culmann_fos(40.0, osa_steep, 35.0, 34.0, 26.5, 0.25)
    assert culmann_fos(40.0, osa_steep, 35.0, 34.0, 26.5, 0.25) == pytest.approx(hand_fos, abs=0.01)

    # Case 3: Gentle slope (alpha <= phi)
    hand_gentle = _hand_culmann_fos(25.0, 28.0, 24.0, 32.0, 26.5, 0.05)
    assert culmann_fos(25.0, 28.0, 24.0, 32.0, 26.5, 0.05) == pytest.approx(hand_gentle, abs=0.01)


def test_v11_monotonic_geotechnical_invariants_across_geometry_and_pore_pressure():
    """Flatter batter, wider berm, and lower pore pressure (dewatering ON) monotonically improve FoS."""
    # 1. Batter angle sweep (50 deg -> 85 deg): steeper wall lowers or holds FoS
    prev = 10.0
    for bat in (50.0, 60.0, 70.0, 80.0, 85.0):
        st = evaluate_pit_stability(depth_m=35.0, bench_height_m=5.0, batter_angle_deg=bat, berm_width_m=2.0)
        assert math.isfinite(st["wall_fos"]) and st["wall_fos"] > 0.0
        assert st["wall_fos"] <= prev + 1e-6
        prev = st["wall_fos"]

    # 2. Berm width sweep (0 m -> 10 m): wider berm raises or holds FoS
    prev = 0.0
    for berm in (0.0, 2.0, 4.0, 6.0, 10.0):
        st = evaluate_pit_stability(depth_m=35.0, bench_height_m=5.0, batter_angle_deg=75.0, berm_width_m=berm)
        assert st["wall_fos"] >= prev - 1e-6
        prev = st["wall_fos"]

    # 3. Dewatering & pit flooding pore-pressure response
    dry_on = evaluate_pit_stability(depth_m=35.0, bench_height_m=5.0, batter_angle_deg=75.0, berm_width_m=2.0, dewatering_on=True, pit_water_m3=0.0)
    wet_off = evaluate_pit_stability(depth_m=35.0, bench_height_m=5.0, batter_angle_deg=75.0, berm_width_m=2.0, dewatering_on=False, pit_water_m3=8000.0)
    assert dry_on["wall_fos"] > wet_off["wall_fos"]
    assert wet_off["pore_pressure_ru"] > dry_on["pore_pressure_ru"]


def test_v11_live_wall_fos_interlock_halts_steep_wet_pit_and_resumes_after_slope_flattening():
    """Over-steep wet pit triggers Wall FoS critical halt; flattening slopes + dewatering restores safe mining."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.propose_pit(w, x=150, y=150, width=90, length=80, depth=45, batter_angle_deg=88.0, berm_width_m=0.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_dump(w, x=320, y=150, width=90, length=80, lift_height=10)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_haul_road(w, points=[[245, 190], [315, 190]])["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=1)["ok"]
    assert tools.set_dewatering(w, on=False)["ok"]
    w.sim.water.pit_water_m3 = 12000.0
    w.sim.water.makeup_m3 += 12000.0

    # Steep 88 deg, 0 m berm, 45 m deep wet pit -> unstable FoS (< 1.10), interlock halts digging!
    snap_crit = w.sim.snapshot()["stats"]
    assert snap_crit["wall_fos"] < 1.10
    assert snap_crit["stability_status"] == "unstable"
    w.advance(4 * 3600.0)
    assert w.sim.dug_t == 0.0, "Excavator should remain halted while pit wall FoS is critical!"

    # Flatten slope (60 deg batter, 6 m berm) + turn dewatering ON -> safe FoS (>= 1.30), mining resumes!
    r_mod = tools.modify_pit(w, pit_id=1, batter_angle_deg=60.0, berm_width_m=6.0)
    assert r_mod["ok"], r_mod
    assert tools.set_dewatering(w, on=True)["ok"]
    w.sim.water.pit_water_m3 = 0.0
    snap_safe = w.sim.snapshot()["stats"]
    assert snap_safe["wall_fos"] >= 1.30
    assert snap_safe["stability_status"] == "safe"
    w.advance(12 * 3600.0)
    assert w.sim.dug_t > 5000.0
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)


@pytest.mark.parametrize("direction,expand_m", [("north", 12.0), ("south", 10.0), ("east", 15.0), ("west", 10.0)])
def test_v11_mid_run_pit_pushback_conserves_bank_volume_and_mass(direction: str, expand_m: float):
    """Lateral pushbacks in all 4 cardinal directions preserve exact pit bank-volume & mass balance."""
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    assert tools.propose_pit(w, x=150, y=150, width=80, length=70, depth=20)["ok"] and tools.confirm_build(w)["ok"]
    if direction == "east":
        # Place dump & haul road to the west so the east side is clear for pushback
        assert tools.propose_dump(w, x=20, y=150, width=80, length=70, lift_height=10)["ok"] and tools.confirm_build(w)["ok"]
        assert tools.propose_haul_road(w, points=[[145, 185], [105, 185]])["ok"] and tools.confirm_build(w)["ok"]
    else:
        assert tools.propose_dump(w, x=340, y=150, width=90, length=80, lift_height=10)["ok"] and tools.confirm_build(w)["ok"]
        assert tools.propose_haul_road(w, points=[[235, 185], [335, 185]])["ok"] and tools.confirm_build(w)["ok"]
    assert tools.assign_excavator(w, pit_id=1, dump_id=1)["ok"]
    w.advance(8 * 3600.0)

    pit = w.sim.mine_layout.pits[1]
    vol_before = pit.design_volume_m3
    r_pb = tools.pushback_pit(w, pit_id=1, direction=direction, expand_m=expand_m)
    assert r_pb["ok"], r_pb
    assert pit.design_volume_m3 > vol_before
    w.advance(8 * 3600.0)

    assert (
        pit.in_situ_m3 + pit.blasted_in_place_m3 + pit.removed_bank_m3 + pit.topsoil_stripped_m3
    ) == pytest.approx(pit.design_volume_m3, abs=1e-2)
    assert w.sim.mass_balance()["error_t"] == pytest.approx(0.0, abs=1e-5)
