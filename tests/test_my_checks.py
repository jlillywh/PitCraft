"""The owner's own engineering checks.

Write a check the way you'd write a hand calculation: work out the expected
number from first principles, run the simulation, and compare. Any function
whose name starts with test_ in a file named test_*.py runs automatically,
both locally (python -m pytest) and on GitHub after every push.

Coding agents: do not edit or delete these to make a change pass.
"""
import pytest

from mine.config import load_config, merged
from mine.haulage import MineSim


def test_pit_design_tonnes():
    """80 m x 60 m x 15 m deep at 2.7 t/m3 = 194,400 t."""
    sim = MineSim(load_config())
    assert sim.pit.design_volume_m3 * sim.density == pytest.approx(80 * 60 * 15 * 2.7)


def test_whole_pit_ends_up_on_the_dump():
    """Run until the pit is finished: every tonne dug must be on the dump,
    and the dump's loose volume is bank volume x swell (1.30)."""
    sim = MineSim(load_config())
    sim.run_for(10 * 24 * 3600)  # 10 days is plenty
    assert sim.pit.complete
    assert sim.dumped_t == pytest.approx(194_400, abs=0.01)
    assert sim.dump.placed_loose_m3 == pytest.approx(80 * 60 * 15 * 1.30, abs=0.01)


def test_excavator_is_the_bottleneck_with_many_trucks():
    """Excavator limit = 4 passes x 22.43 t / (45 s spot + 4 x 30 s) = 1,957 t/h.
    With 10 trucks the mine should run within 5 % of that and never above it."""
    cfg = merged(load_config(), {"trucks": {"count": 10}})
    sim = MineSim(cfg)
    sim.run_for(8 * 3600)
    limit_tph = 4 * (12 * 0.9 / 1.30 * 2.7) / (45 + 4 * 30) * 3600
    tph = sim.dumped_t / 8
    assert tph <= limit_tph
    assert tph > 0.95 * limit_tph
