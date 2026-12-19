"""The running world: one MineSim plus play/pause and speed, behind a lock.

The browser polls /api/tick with the real seconds elapsed; the world advances
the simulation by real_dt * speed when running. Commands (typed now, agent
tool calls in Phase 2) go through mine.commands, which calls the methods here.
"""
from __future__ import annotations

import base64
import math
import threading


from .config import load_config, merged
from .haulage import MineSim
from .layout import MineLayout
from .subsurface import build_orebody_payload
from .terrain import Terrain

MAX_CLICKS = 10


class World:
    def __init__(self, cfg: dict | None = None):
        self.base_cfg = cfg or load_config()
        self.lock = threading.RLock()
        self.overrides: dict = {}
        self.scenario = 0
        self.display: dict = {
            "show_drillholes": True,
            "show_drillhole_labels": False,
            "show_labels": False,
            "subsurface_open": False,
            "corelog_open": False,
            "ground_opacity": 0.30,
            "wireframe": False,
            "collapse_dashboard": False,
            "collapse_toolbar": False,
            "collapse_console": False,
        }
        self._ui_actions: list[dict] = []
        self.reset()

    @property
    def layout(self) -> MineLayout:
        return self.sim.mine_layout

    def reset(self, overrides: dict | None = None) -> None:
        with self.lock:
            if overrides is not None:
                for section, values in overrides.items():
                    self.overrides.setdefault(section, {}).update(values)
            self.cfg = merged(self.base_cfg, self.overrides)
            start_mode = self.cfg.get("scenario", {}).get("start", "bare")
            if start_mode == "demo":
                self.sim = MineSim(self.cfg)
            elif start_mode == "bare":
                terrain = Terrain.from_config(self.cfg)
                layout = MineLayout.from_config(self.cfg)
                self.sim = MineSim.from_layout(self.cfg, terrain, layout)
            else:
                raise ValueError(f"Unknown scenario.start mode: {start_mode!r}")
            self.running = False
            self.speed = float(self.cfg["simulation"]["default_speed"])
            self.pending: dict | None = None
            self.clicks: list[list[float]] = []
            self.agent_history: list[dict] = []
            self.scenario += 1

    def set_speed(self, speed: float) -> float:
        with self.lock:
            hi = float(self.cfg["simulation"]["max_speed"])
            self.speed = min(max(float(speed), 0.1), hi)
            return self.speed

    def add_click(self, x: float, y: float) -> list[list[float]]:
        """Append a clicked [x, y] map coordinate, keeping only the last MAX_CLICKS."""
        px, py = float(x), float(y)
        if not (math.isfinite(px) and math.isfinite(py)):
            raise ValueError("x and y must be finite numbers")
        with self.lock:
            self.clicks.append([px, py])
            if len(self.clicks) > MAX_CLICKS:
                self.clicks = self.clicks[-MAX_CLICKS:]
            return [list(p) for p in self.clicks]

    def clear_clicks(self) -> list[list[float]]:
        """Clear all stored clicked map points."""
        with self.lock:
            self.clicks.clear()
            return []

    def tick(self, real_dt: float) -> dict:
        with self.lock:
            if self.running:
                dt = min(max(real_dt, 0.0), 1.0) * self.speed
                self.sim.run_for(min(dt, self.cfg["simulation"]["max_step_s"]))
            return self.state()

    def advance(self, sim_seconds: float) -> None:
        """Jump ahead by sim time regardless of play/pause (the 'advance' command)."""
        with self.lock:
            step = self.cfg["simulation"]["max_step_s"]
            left = sim_seconds
            while left > 0:
                self.sim.run_for(min(step, left))
                left -= step

    def queue_ui_action(self, action: dict) -> None:
        """Queue a one-shot UI/camera command for the browser to consume on next tick."""
        with self.lock:
            self._ui_actions.append(dict(action))
            if len(self._ui_actions) > 10:
                self._ui_actions = self._ui_actions[-10:]

    def state(self) -> dict:
        snap = self.sim.snapshot()
        actions = list(self._ui_actions)
        self._ui_actions.clear()
        snap.update(
            running=self.running,
            speed=self.speed,
            scenario=self.scenario,
            pending=self.pending,
            clicks=[list(p) for p in self.clicks],
            display=dict(self.display),
            ui_actions=actions,
        )
        return snap

    def full_state(self) -> dict:
        """Everything the browser needs to (re)build the scene."""
        with self.lock:
            t = self.sim.terrain
            self.sim.terrain.pop_dirty()  # the whole grid is sent; drop pending diffs
            self.sim.terrain.pop_blasted_dirty()
            return {
                "scenario": self.scenario,
                "terrain": {
                    "nx": t.nx, "ny": t.ny, "cell": t.cell,
                    "z_ref": float(t.original.min()),
                    "dem_path": str(self.cfg["terrain"].get("dem_path", "") or ""),
                    # little-endian float32, row-major heights[j, i], base64 encoded
                    "heights_b64": base64.b64encode(t.flat.astype("<f4").tobytes()).decode("ascii"),
                    "original_b64": base64.b64encode(t.original.reshape(-1).astype("<f4").tobytes()).decode("ascii"),
                    "blasted": t.blasted_cells(),
                },
                "layout": self.sim.layout(),
                **self.state(),
            }

    def orebody(
        self,
        source: str = "drilled",
        cutoff: float | None = None,
        include_mined: bool = False,
    ) -> dict:
        """Return the 3D subsurface orebody payload (drillhole IDW by default, or true model)."""
        with self.lock:
            payload = build_orebody_payload(
                self.sim,
                source=source,
                cutoff=cutoff,
                include_mined=include_mined,
            )
            payload["scenario"] = self.scenario
            return payload


_world: World | None = None
_world_lock = threading.Lock()


def get_world() -> World:
    global _world
    with _world_lock:
        if _world is None:
            _world = World()
        return _world
