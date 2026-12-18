"""SimPy discrete-event model of the load-haul-dump-return cycle.

One excavator (a SimPy Resource with capacity 1) loads a fleet of trucks.
Each truck loops: queue -> spot -> load (pass by pass) -> haul -> dump ->
return. Material leaves the pit the moment a bucket is dug and enters the
truck at once, so at every instant:

    tonnes dug from pit == tonnes on trucks + tonnes placed on the dump
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import simpy

from .config import bucket_payload_t, kmh_to_ms
from .route import Route
from .terrain import Dump, Pit, Terrain


@dataclass
class Truck:
    id: int
    state: str = "queue"
    payload_t: float = 0.0
    t0: float = 0.0          # start of current activity (s)
    t1: float = 0.0          # planned end of current activity (s)
    loads: int = 0
    queue_time_s: float = 0.0
    retire: bool = False
    park_slot: int = 0
    history: list = field(default_factory=list)  # (state, t0, t1) for tests and stats

    def set(self, state: str, now: float, duration: float = 0.0) -> None:
        self.state, self.t0, self.t1 = state, now, now + duration
        self.history.append((state, now, now + duration))
        if len(self.history) > 200:
            del self.history[:100]


class MineSim:
    """The whole Phase 1 mine: terrain, pit, dump, route, excavator and trucks."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.env = simpy.Environment()
        self.terrain = Terrain.from_config(cfg)
        self.route = Route(cfg["haul_route"]["points_m"])
        p, d = cfg["pit"], cfg["dump"]
        self.pit = Pit(self.terrain, p["x_m"], p["y_m"], p["width_m"], p["length_m"],
                       p["depth_m"], p["bench_height_m"], start_xy=self.route.start)
        self.dump = Dump(self.terrain, d["x_m"], d["y_m"], d["width_m"], d["length_m"],
                         d["lift_height_m"], tip_xy=self.route.end)
        self.density = cfg["material"]["bank_density_t_m3"]
        self.swell = cfg["material"]["swell_factor"]
        self.bucket_t = bucket_payload_t(cfg)
        tk = cfg["trucks"]
        self.payload_t = tk["payload_t"]
        self.v_loaded = kmh_to_ms(tk["speed_loaded_kmh"])
        self.v_empty = kmh_to_ms(tk["speed_empty_kmh"])

        self.excavator = simpy.Resource(self.env, capacity=1)
        self.excavator_state = "idle"
        self.excavator_busy_s = 0.0
        self.load_queue: list[Truck] = []
        self.trucks: list[Truck] = []
        self._next_id = 1

        # Mass ledger (tonnes)
        self.dug_t = 0.0
        self.dumped_t = 0.0
        self.loads_dumped = 0

        self.terrain.pop_dirty()  # the initial surface is sent whole, not as a diff
        for _ in range(int(tk["count"])):
            self.add_truck()

    # --- fleet ------------------------------------------------------------
    def add_truck(self) -> Truck:
        t = Truck(id=self._next_id)
        self._next_id += 1
        t.set("queue", self.env.now)
        self.trucks.append(t)
        self.env.process(self._truck_cycle(t))
        return t

    def remove_truck(self) -> Truck | None:
        """Retire the most recently added active truck after its current cycle."""
        for t in reversed(self.trucks):
            if not t.retire:
                t.retire = True
                return t
        return None

    @property
    def active_trucks(self) -> int:
        return sum(1 for t in self.trucks if not t.retire)

    # --- the cycle --------------------------------------------------------
    def _truck_cycle(self, truck: Truck):
        env = self.env
        while True:
            if truck.retire:
                self.trucks.remove(truck)
                return
            if self.pit.complete:
                self._park(truck)
                return

            # Queue for the excavator
            truck.set("queue", env.now)
            self.load_queue.append(truck)
            t_arrive = env.now
            with self.excavator.request() as req:
                yield req
                self.load_queue.remove(truck)
                truck.queue_time_s += env.now - t_arrive

                if self.pit.complete:
                    self._park(truck)
                    return

                truck.set("spot", env.now, self.cfg["trucks"]["spot_time_s"])
                self.excavator_state = "waiting"
                yield env.timeout(self.cfg["trucks"]["spot_time_s"])

                truck.set("load", env.now)
                self.excavator_state = "loading"
                pass_time = self.cfg["excavator"]["pass_time_s"]
                # Whole buckets until within half a bucket of rated payload.
                while truck.payload_t < self.payload_t - 0.5 * self.bucket_t:
                    got_t = self.pit.dig(self.bucket_t / self.density) * self.density
                    if got_t <= 0:
                        break
                    truck.payload_t += got_t
                    self.dug_t += got_t
                    truck.t1 = env.now + pass_time
                    yield env.timeout(pass_time)
                    self.excavator_busy_s += pass_time
                self.excavator_state = "idle"

            if truck.payload_t <= 0:
                self._park(truck)
                return

            # Haul, dump, return
            truck.set("haul", env.now, self.route.length / self.v_loaded)
            yield env.timeout(truck.t1 - truck.t0)

            truck.set("dump", env.now, self.cfg["trucks"]["dump_time_s"])
            yield env.timeout(truck.t1 - truck.t0)
            self.dump.place(truck.payload_t / self.density * self.swell)
            self.dumped_t += truck.payload_t
            truck.payload_t = 0.0
            truck.loads += 1
            self.loads_dumped += 1

            truck.set("return", env.now, self.route.length / self.v_empty)
            yield env.timeout(truck.t1 - truck.t0)

    def _park(self, truck: Truck) -> None:
        parked = [t for t in self.trucks if t.state == "parked"]
        truck.park_slot = len(parked)
        truck.set("parked", self.env.now)

    # --- running ----------------------------------------------------------
    def run_for(self, seconds: float) -> None:
        if seconds > 0:
            self.env.run(until=self.env.now + seconds)

    @property
    def now(self) -> float:
        return self.env.now

    # --- state for the browser and for tests ------------------------------
    def mass_balance(self) -> dict:
        on_trucks = sum(t.payload_t for t in self.trucks)
        return {
            "dug_t": self.dug_t,
            "on_trucks_t": on_trucks,
            "dumped_t": self.dumped_t,
            "error_t": self.dug_t - on_trucks - self.dumped_t,
        }

    def truck_pose(self, t: Truck) -> dict:
        spacing = self.cfg["trucks"]["queue_spacing_m"]
        now = self.env.now
        frac = 1.0 if t.t1 <= t.t0 else min(max((now - t.t0) / (t.t1 - t.t0), 0.0), 1.0)
        L = self.route.length
        reverse = False
        if t.state == "haul":
            s = frac * L
        elif t.state == "return":
            s, reverse = (1.0 - frac) * L, True
        elif t.state == "dump":
            s = L
        elif t.state == "queue":
            rank = self.load_queue.index(t) if t in self.load_queue else 0
            s, reverse = (rank + 1) * spacing, True
        elif t.state == "parked":
            s, reverse = (t.park_slot + 1) * spacing, True
        else:  # spot, load
            s = 0.0
        x, y, heading = self.route.point_at(s)
        if reverse:
            heading += math.pi
        return {
            "id": t.id, "state": t.state, "x": round(x, 2), "y": round(y, 2),
            "z": round(self.terrain.height_at(x, y), 2), "heading": round(heading, 4),
            "payload_t": round(t.payload_t, 1), "loads": t.loads, "retiring": t.retire,
        }

    def excavator_pose(self) -> dict:
        cell = self.pit.current_cell()
        if cell is None:
            x, y = self.route.start
            x -= 10.0
        else:
            x, y = self.terrain.cell_center(cell)
        lx, ly = self.route.start
        return {
            "x": round(x, 2), "y": round(y, 2), "z": round(self.pit.floor_elevation(), 2),
            "heading": round(math.atan2(ly - y, lx - x), 4),
            "state": "done" if self.pit.complete and self.excavator_state != "loading" else self.excavator_state,
        }

    def stats(self) -> dict:
        hours = self.env.now / 3600.0
        mb = self.mass_balance()
        loads = sum(t.loads for t in self.trucks) or 1
        return {
            "sim_time_s": round(self.env.now, 1),
            "tonnes_dug": round(mb["dug_t"], 1),
            "tonnes_dumped": round(mb["dumped_t"], 1),
            "tonnes_on_trucks": round(mb["on_trucks_t"], 1),
            "mass_balance_error_t": mb["error_t"],
            "loads": self.loads_dumped,
            "productivity_tph": round(mb["dumped_t"] / hours, 1) if hours > 0 else 0.0,
            "excavator_utilisation": round(self.excavator_busy_s / self.env.now, 3) if self.env.now else 0.0,
            "avg_queue_min_per_load": round(sum(t.queue_time_s for t in self.trucks) / loads / 60.0, 2),
            "pit_removed_bank_m3": round(self.pit.removed_bank_m3, 1),
            "pit_design_bank_m3": round(self.pit.design_volume_m3, 1),
            "pit_progress": round(self.pit.removed_bank_m3 / self.pit.design_volume_m3, 4),
            "pit_bench": min(self.pit.bench + 1, self.pit.n_benches),
            "pit_benches": self.pit.n_benches,
            "pit_complete": self.pit.complete,
            "dump_loose_m3": round(self.dump.placed_loose_m3, 1),
            "bucket_t": round(self.bucket_t, 2),
            "trucks": self.active_trucks,
        }

    def layout(self) -> dict:
        """Static geometry the browser draws once per scenario."""
        return {
            "pit": {"rect": self.pit.rect, "depth": self.pit.depth, "bench_height": self.pit.bench_height},
            "dump": {"rect": self.dump.rect, "lift_height": self.dump.lift_height},
            "route": self.route.to_list(),
        }

    def snapshot(self) -> dict:
        idx, z = self.terrain.pop_dirty()
        return {
            "time": round(self.env.now, 2),
            "trucks": [self.truck_pose(t) for t in self.trucks],
            "excavator": self.excavator_pose(),
            "stats": self.stats(),
            "terrain_diff": {"idx": idx, "z": z},
        }
