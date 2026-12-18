"""Tests for Phase 4 Task 3: ore stockpiles, cutoff-based ore/waste routing, and gold balance."""
import pytest

from mine import tools
from mine.commands import run_command
from mine.config import load_config, merged
from mine.geology import TROY_OZ_G
from mine.haulage import MineSim
from mine.world import World


def _build_ore_mine(world: World, depth: float = 25.0):
    """Build a pit centred over Zone 1, plus a waste dump (2) and an ore stockpile (3) with roads."""
    z1 = world.sim.block_model.zones[0]
    cx = min(max(round(z1.cx), 80.0), 220.0)
    cy = min(max(round(z1.cy), 80.0), 320.0)
    pit_w, pit_l = 80.0, 80.0

    # Pit 1 over the main ore zone
    r = tools.propose_pit(world, cx=cx, cy=cy, width=pit_w, length=pit_l, depth=depth)
    assert r["ok"], r["message"]
    assert tools.confirm_build(world)["ok"]

    # Waste dump 1 to the east-north
    r = tools.propose_dump(world, x=350.0, y=240.0, width=100.0, length=100.0)
    assert r["ok"], r["message"]
    assert tools.confirm_build(world)["ok"]

    # Ore stockpile 2 to the east-south
    r = tools.propose_stockpile(world, x=350.0, y=60.0, width=80.0, length=80.0)
    assert r["ok"], r["message"]
    res_sp = tools.confirm_build(world)
    assert res_sp["ok"] and res_sp["kind"] == "ore"

    # Main haul road from pit east rim to waste dump west edge, with branch to ore stockpile
    rim_x = cx + pit_w / 2.0 + 5.0
    rim_y = cy
    branch_x = max(rim_x + 40.0, 290.0)
    assert tools.propose_haul_road(
        world, [[rim_x, rim_y], [branch_x, rim_y], [345.0, 290.0]]
    )["ok"]
    assert tools.confirm_build(world)["ok"]

    assert tools.propose_haul_road(
        world, [[branch_x, rim_y], [345.0, 100.0]]
    )["ok"]
    assert tools.confirm_build(world)["ok"]

    return 1, 1, 2


def test_ore_and_waste_routing_and_balances():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    world = World(cfg)
    pit_id, dump_id, sp_id = _build_ore_mine(world, depth=25.0)

    res = tools.assign_excavator(world, pit_id, dump_id, stockpile_id=sp_id)
    assert res["ok"], res["message"]
    assert res["stockpile_id"] == sp_id

    # Check mass, volume, and gold balance at several intermediate times during mining
    for hours in (6, 18, 36, 72):
        world.advance(hours * 3600)
        mb = world.sim.mass_balance()
        assert mb["error_t"] == pytest.approx(0.0, abs=1e-6)
        assert mb["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-6)
        assert mb["gold_balance_error_g"] == pytest.approx(0.0, abs=1e-6)
        assert mb["dumped_t"] == pytest.approx(mb["ore_dumped_t"] + mb["waste_dumped_t"], abs=1e-6)

    # Mine the whole pit out
    world.advance(20 * 24 * 3600)
    assert world.sim.pit.complete
    mb = world.sim.mass_balance()
    s = world.sim.stats()

    assert mb["on_trucks_t"] == pytest.approx(0.0, abs=1e-6)
    assert mb["gold_on_trucks_g"] == pytest.approx(0.0, abs=1e-6)
    assert mb["error_t"] == pytest.approx(0.0, abs=1e-6)
    assert mb["gold_balance_error_g"] == pytest.approx(0.0, abs=1e-6)
    assert mb["pit_volume_error_m3"] == pytest.approx(0.0, abs=1e-6)

    # Both ore and waste should have been routed to their respective pads
    waste_dump = world.layout.dumps[dump_id]
    stockpile = world.layout.dumps[sp_id]
    assert stockpile.placed_tonnes > 0.0
    assert waste_dump.placed_tonnes > 0.0
    assert stockpile.avg_grade_gt >= world.sim.cutoff_grade_gt
    assert waste_dump.avg_grade_gt < world.sim.cutoff_grade_gt

    # Loose volumes match tonnes / density * swell on both pads
    assert stockpile.placed_loose_m3 == pytest.approx(
        stockpile.placed_tonnes / world.sim.density * world.sim.swell, abs=0.05
    )
    assert waste_dump.placed_loose_m3 == pytest.approx(
        waste_dump.placed_tonnes / world.sim.density * world.sim.swell, abs=0.05
    )
    assert s["ore_gold_oz"] == pytest.approx(mb["gold_ore_g"] / TROY_OZ_G, abs=0.02)
    assert s["strip_ratio"] == pytest.approx(mb["waste_dumped_t"] / mb["ore_dumped_t"], abs=0.02)


def test_cutoff_grade_controls_ore_waste_split():
    # Very high cutoff -> 100% goes to waste dump
    cfg_hi = merged(load_config(), {"scenario": {"start": "bare"}})
    w_hi = World(cfg_hi)
    pid, did, sid = _build_ore_mine(w_hi, depth=20.0)
    assert tools.set_cutoff(w_hi, 20.0)["ok"]
    assert tools.assign_excavator(w_hi, pid, did, stockpile_id=sid)["ok"]
    w_hi.advance(10 * 24 * 3600)
    assert w_hi.sim.pit.complete
    assert w_hi.sim.ore_dumped_t == 0.0
    assert w_hi.sim.waste_dumped_t == pytest.approx(w_hi.sim.dumped_t, abs=1e-6)

    # Lower cutoff (0.5 g/t) routes more ore tonnes than higher cutoff (2.0 g/t)
    w_low = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    pid, did, sid = _build_ore_mine(w_low, depth=20.0)
    tools.set_cutoff(w_low, 0.5)
    tools.assign_excavator(w_low, pid, did, stockpile_id=sid)
    w_low.advance(10 * 24 * 3600)

    w_mid = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    pid, did, sid = _build_ore_mine(w_mid, depth=20.0)
    tools.set_cutoff(w_mid, 2.0)
    tools.assign_excavator(w_mid, pid, did, stockpile_id=sid)
    w_mid.advance(10 * 24 * 3600)

    assert w_low.sim.ore_dumped_t > w_mid.sim.ore_dumped_t > 0.0
    assert w_mid.layout.dumps[sid].avg_grade_gt > w_low.layout.dumps[sid].avg_grade_gt


def test_typed_stockpile_cutoff_and_assign_validation():
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    w.add_click(120.0, 200.0)
    assert "proposed pit" in run_command(w, "pit here 80 80 20").lower()
    run_command(w, "confirm")

    w.add_click(380.0, 280.0)
    assert "proposed dump" in run_command(w, "dump here 80 80").lower()
    run_command(w, "confirm")

    w.add_click(380.0, 100.0)
    assert "proposed ore stockpile" in run_command(w, "stockpile here 80 80").lower()
    run_command(w, "confirm")

    w.clear_clicks()
    for x, y in [(165.0, 200.0), (260.0, 200.0), (335.0, 280.0)]:
        w.add_click(x, y)
    run_command(w, "road")
    run_command(w, "confirm")

    # Assigning a waste dump as stockpile fails clearly
    bad = tools.assign_excavator(w, 1, 1, stockpile_id=1)
    assert bad["ok"] is False
    assert "not an ore stockpile" in bad["message"].lower()

    # Assigning stockpile before road reaches it fails clearly
    no_road = tools.assign_excavator(w, 1, 1, stockpile_id=2)
    assert no_road["ok"] is False
    assert "road" in no_road["message"].lower()

    # Connect branch road to stockpile 2 and assign via typed command
    w.clear_clicks()
    w.add_click(260.0, 200.0)
    w.add_click(335.0, 100.0)
    run_command(w, "road")
    run_command(w, "confirm")

    assert "1.2 g/t" in run_command(w, "cutoff 1.2")
    reply = run_command(w, "assign 1 1 2")
    assert "ore stockpile 2" in reply.lower()
    assert w.sim.active_stockpile_id == 2
    assert w.sim.cutoff_grade_gt == pytest.approx(1.2)


def test_phase1_demo_unchanged_with_gold_ledger():
    sim = MineSim(load_config())
    sim.run_for(10 * 24 * 3600)
    assert sim.pit.complete
    assert sim.dumped_t == pytest.approx(194_400, abs=0.01)
    assert sim.ore_dumped_t == 0.0
    mb = sim.mass_balance()
    assert mb["error_t"] == pytest.approx(0.0, abs=1e-6)
    assert mb["gold_balance_error_g"] == pytest.approx(0.0, abs=1e-6)
