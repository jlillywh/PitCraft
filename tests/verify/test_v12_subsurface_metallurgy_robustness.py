"""Stage V12 — Subsurface 3D Resource Estimation, Ore-Domain Metallurgy & Drill-Infill Robustness.

Verifies:
1. Anisotropic 3D IDW drillhole interpolation convergence (4 -> 9 -> 25 holes),
   JORC/NI 43-101 classification progression (Insufficient -> Inferred -> Indicated -> Measured),
   and zero ground-truth leakage outside drilled search radius.
2. Grade-tonnage cutoff monotonicity and contained-metal reconciliation across all 4 deposit
   presets (gold, copper, iron, gold_copper) for both ground-truth and drilled IDW models.
3. Dynamic carving of mined blocks from the in-place 3D resource payload as pits deepen.
4. Ore-domain metallurgical penalties (sulfide Au on heap leach, oxide Cu on flotation,
   sub-spec diluted Fe beneficiation tailings & realized price discount) against independent
   hand calculations with exact metal conservation.
5. Polymetallic Au-Cu simultaneous dual-metal recovery and revenue reconciliation.
6. Seed-code round-trip encoding and bit-for-bit BlockModel determinism.
"""
from __future__ import annotations

import base64
import math

import numpy as np
import pytest

from mine import tools
from mine.config import load_config
from mine.geology import (
    DOMAIN_NAMES,
    BlockModel,
    decode_seed_code,
    encode_seed_code,
    grams_to_oz,
)
from mine.plant import ProcessingPlant, compute_economics
from mine.subsurface import build_orebody_payload
from mine.world import World


def _decode_f32(b64: str, shape: tuple[int, int, int]) -> np.ndarray:
    return np.frombuffer(base64.b64decode(b64), dtype="<f4").reshape(shape)


def _decode_u8(b64: str, shape: tuple[int, int, int]) -> np.ndarray:
    return np.frombuffer(base64.b64decode(b64), dtype=np.uint8).reshape(shape)


def _drill_grid(world: World, xs: list[float], ys: list[float], depth_m: float = 55.0) -> None:
    existing = {(round(dh.x, 1), round(dh.y, 1)) for dh in world.sim.mine_layout.drillholes.values()}
    for x in xs:
        for y in ys:
            key = (round(float(x), 1), round(float(y), 1))
            if key not in existing:
                world.sim.drill_hole(float(x), float(y), depth_m)
                existing.add(key)


def test_v12_idw_infill_convergence_and_resource_classification():
    """Infill drilling (0 -> 4 -> 9 -> 25 holes) must upgrade JORC class and reduce IDW RMSE."""
    cfg = load_config()
    cfg["scenario"]["start"] = "bare"
    cfg["geology"]["deposit"] = "gold"
    cfg["geology"]["difficulty"] = "easy"
    cfg["geology"]["seed"] = 101
    w = World(cfg)
    sim = w.sim
    bm = sim.block_model
    shape = (bm.nz, bm.ny, bm.nx)

    # 0 holes: strictly gated, zero ground-truth leakage
    p0 = build_orebody_payload(sim, source="drilled")
    assert p0["ready"] is False
    assert p0["holes_needed"] == 4
    assert p0["resource_class"] == "Insufficient data"
    g0 = _decode_f32(p0["grade_b64"], shape)
    assert float(g0.max()) == 0.0

    # Ground-truth reference grid
    p_true = build_orebody_payload(sim, source="true")
    g_true = _decode_f32(p_true["grade_b64"], shape)

    # Locate deposit center from zones so drill grids bracket the orebody
    cx = float(bm.zones[0].cx)
    cy = float(bm.zones[0].cy)
    span = 110.0

    def _grid_coords(n: int) -> tuple[list[float], list[float]]:
        xs = [float(np.clip(cx + dx, 20.0, bm.width_m - 20.0)) for dx in np.linspace(-span, span, n)]
        ys = [float(np.clip(cy + dy, 20.0, bm.length_m - 20.0)) for dy in np.linspace(-span, span, n)]
        return xs, ys

    # 2x2 = 4 holes -> Inferred
    xs2, ys2 = _grid_coords(2)
    _drill_grid(w, xs2, ys2)
    p4 = build_orebody_payload(sim, source="drilled")
    assert p4["ready"] is True
    assert p4["drillhole_count"] == 4
    assert p4["resource_class"] == "Inferred (early exploration)"
    g4 = _decode_f32(p4["grade_b64"], shape)
    f4 = _decode_u8(p4["flags_b64"], shape)
    sup4 = (f4 & 4) > 0
    # Zero leakage outside support radius
    assert float(g4[~sup4].max()) == 0.0 if (~sup4).any() else True

    # 3x3 = 9 holes -> Indicated (keep 4 corners + add 5 infill -> 9 total)
    xs3, ys3 = _grid_coords(3)
    _drill_grid(w, xs3, ys3)
    p9 = build_orebody_payload(sim, source="drilled")
    assert p9["drillhole_count"] == 9
    assert p9["resource_class"] == "Indicated (infill drilling)"
    g9 = _decode_f32(p9["grade_b64"], shape)
    sup9 = (_decode_u8(p9["flags_b64"], shape) & 4) > 0

    # 5x5 = 25 holes -> Measured
    xs5, ys5 = _grid_coords(5)
    _drill_grid(w, xs5, ys5)
    p25 = build_orebody_payload(sim, source="drilled")
    assert p25["drillhole_count"] == 25
    assert p25["resource_class"] == "Measured (dense grid)"
    g25 = _decode_f32(p25["grade_b64"], shape)
    sup25 = (_decode_u8(p25["flags_b64"], shape) & 4) > 0

    # Support coverage must expand monotonically with infill
    assert int(sup25.sum()) >= int(sup9.sum()) >= int(sup4.sum()) > 0

    # Evaluate RMSE across the drilled deposit footprint [cx±span, cy±span]
    xs_grid = (np.arange(bm.nx) + 0.5) * bm.block_xy
    ys_grid = (np.arange(bm.ny) + 0.5) * bm.block_xy
    box_xy = (np.abs(xs_grid[None, :] - cx) <= span) & (np.abs(ys_grid[:, None] - cy) <= span)
    eval_mask = np.broadcast_to(box_xy[None, :, :], shape)
    assert int(eval_mask.sum()) > 100
    rmse4 = float(np.sqrt(np.mean((g4[eval_mask] - g_true[eval_mask]) ** 2)))
    rmse9 = float(np.sqrt(np.mean((g9[eval_mask] - g_true[eval_mask]) ** 2)))
    rmse25 = float(np.sqrt(np.mean((g25[eval_mask] - g_true[eval_mask]) ** 2)))

    assert math.isfinite(rmse4) and math.isfinite(rmse9) and math.isfinite(rmse25)
    assert rmse25 < rmse9 < rmse4, (
        f"Expected strictly decreasing RMSE with infill: 4h={rmse4:.4f} > 9h={rmse9:.4f} > 25h={rmse25:.4f}"
    )


@pytest.mark.parametrize(
    ("deposit", "difficulty", "seed", "cutoffs"),
    [
        ("gold", "easy", 101, [0.4, 0.8, 1.5, 2.5]),
        ("copper", "easy", 404, [0.20, 0.35, 0.60, 1.00]),
        ("iron", "standard", 303, [40.0, 50.0, 56.0, 62.0]),
        ("gold_copper", "standard", 202, [0.4, 0.8, 1.4, 2.2]),
    ],
)
def test_v12_cutoff_grade_tonnage_monotonicity_all_commodities(
    deposit: str, difficulty: str, seed: int, cutoffs: list[float]
):
    """Raising cutoff grade must monotonically decrease ore tonnage and increase avg grade."""
    cfg = load_config()
    cfg["scenario"]["start"] = "bare"
    cfg["geology"]["deposit"] = deposit
    cfg["geology"]["difficulty"] = difficulty
    cfg["geology"]["seed"] = seed
    w = World(cfg)
    sim = w.sim
    bm = sim.block_model

    # Drill a 3x3 grid over primary zone so 'drilled' mode is also active
    cx, cy = float(bm.zones[0].cx), float(bm.zones[0].cy)
    xs = [float(np.clip(cx + d, 25.0, bm.width_m - 25.0)) for d in (-70.0, 0.0, 70.0)]
    ys = [float(np.clip(cy + d, 25.0, bm.length_m - 25.0)) for d in (-70.0, 0.0, 70.0)]
    _drill_grid(w, xs, ys)

    for src in ("true", "drilled"):
        prev_tonnes = float("inf")
        prev_grade = -1.0
        for co in cutoffs:
            payload = build_orebody_payload(sim, source=src, cutoff=co)
            s = payload["summary"]
            tonnes = float(s["in_place_tonnes"])
            grade = float(s["in_place_avg_grade"])
            metal = float(s["in_place_metal"])
            blocks = int(s["in_place_blocks"])

            assert tonnes >= 0.0 and math.isfinite(tonnes)
            assert grade >= 0.0 and math.isfinite(grade)
            assert metal >= 0.0 and math.isfinite(metal)
            assert tonnes <= prev_tonnes + 1e-6, f"{deposit}/{src} co={co}: tonnes increased {prev_tonnes} -> {tonnes}"

            if blocks > 0:
                assert grade >= co - 1e-2, f"{deposit}/{src} co={co}: avg grade {grade} < cutoff"
                assert grade >= prev_grade - 1e-2, f"{deposit}/{src} co={co}: grade dropped {prev_grade} -> {grade}"
                prev_grade = grade

            # Domain tonnage partition must sum to total in-place ore tonnes
            dom_sum = sum(float(s["domain_tonnes"][d]) for d in DOMAIN_NAMES)
            assert abs(dom_sum - tonnes) <= 1.0, f"Domain sum {dom_sum} != tonnes {tonnes}"

            # Contained metal must reconcile with tonnes * avg_grade (accounting for 3-decimal rounding)
            if bm.primary_element == "Au":
                expected_metal = grams_to_oz(tonnes * grade)
            else:
                expected_metal = tonnes * (grade / 100.0)
            tol = max(1.0, 0.005 * expected_metal)
            assert abs(metal - expected_metal) <= tol, (
                f"{deposit}/{src} co={co}: metal {metal} vs expected {expected_metal}"
            )
            prev_tonnes = tonnes


def test_v12_mined_blocks_carved_from_in_place_resource():
    """Excavating a pit must carve blocks out of the in-place 3D resource payload."""
    w = World(load_config())
    assert tools.load_scenario(w, scenario_id="gold_heap_leach")["ok"]
    assert tools.strip_topsoil(w, pit_id=1, simulated=False)["ok"]
    assert tools.strip_overburden(w, pit_id=1)["ok"]
    sim = w.sim
    bm = sim.block_model
    total_blocks = bm.nz * bm.ny * bm.nx

    before = build_orebody_payload(sim, source="true", include_mined=False)["summary"]
    assert before["total_in_place_blocks"] + before["mined_blocks"] == total_blocks

    # Advance 48 hours of active mining
    for _ in range(12):
        w.advance(4 * 3600.0)

    after_in_place = build_orebody_payload(sim, source="true", include_mined=False)["summary"]
    after_with_mined = build_orebody_payload(sim, source="true", include_mined=True)["summary"]

    assert after_in_place["total_in_place_blocks"] + after_in_place["mined_blocks"] == total_blocks
    assert after_in_place["mined_blocks"] > before["mined_blocks"], "Expected pit excavation to carve blocks"
    assert after_with_mined["in_place_blocks"] >= after_in_place["in_place_blocks"]


def test_v12_ore_domain_metallurgy_penalties_vs_hand_calc():
    """Verify Au heap-leach sulfide penalty, Cu flotation oxide penalty, and Fe silica dilution vs. hand calc."""
    cfg = load_config()
    fb = cfg["feedback"]
    ec = cfg["economics"]
    mismatch_frac = float(fb["domain_mismatch_frac"])
    iron_spec = float(fb["iron_spec_fe_pct"])
    iron_pen_max = float(fb["iron_dilution_price_penalty"])
    iron_price = float(ec["iron_price_usd_t"])

    # 1. Gold Heap Leach: Oxide (0.82) vs Refractory Sulfide (0.20)
    hl = ProcessingPlant(rect=(10, 10, 40, 40), throughput_tpd=8000.0, recovery=0.82, route="heap_leach")
    r_ox = hl.process_multi(
        2000.0,
        {"Au_g": 4000.0, "Cu_t": 0.0, "Fe_t": 0.0},
        {"overburden": 0.0, "oxide": 2000.0, "transition": 0.0, "sulfide": 0.0},
        dt_s=3600.0,
        mismatch_frac=mismatch_frac,
    )
    assert abs(r_ox["gold_recovered_g"] - 3280.0) < 1e-9
    assert abs(r_ox["gold_tailings_g"] - 720.0) < 1e-9
    assert r_ox["tailings_t"] == 0.0
    assert r_ox["generates_slurry"] is False
    assert hl.last_mismatch_kind == ""

    r_sul = hl.process_multi(
        2000.0,
        {"Au_g": 4000.0, "Cu_t": 0.0, "Fe_t": 0.0},
        {"overburden": 0.0, "oxide": 0.0, "transition": 0.0, "sulfide": 2000.0},
        dt_s=3600.0,
        mismatch_frac=mismatch_frac,
    )
    assert abs(r_sul["gold_recovered_g"] - 800.0) < 1e-9
    assert abs(r_sul["gold_tailings_g"] - 3200.0) < 1e-9
    assert hl.last_mismatch_kind == "gold_sulfide_on_heap"
    assert hl.last_mismatch_pct == 100.0
    assert abs(hl.gold_processed_g - (hl.gold_recovered_g + hl.gold_tailings_g)) < 1e-9

    # 2. Copper Flotation: Sulfide (0.88) vs Oxide (0.35)
    fl = ProcessingPlant(rect=(10, 10, 40, 40), throughput_tpd=6000.0, recovery=0.88, route="flotation")
    r_cu_sul = fl.process_multi(
        3000.0,
        {"Au_g": 0.0, "Cu_t": 24.0, "Fe_t": 0.0},
        {"overburden": 0.0, "oxide": 0.0, "transition": 0.0, "sulfide": 3000.0},
        dt_s=3600.0,
        mismatch_frac=mismatch_frac,
    )
    assert abs(r_cu_sul["cu_recovered_t"] - 21.12) < 1e-9
    assert abs(r_cu_sul["cu_tailings_t"] - 2.88) < 1e-9
    assert fl.last_mismatch_kind == ""

    r_cu_ox = fl.process_multi(
        3000.0,
        {"Au_g": 0.0, "Cu_t": 24.0, "Fe_t": 0.0},
        {"overburden": 0.0, "oxide": 3000.0, "transition": 0.0, "sulfide": 0.0},
        dt_s=3600.0,
        mismatch_frac=mismatch_frac,
    )
    assert abs(r_cu_ox["cu_recovered_t"] - 8.40) < 1e-9
    assert abs(r_cu_ox["cu_tailings_t"] - 15.60) < 1e-9
    assert fl.last_mismatch_kind == "copper_oxide_on_flotation"
    assert fl.last_mismatch_pct == 100.0
    assert abs(fl.cu_processed_t - (fl.cu_recovered_t + fl.cu_tailings_t)) < 1e-9

    # 3. Iron Beneficiation: Sub-spec 42% Fe dilution vs on-spec 58% Fe
    fe_sub = ProcessingPlant(rect=(10, 10, 40, 40), throughput_tpd=15000.0, recovery=0.90, route="beneficiation")
    ore_t = 5000.0
    fe_in_t = 0.42 * ore_t  # 2,100 t Fe (42.0% Fe < 52.0% spec)
    r_fe_sub = fe_sub.process_multi(
        ore_t,
        {"Au_g": 0.0, "Cu_t": 0.0, "Fe_t": fe_in_t},
        {"overburden": 0.0, "oxide": ore_t, "transition": 0.0, "sulfide": 0.0},
        dt_s=3600.0,
        iron_spec_fe_pct=iron_spec,
        iron_price_usd_t=iron_price,
        iron_penalty_max=iron_pen_max,
    )
    shortfall = min(1.0, (iron_spec - 42.0) / max(iron_spec * 0.4, 1.0))
    exp_tail_frac = min(0.50, 0.25 + 0.20 * shortfall)
    exp_fe_rec = fe_in_t * 0.90
    exp_penalty_usd = exp_fe_rec * iron_price * (iron_pen_max * shortfall)

    assert abs(r_fe_sub["fe_recovered_t"] - exp_fe_rec) < 1e-9
    assert abs(r_fe_sub["fe_tailings_t"] - (fe_in_t - exp_fe_rec)) < 1e-9
    assert abs(r_fe_sub["tailings_t"] - ore_t * exp_tail_frac) < 1e-6
    assert abs(fe_sub.iron_revenue_penalty_usd - exp_penalty_usd) < 1e-4
    assert fe_sub.last_mismatch_kind == "iron_low_grade_dilution"

    econ_sub = compute_economics(
        cfg,
        sim_time_s=3600.0,
        dug_t=ore_t,
        haul_tkm=1000.0,
        explosives_kg=1000.0,
        ore_processed_t=ore_t,
        gold_recovered_g=0.0,
        drilled_metres=0.0,
        fe_recovered_t=fe_sub.fe_recovered_t,
        iron_revenue_penalty_usd=fe_sub.iron_revenue_penalty_usd,
    )
    exp_fe_rev = exp_fe_rec * iron_price - exp_penalty_usd
    assert abs(econ_sub["fe_revenue_usd"] - exp_fe_rev) < 0.10

    # Contrast with on-spec 58% Fe: zero penalty, exact 0.25 tailings fraction
    fe_ok = ProcessingPlant(rect=(10, 10, 40, 40), throughput_tpd=15000.0, recovery=0.90, route="beneficiation")
    r_fe_ok = fe_ok.process_multi(
        ore_t,
        {"Au_g": 0.0, "Cu_t": 0.0, "Fe_t": 0.58 * ore_t},
        {"overburden": 0.0, "oxide": ore_t, "transition": 0.0, "sulfide": 0.0},
        dt_s=3600.0,
        iron_spec_fe_pct=iron_spec,
        iron_price_usd_t=iron_price,
        iron_penalty_max=iron_pen_max,
    )
    assert fe_ok.iron_revenue_penalty_usd == 0.0
    assert fe_ok.last_mismatch_kind == ""
    assert abs(r_fe_ok["tailings_t"] - ore_t * 0.25) < 1e-9


def test_v12_polymetallic_gold_copper_dual_metal_conservation():
    """Polymetallic Au-Cu flotation must close both Au and Cu ledgers and reconcile dual-metal revenue."""
    cfg = load_config()
    ec = cfg["economics"]
    fl = ProcessingPlant(rect=(20, 20, 40, 40), throughput_tpd=6000.0, recovery=0.88, route="flotation")

    ore_t = 4000.0
    au_in_g = 4800.0  # 1.2 g/t Au
    cu_in_t = 26.0    # 0.65% Cu
    domains = {"overburden": 0.0, "oxide": 0.0, "transition": 1600.0, "sulfide": 2400.0}  # 40% trn / 60% sul

    res = fl.process_multi(ore_t, {"Au_g": au_in_g, "Cu_t": cu_in_t, "Fe_t": 0.0}, domains, dt_s=3600.0)

    exp_r_au = 0.40 * 0.70 + 0.60 * 0.85  # 0.79
    exp_r_cu = 0.40 * 0.72 + 0.60 * 0.88  # 0.816
    exp_au_rec = au_in_g * exp_r_au
    exp_cu_rec = cu_in_t * exp_r_cu

    assert abs(res["gold_recovered_g"] - exp_au_rec) < 1e-9
    assert abs(res["gold_tailings_g"] - (au_in_g - exp_au_rec)) < 1e-9
    assert abs(res["cu_recovered_t"] - exp_cu_rec) < 1e-9
    assert abs(res["cu_tailings_t"] - (cu_in_t - exp_cu_rec)) < 1e-9
    assert abs(fl.gold_processed_g - (fl.gold_recovered_g + fl.gold_tailings_g)) < 1e-9
    assert abs(fl.cu_processed_t - (fl.cu_recovered_t + fl.cu_tailings_t)) < 1e-9

    econ = compute_economics(
        cfg,
        sim_time_s=3600.0,
        dug_t=ore_t,
        haul_tkm=2000.0,
        explosives_kg=800.0,
        ore_processed_t=ore_t,
        gold_recovered_g=fl.gold_recovered_g,
        cu_recovered_t=fl.cu_recovered_t,
        drilled_metres=0.0,
    )
    exp_au_rev = grams_to_oz(exp_au_rec) * float(ec["gold_price_usd_oz"])
    exp_cu_rev = exp_cu_rec * float(ec["copper_price_usd_t"])
    assert abs(econ["au_revenue_usd"] - exp_au_rev) < 0.05
    assert abs(econ["cu_revenue_usd"] - exp_cu_rev) < 0.05
    assert abs(econ["revenue_usd"] - (exp_au_rev + exp_cu_rev)) < 0.05


def test_v12_geology_seed_code_roundtrip_and_determinism():
    """Seed codes must round-trip cleanly and reproduce bit-for-bit identical 3D BlockModels."""
    for dep in ("gold", "gold_copper", "copper", "iron"):
        for diff in ("easy", "standard", "hard"):
            code = encode_seed_code(dep, diff, 777)
            parsed = decode_seed_code(code)
            assert parsed == {"deposit": dep, "difficulty": diff, "seed": 777}

    bm1 = BlockModel(500.0, 400.0, 100.0, deposit="gold_copper", difficulty="standard", seed=202)
    bm2 = BlockModel(500.0, 400.0, 100.0, deposit="gold_copper", difficulty="standard", seed=202)
    assert np.array_equal(bm1.grades["Au"], bm2.grades["Au"])
    assert np.array_equal(bm1.grades["Cu"], bm2.grades["Cu"])
    assert np.array_equal(bm1.domains, bm2.domains)
