"""Stage V108: Expanded unit coverage on mine/mentor.py finding rules & mine/optimize.py on flat & Valley DEMs."""
from __future__ import annotations

from mine.config import load_config
from mine.mentor import review_mine_blueprint
from mine.optimize import optimize_cutoff_grade, optimize_pit_shell, surface_k_grid
from mine.world import World
from mine import tools


def test_v108_mentor_review_detects_missing_links_and_scores_complete_layout_high():
    w = World(load_config())
    # Bare map -> Mentor returns ok=True with starter guidance
    rev_bare = review_mine_blueprint(w)
    assert rev_bare["ok"] is True and isinstance(rev_bare["findings"], list)

    # Partial layout (pit + plant without conveyor/pipeline/pond/tsf) -> triggers specific actionable findings
    assert tools.propose_pit(w, x=150.0, y=150.0, width=90.0, length=80.0, depth=20.0)["ok"]
    assert tools.confirm_build(w)["ok"]
    assert tools.propose_plant(w, x=200.0, y=280.0, width=65.0, length=45.0, route="cil", throughput_tpd=6000.0, recovery=0.92)["ok"]
    assert tools.confirm_build(w)["ok"]
    rev_part = review_mine_blueprint(w)
    assert rev_part["ok"] is True
    assert len(rev_part["findings"]) >= 2
    assert any(f.get("fix_action") for f in rev_part["findings"]), "Mentor findings must include actionable one-tap fix actions"

    # Full starter scenario -> Mentor score improves substantially
    assert tools.load_scenario(w, scenario_id="gold_heap_leach")["ok"]
    rev_full = review_mine_blueprint(w)
    assert rev_full["ok"] is True
    assert rev_full["score"] > rev_part["score"]
    assert rev_full["grade"] in ("A", "A+", "B", "B+")


def test_v108_optimize_pit_and_cutoff_across_commodities_and_valley_dem():
    cfg = load_config()
    for dep in ("gold", "copper", "iron"):
        w = World(cfg)
        assert tools.set_deposit(w, preset=dep)["ok"]
        bm = w.sim.block_model
        terr = w.sim.terrain
        pit_res = optimize_pit_shell(bm, w.cfg, cutoff_gt=w.sim.cutoff_grade_gt, max_depth_m=35.0, terrain=terr)
        starter = pit_res["starter_shell"]
        ult = pit_res["ultimate_shell"]
        assert starter["rect"][2] > 0 and ult["rect"][2] > 0
        assert ult["ore_tonnes"] >= starter["ore_tonnes"] - 1.0

        co_res = optimize_cutoff_grade(bm, w.cfg, pit_rect=tuple(ult["rect"]), depth_m=float(ult["depth_m"]), terrain=terr)
        assert len(co_res["curve"]) >= 4
        assert co_res["optimal_cutoff"] >= 0.0

    # Rolling Valley DEM terrain -> surface_k_grid returns non-uniform 2D array & optimizer succeeds cleanly
    w_dem = World(cfg)
    assert tools.load_dem(w_dem, "sample")["ok"]
    sk = surface_k_grid(w_dem.sim.block_model, w_dem.sim.terrain)
    assert sk is not None and sk.ndim == 2
    assert int(sk.max()) > int(sk.min()), "Rolling Valley DEM must produce variable surface k-indices"
    res_dem = optimize_pit_shell(w_dem.sim.block_model, w_dem.cfg, cutoff_gt=w_dem.sim.cutoff_grade_gt, max_depth_m=30.0, terrain=w_dem.sim.terrain)
    assert res_dem["ultimate_shell"]["rect"][2] > 0
