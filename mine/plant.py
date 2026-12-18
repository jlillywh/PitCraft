"""Gold processing plant and operating economics (Phase 5).

The processing plant reclaims ore from ore stockpiles at ``throughput_tpd``,
recovers ``recovery`` of the contained gold into poured doré/bullion (grams and
troy oz), and sends the remaining solids + unrecovered gold to tailings (used by
Phase 6's tailings storage facility).
"""
from __future__ import annotations

from dataclasses import dataclass

from .geology import EPS, grams_to_oz


@dataclass
class ProcessingPlant:
    """CIL/CIP gold processing plant placed on the mine site."""
    rect: tuple[float, float, float, float]
    throughput_tpd: float = 4000.0
    recovery: float = 0.92
    state: str = "idle"  # "idle" | "running" | "starved"
    ore_processed_t: float = 0.0
    gold_processed_g: float = 0.0
    gold_recovered_g: float = 0.0
    gold_tailings_g: float = 0.0
    tailings_solids_t: float = 0.0
    active_time_s: float = 0.0

    def __post_init__(self) -> None:
        self.rect = tuple(float(v) for v in self.rect)
        self.throughput_tpd = float(self.throughput_tpd)
        self.recovery = float(self.recovery)
        if self.throughput_tpd <= 0.0:
            raise ValueError("Plant throughput_tpd must be positive")
        if not (0.0 <= self.recovery <= 1.0):
            raise ValueError("Plant recovery must be between 0 and 1")

    @property
    def rate_t_per_s(self) -> float:
        return self.throughput_tpd / 86400.0

    @property
    def gold_recovered_oz(self) -> float:
        return grams_to_oz(self.gold_recovered_g)

    @property
    def feed_grade_gt(self) -> float:
        return self.gold_processed_g / self.ore_processed_t if self.ore_processed_t > EPS else 0.0

    def process(self, ore_t: float, gold_g: float, dt_s: float) -> dict:
        """Process ``ore_t`` tonnes containing ``gold_g`` grams of Au over ``dt_s`` seconds."""
        ore = max(0.0, float(ore_t))
        gold = max(0.0, float(gold_g))
        if ore <= EPS:
            self.state = "starved"
            return {"ore_t": 0.0, "gold_recovered_g": 0.0, "gold_tailings_g": 0.0, "tailings_t": 0.0}

        rec_g = gold * self.recovery
        tail_g = gold - rec_g
        self.ore_processed_t += ore
        self.gold_processed_g += gold
        self.gold_recovered_g += rec_g
        self.gold_tailings_g += tail_g
        self.tailings_solids_t += ore  # gold is ppm; solids mass equals ore milled
        self.active_time_s += max(0.0, float(dt_s))
        self.state = "running"
        return {
            "ore_t": ore,
            "gold_recovered_g": rec_g,
            "gold_tailings_g": tail_g,
            "tailings_t": ore,
        }

    def to_dict(self, plant_id: int) -> dict:
        return {
            "id": plant_id,
            "rect": list(self.rect),
            "throughput_tpd": round(self.throughput_tpd, 1),
            "recovery": round(self.recovery, 4),
            "state": self.state,
            "ore_processed_t": round(self.ore_processed_t, 1),
            "feed_grade_gt": round(self.feed_grade_gt, 3),
            "gold_recovered_oz": round(self.gold_recovered_oz, 2),
        }


def compute_economics(
    cfg: dict,
    *,
    sim_time_s: float,
    dug_t: float,
    haul_tkm: float,
    explosives_kg: float,
    ore_processed_t: float,
    gold_recovered_g: float,
    drilled_metres: float,
) -> dict:
    """Compute cumulative operating costs, gold revenue, and net cashflow in USD."""
    ec = cfg.get("economics", {})
    gold_price = float(ec.get("gold_price_usd_oz", 2600.0))
    mining_rate = float(ec.get("mining_cost_usd_t", 3.20))
    haul_rate = float(ec.get("haul_cost_usd_tkm", 0.35))
    expl_rate = float(ec.get("explosives_cost_usd_kg", 1.50))
    proc_rate = float(ec.get("processing_cost_usd_t", 18.00))
    ga_rate = float(ec.get("ga_cost_usd_day", 15000.0))
    drill_rate = float(ec.get("drilling_cost_usd_m", 120.0))

    gold_oz = grams_to_oz(gold_recovered_g)
    revenue = gold_oz * gold_price
    mining_cost = dug_t * mining_rate
    haul_cost = haul_tkm * haul_rate
    blasting_cost = explosives_kg * expl_rate
    processing_cost = ore_processed_t * proc_rate
    drilling_cost = drilled_metres * drill_rate
    active = dug_t > EPS or ore_processed_t > EPS
    ga_cost = (sim_time_s / 86400.0) * ga_rate if active else 0.0
    total_cost = mining_cost + haul_cost + blasting_cost + processing_cost + drilling_cost + ga_cost
    net_cashflow = revenue - total_cost
    cost_per_oz = (total_cost / gold_oz) if gold_oz > EPS else None

    return {
        "gold_price_usd_oz": round(gold_price, 2),
        "gold_recovered_oz": round(gold_oz, 2),
        "revenue_usd": round(revenue, 2),
        "mining_cost_usd": round(mining_cost, 2),
        "haul_cost_usd": round(haul_cost, 2),
        "blasting_cost_usd": round(blasting_cost, 2),
        "processing_cost_usd": round(processing_cost, 2),
        "drilling_cost_usd": round(drilling_cost, 2),
        "ga_cost_usd": round(ga_cost, 2),
        "total_cost_usd": round(total_cost, 2),
        "net_cashflow_usd": round(net_cashflow, 2),
        "cost_per_oz_usd": round(cost_per_oz, 2) if cost_per_oz is not None else None,
    }
