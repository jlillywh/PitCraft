"""Load PitCraft configuration from pitcraft.toml.

All tunable values live in the TOML file; this module only reads it and
offers a few derived quantities so the formulas sit in one place.
"""
from __future__ import annotations

import copy
import tomllib
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parent.parent / "pitcraft.toml"


def load_config(path: Path | str | None = None) -> dict:
    """Return the configuration as a plain nested dict (a fresh copy each call)."""
    with open(path or CONFIG_PATH, "rb") as f:
        return tomllib.load(f)


def bucket_payload_t(cfg: dict) -> float:
    """Tonnes per excavator pass: loose bucket volume -> bank volume -> tonnes."""
    ex, mat = cfg["excavator"], cfg["material"]
    loose_m3 = ex["bucket_m3"] * ex["fill_factor"]
    return loose_m3 / mat["swell_factor"] * mat["bank_density_t_m3"]


def kmh_to_ms(v_kmh: float) -> float:
    return v_kmh / 3.6


def merged(cfg: dict, overrides: dict | None) -> dict:
    """Deep-merge overrides into a copy of cfg (used by tests and commands)."""
    out = copy.deepcopy(cfg)
    for section, values in (overrides or {}).items():
        if isinstance(values, dict):
            out.setdefault(section, {}).update(values)
        else:
            out[section] = values
    return out
