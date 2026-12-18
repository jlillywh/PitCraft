import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pitcraft.settings")

from mine.config import load_config, merged  # noqa: E402


@pytest.fixture
def cfg():
    """The real config file with demo scenario, so Phase 1 tests are unaffected."""
    return merged(load_config(), {"scenario": {"start": "demo"}})


@pytest.fixture
def small_cfg(cfg):
    """A small, fast scenario: 20 x 20 x 10 m pit, short straight route."""
    return merged(cfg, {
        "terrain": {"width_m": 200, "length_m": 100},
        "pit": {"x_m": 10, "y_m": 40, "width_m": 20, "length_m": 20, "depth_m": 10, "bench_height_m": 5},
        "dump": {"x_m": 140, "y_m": 30, "width_m": 40, "length_m": 40, "lift_height_m": 10},
        "haul_route": {"points_m": [[35, 50], [135, 50]]},
        "trucks": {"count": 1},
    })
