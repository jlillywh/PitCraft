import inspect

import numpy as np
import pytest

from mine import tools
from mine.commands import run_command
from mine.config import load_config
from mine.world import World

TOL = 1e-6


@pytest.fixture
def bare_world():
    return World(load_config())


# --- propose_pit checks -----------------------------------------------------
def test_propose_pit_validation_rejects_with_clear_messages(bare_world):
    # Missing or ambiguous coordinates
    r = tools.propose_pit(bare_world, width=50, length=50, depth=15)
    assert not r["ok"] and "corner" in r["message"].lower()

    r = tools.propose_pit(bare_world, x=50, y=50, cx=75, cy=75, width=50, length=50, depth=15)
    assert not r["ok"] and "not both" in r["message"].lower()

    # Size bounds: 10-400 m sides, 5-100 m depth
    r = tools.propose_pit(bare_world, x=50, y=50, width=9, length=50, depth=15)
    assert not r["ok"] and "10" in r["message"] and "400" in r["message"]

    r = tools.propose_pit(bare_world, x=50, y=50, width=401, length=50, depth=15)
    assert not r["ok"] and "400" in r["message"]

    r = tools.propose_pit(bare_world, x=50, y=50, width=50, length=50, depth=4)
    assert not r["ok"] and "5" in r["message"] and "100" in r["message"]

    r = tools.propose_pit(bare_world, x=50, y=50, width=50, length=50, depth=101)
    assert not r["ok"] and "100" in r["message"]

    # Outside map
    r = tools.propose_pit(bare_world, x=-10, y=50, width=50, length=50, depth=15)
    assert not r["ok"] and "outside" in r["message"].lower()

    r = tools.propose_pit(bare_world, x=460, y=50, width=50, length=50, depth=15)
    assert not r["ok"] and "outside" in r["message"].lower()

    assert bare_world.pending is None


def test_propose_pit_and_dump_overlap_rejected(bare_world):
    assert tools.propose_pit(bare_world, x=50, y=100, width=80, length=60, depth=15)["ok"]
    assert tools.confirm_build(bare_world)["ok"]

    # Pit overlapping pit 1
    r = tools.propose_pit(bare_world, x=100, y=120, width=60, length=60, depth=15)
    assert not r["ok"] and "overlap" in r["message"].lower() and "pit 1" in r["message"].lower()

    # Dump overlapping pit 1
    r = tools.propose_dump(bare_world, x=120, y=110, width=60, length=60, lift_height=10)
    assert not r["ok"] and "overlap" in r["message"].lower() and "pit 1" in r["message"].lower()

    # Valid dump adjacent (touching east edge at x=130 is OK)
    assert tools.propose_dump(bare_world, x=130, y=100, width=80, length=60, lift_height=10)["ok"]
    assert tools.confirm_build(bare_world)["ok"]

    # Pit overlapping dump 1
    r = tools.propose_pit(bare_world, cx=170, cy=130, width=40, length=40, depth=10)
    assert not r["ok"] and "overlap" in r["message"].lower() and "dump 1" in r["message"].lower()

    # Dump outside map
    r = tools.propose_dump(bare_world, cx=490, cy=200, width=40, length=40)
    assert not r["ok"] and "outside" in r["message"].lower()


def test_propose_haul_road_validation(bare_world):
    # Fewer than 2 points
    r = tools.propose_haul_road(bare_world, [[10, 10]])
    assert not r["ok"] and "2" in r["message"]

    # Outside map
    r = tools.propose_haul_road(bare_world, [[10, 10], [550, 10]])
    assert not r["ok"] and "outside" in r["message"].lower()

    # Build a pit at [80, 160] x [160, 220]
    assert tools.propose_pit(bare_world, x=80, y=160, width=80, length=60, depth=15)["ok"]
    assert tools.confirm_build(bare_world)["ok"]

    # Road crossing straight through pit
    r = tools.propose_haul_road(bare_world, [[40, 190], [200, 190]])
    assert not r["ok"] and "crosses pit 1" in r["message"].lower()

    # Road ending inside pit
    r = tools.propose_haul_road(bare_world, [[120, 190], [200, 190]])
    assert not r["ok"] and "crosses pit 1" in r["message"].lower()

    # Road clipping a pit corner
    r = tools.propose_haul_road(bare_world, [[70, 175], [95, 150]])
    assert not r["ok"] and "crosses pit 1" in r["message"].lower()

    # Road outside the pit succeeds
    r = tools.propose_haul_road(bare_world, [[165, 190], [300, 190]])
    assert r["ok"]


# --- proposals: pending, replace, cancel, confirm ---------------------------
def test_propose_cancel_and_replace_leaves_nothing(bare_world):
    # Confirm/cancel with nothing pending fail
    assert not tools.confirm_build(bare_world)["ok"]
    assert not tools.cancel_build(bare_world)["ok"]

    # First proposal
    r1 = tools.propose_pit(bare_world, cx=120, cy=190, width=80, length=60, depth=15)
    assert r1["ok"]
    assert bare_world.pending["type"] == "pit"
    assert bare_world.pending["rect"] == pytest.approx([80.0, 160.0, 80.0, 60.0])
    assert bare_world.layout.pits == {}  # not built yet

    # Invalid proposal does not clobber existing pending proposal
    assert not tools.propose_pit(bare_world, x=50, y=50, width=5, length=50, depth=15)["ok"]
    assert bare_world.pending["type"] == "pit"

    # Second valid proposal replaces the first
    r2 = tools.propose_dump(bare_world, x=300, y=100, width=100, length=80, lift_height=10)
    assert r2["ok"]
    assert bare_world.pending["type"] == "dump"

    # Cancel drops it and leaves nothing built
    rc = tools.cancel_build(bare_world)
    assert rc["ok"]
    assert bare_world.pending is None
    assert bare_world.layout.pits == {}
    assert bare_world.layout.dumps == {}
    assert bare_world.layout.roads.roads == {}


def test_propose_confirm_builds_and_terrain_unchanged_until_digging(bare_world):
    orig_heights = bare_world.sim.terrain.heights.copy()

    assert tools.propose_pit(bare_world, x=80, y=160, width=80, length=60, depth=15)["ok"]
    res_p = tools.confirm_build(bare_world)
    assert res_p["ok"] and res_p["id"] == 1
    assert bare_world.pending is None
    assert 1 in bare_world.layout.pits

    assert tools.propose_dump(bare_world, x=330, y=100, width=120, length=100, lift_height=10)["ok"]
    res_d = tools.confirm_build(bare_world)
    assert res_d["ok"] and res_d["id"] == 1
    assert 1 in bare_world.layout.dumps

    assert tools.propose_haul_road(bare_world, [[165, 190], [325, 150]])["ok"]
    res_r = tools.confirm_build(bare_world)
    assert res_r["ok"] and res_r["id"] == 1

    # Terrain must be completely unchanged until digging starts
    assert bare_world.sim.terrain.volume_change() == 0.0
    assert np.array_equal(bare_world.sim.terrain.heights, orig_heights)

    # Loading point is 5 m outside pit east edge nearest to first road end (165, 190)
    assert bare_world.layout.loading_points[1] == pytest.approx((165.0, 190.0))
    # Tip point is 5 m outside dump west edge nearest to road end (325, 150)
    assert bare_world.layout.tip_points[1] == pytest.approx((325.0, 150.0))


# --- assign_excavator & road proximity checks -------------------------------
def test_assign_excavator_requires_existing_ids_and_roads_within_20m(bare_world):
    # Non-existent pit/dump
    r = tools.assign_excavator(bare_world, 1, 1)
    assert not r["ok"] and "pit 1" in r["message"].lower()

    assert tools.propose_pit(bare_world, x=80, y=160, width=80, length=60, depth=15)["ok"]
    assert tools.confirm_build(bare_world)["ok"]

    r = tools.assign_excavator(bare_world, 1, 1)
    assert not r["ok"] and "dump 1" in r["message"].lower()

    assert tools.propose_dump(bare_world, x=330, y=100, width=120, length=100, lift_height=10)["ok"]
    assert tools.confirm_build(bare_world)["ok"]

    # No road at all -> says road is needed
    r = tools.assign_excavator(bare_world, 1, 1)
    assert not r["ok"] and "road" in r["message"].lower()

    # Road 25 m from pit (> 20 m) and 5 m from dump -> fails for pit
    assert tools.propose_haul_road(bare_world, [[185, 190], [325, 150]])["ok"]
    assert tools.confirm_build(bare_world)["ok"]
    r = tools.assign_excavator(bare_world, 1, 1)
    assert not r["ok"] and "road" in r["message"].lower() and "pit 1" in r["message"].lower()

    # Separate stub 10 m from pit (<= 20 m) but NOT connected to the first road
    assert tools.propose_haul_road(bare_world, [[170, 200], [170, 260]])["ok"]
    assert tools.confirm_build(bare_world)["ok"]
    r = tools.assign_excavator(bare_world, 1, 1)
    assert not r["ok"] and "no road connects" in r["message"].lower()
    # Loading point was placed 5 m outside pit east edge nearest to (170, 200) -> (165, 200)
    assert bare_world.layout.loading_points[1] == pytest.approx((165.0, 200.0))


def test_assign_excavator_works_across_t_junction_roads(bare_world):
    assert tools.propose_pit(bare_world, x=40, y=160, width=60, length=60, depth=15)["ok"]
    assert tools.confirm_build(bare_world)["ok"]
    assert tools.propose_dump(bare_world, x=350, y=160, width=100, length=80, lift_height=10)["ok"]
    assert tools.confirm_build(bare_world)["ok"]

    # Main east-west road south of pit/dump, plus two spurs joining mid-segment via T-junctions
    assert tools.propose_haul_road(bare_world, [[50, 100], [450, 100]])["ok"]
    assert tools.confirm_build(bare_world)["ok"]
    assert tools.propose_haul_road(bare_world, [[105, 190], [105, 105]])["ok"]
    assert tools.confirm_build(bare_world)["ok"]
    assert tools.propose_haul_road(bare_world, [[345, 190], [345, 105]])["ok"]
    assert tools.confirm_build(bare_world)["ok"]

    r = tools.assign_excavator(bare_world, 1, 1)
    assert r["ok"]
    # Hand-computed route: (105,190)->(105,100) [90 m] + (105,100)->(345,100) [240 m] + (345,100)->(345,190) [90 m] = 420 m
    assert r["route_length_m"] == pytest.approx(420.0)


# --- full flow: pit -> dump -> road -> assign -> run 2 h --------------------
def test_full_flow_pit_dump_road_assign_run_2h_mass_balance(bare_world):
    assert tools.propose_pit(bare_world, cx=120, cy=190, width=80, length=60, depth=15)["ok"]
    assert tools.confirm_build(bare_world)["ok"]

    assert tools.propose_dump(bare_world, cx=390, cy=150, width=120, length=100, lift_height=10)["ok"]
    assert tools.confirm_build(bare_world)["ok"]

    assert tools.propose_haul_road(bare_world, [[165, 190], [250, 220], [325, 150]])["ok"]
    assert tools.confirm_build(bare_world)["ok"]

    assert bare_world.sim.terrain.volume_change() == 0.0

    r = tools.assign_excavator(bare_world, 1, 1)
    assert r["ok"]
    assert bare_world.sim.ready
    assert bare_world.sim.active_trucks == bare_world.cfg["trucks"]["count"]

    assert tools.start(bare_world)["ok"]
    assert bare_world.running
    bare_world.advance(2 * 3600.0)

    sim = bare_world.sim
    mb = sim.mass_balance()
    assert sim.loads_dumped > 0
    assert mb["dug_t"] > 0
    assert mb["dumped_t"] > 0
    assert abs(mb["error_t"]) < TOL

    pit = bare_world.layout.pits[1]
    dump = bare_world.layout.dumps[1]
    pit_removed = -sim.terrain.volume_change(pit.cells)
    dump_added = sim.terrain.volume_change(dump.cells)
    assert pit_removed * sim.density == pytest.approx(mb["dug_t"], abs=1e-4)
    assert dump_added == pytest.approx(mb["dumped_t"] / sim.density * sim.swell, abs=1e-4)


# --- control tools, describe_mine, TOOL_SPECS -------------------------------
def test_control_tools_and_describe_mine(bare_world):
    desc0 = tools.describe_mine(bare_world)
    assert desc0["ok"]
    assert "Pits: none" in desc0["message"]
    assert "unassigned" in desc0["message"]

    # set_fleet on bare unassigned world rejects > 0 and rejects out of bounds
    assert not tools.set_fleet(bare_world, 3)["ok"]
    assert not tools.set_fleet(bare_world, -1)["ok"]
    assert not tools.set_fleet(bare_world, 51)["ok"]
    assert tools.set_fleet(bare_world, 0)["ok"]

    assert tools.start(bare_world)["ok"] and bare_world.running
    assert tools.pause(bare_world)["ok"] and not bare_world.running
    sp = tools.set_speed(bare_world, 120)
    assert sp["ok"] and bare_world.speed == 120.0
    st = tools.status(bare_world)
    assert st["ok"] and "dug" in st["message"]

    # Build a pit and verify describe_mine reports pending then built
    assert tools.propose_pit(bare_world, x=50, y=50, width=60, length=40, depth=10)["ok"]
    assert "Pending: pit" in tools.describe_mine(bare_world)["message"]
    assert tools.confirm_build(bare_world)["ok"]
    desc1 = tools.describe_mine(bare_world)["message"]
    assert "pit 1" in desc1 and "60x40x10" in desc1 and "Pending" not in desc1


def test_tool_specs_match_callable_tools():
    expected_names = {
        "propose_pit",
        "propose_dump",
        "propose_stockpile",
        "propose_paf_dump",
        "propose_topsoil_stockpile",
        "propose_plant",
        "propose_tsf",
        "propose_haul_road",
        "propose_auto_roads",
        "propose_conveyor",
        "propose_pipeline",
        "propose_water_pond",
        "propose_channel",
        "propose_water_pipe",
        "propose_pump",
        "confirm_build",
        "cancel_build",
        "assign_excavator",
        "set_cutoff",
        "set_plant_rate",
        "set_budget",
        "buy_equipment",
        "buy_upgrade",
        "economics_summary",
        "set_dewatering",
        "set_ard_treatment",
        "set_climate",
        "water_balance_summary",
        "set_fleet",
        "start",
        "pause",
        "restart_simulation",
        "reset_mine",
        "set_speed",
        "status",
        "describe_mine",
        "blast",
        "blast_strip",
        "strip_topsoil",
        "strip_overburden",
        "set_auto_blast",
        "drill",
        "drill_grid",
        "exploration_summary",
        "load_dem",
        "set_deposit",
        "set_display",
        "control_camera",
        "modify_pit",
        "pushback_pit",
        "set_water_setpoint",
        "raise_tsf_dam",
        "expand_dump_capacity",
        "expand_dump_footprint",
        "preview_modification",
        "toggle_pump",
        "set_climate_profile",
        "trigger_storm_event",
        "load_scenario",
        "rehabilitate_dump",
        "set_shift_availability",
        "closure_economics_summary",
        "set_blueprint_mode",
        "blueprint_summary",
        "approve_blueprint",
        "remove_blueprint_task",
        "draft_blueprint_expansion",
        "reroute_haul_road",
        "reroute_water_pipe",
        "set_geology_seed",
        "list_campaign_missions",
        "start_campaign_mission",
        "evaluate_campaign_mission",
        "set_powder_factor",
        "optimize_pit_and_cutoff",
        "set_dispatch_mode",
        "review_blueprint",
        "snapshot_blueprint_plan",
        "compare_blueprint_plans",
        "compare_scenarios",
        "trigger_market_event",
        "respond_market_event",
        "set_news_events",
        "engineering_tutor",
        "message_developer",
    }
    spec_names = [s["name"] for s in tools.TOOL_SPECS]
    assert set(spec_names) == expected_names
    assert len(spec_names) == len(expected_names)
    assert set(tools.TOOLS.keys()) == expected_names

    for spec in tools.TOOL_SPECS:
        assert isinstance(spec["description"], str) and spec["description"].strip()
        schema = spec["input_schema"]
        assert schema["type"] == "object"
        assert isinstance(schema["properties"], dict)
        assert isinstance(schema["required"], list)

        fn = tools.TOOLS[spec["name"]]
        params = list(inspect.signature(fn).parameters.keys())
        assert params[0] == "world"
        fn_kwargs = set(params[1:])
        assert set(schema["properties"].keys()).issubset(fn_kwargs)
        assert set(schema["required"]).issubset(set(schema["properties"].keys()))


# --- typed commands: pit here, road, confirm, cancel, assign ----------------
def test_typed_commands_full_flow(bare_world):
    # Without clicks, pit here and road fail cleanly
    assert "click" in run_command(bare_world, "pit here 100 80 20").lower()
    assert "2" in run_command(bare_world, "road")

    # Click a point -> pit here 100 80 20 uses last clicked point as centre
    bare_world.clicks.append([100.0, 200.0])
    bare_world.clicks.append([120.0, 190.0])
    reply = run_command(bare_world, "pit here 100 80 20")
    assert "proposed pit" in reply.lower()
    assert bare_world.pending["rect"] == pytest.approx([70.0, 150.0, 100.0, 80.0])
    assert bare_world.pending["depth"] == pytest.approx(20.0)

    # Cancel drops it
    assert "cancelled" in run_command(bare_world, "cancel").lower()
    assert bare_world.pending is None
    assert bare_world.layout.pits == {}

    # Re-propose and confirm
    run_command(bare_world, "pit here 100 80 20")
    assert "built pit 1" in run_command(bare_world, "confirm").lower()
    assert 1 in bare_world.layout.pits

    # Build dump via tool
    assert tools.propose_dump(bare_world, x=340, y=140, width=100, length=100, lift_height=10)["ok"]
    assert "built dump 1" in run_command(bare_world, "confirm").lower()

    # Road uses all clicked points
    bare_world.clicks = [[175.0, 190.0], [250.0, 200.0], [335.0, 190.0]]
    assert "proposed haul road" in run_command(bare_world, "road").lower()
    assert "built haul road 1" in run_command(bare_world, "confirm").lower()

    # Assign 1 1 via typed command, start and advance 2 h
    assert "assigned excavator" in run_command(bare_world, "assign 1 1").lower()
    run_command(bare_world, "start")
    run_command(bare_world, "advance 2 h")
    assert bare_world.sim.loads_dumped > 0
    assert abs(bare_world.sim.mass_balance()["error_t"]) < TOL


def test_agent_phrases_still_unknown_to_typed_parser(bare_world):
    # Ensure natural-language phrases from Task 6/7 fall through as Unknown command
    assert run_command(bare_world, "pit here").startswith("Unknown command")
    assert run_command(bare_world, "road along these").startswith("Unknown command")
    assert run_command(bare_world, "assign").startswith("Unknown command")
