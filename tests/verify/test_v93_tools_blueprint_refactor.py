"""Stage V93: Verify mine/tools_blueprint.py extraction & full re-export parity in mine/tools.py."""
from __future__ import annotations

from mine import tools, tools_blueprint
from mine.config import load_config
from mine.world import World


def test_v93_tools_blueprint_reexported_and_functional():
    expected = [
        "set_blueprint_mode",
        "blueprint_summary",
        "approve_blueprint",
        "remove_blueprint_task",
        "draft_blueprint_expansion",
        "reroute_haul_road",
        "reroute_water_pipe",
        "list_campaign_missions",
        "start_campaign_mission",
        "evaluate_campaign_mission",
        "set_geology_seed",
        "review_blueprint",
        "compare_scenarios",
        "snapshot_blueprint_plan",
        "compare_blueprint_plans",
    ]
    for name in expected:
        assert getattr(tools, name) is getattr(tools_blueprint, name)
        assert name in tools.TOOLS

    w = World(load_config())
    assert tools.set_blueprint_mode(w, enabled=True)["ok"]
    assert tools.snapshot_blueprint_plan(w, name="A")["ok"]
    cmp = tools.compare_blueprint_plans(w)
    assert cmp["ok"] and cmp["has_plan_a"]
    assert tools.list_campaign_missions(w)["ok"]
    assert tools.review_blueprint(w)["ok"]
