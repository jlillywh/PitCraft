"""Processing routes (CIL, Heap Leach, Flotation, Iron Beneficiation) and economics (Phase 5 + Phase 8).

Each processing plant reclaims ore from ore stockpiles at ``throughput_tpd``,
applies domain-aware metallurgical recoveries for Au, Cu, and Fe, generates
tailings solids (or zero slurry tailings for heap leach), and tracks route-
specific operating costs and multi-commodity revenue in USD.
"""
from __future__ import annotations

from dataclasses import dataclass

from .geology import DOMAIN_NAMES, EPS, grams_to_oz

PROCESSING_ROUTES: dict[str, dict] = {
    "cil": {
        "label": "CIL/CIP Gold Mill",
        "default_tpd": 4000.0,
        "cost_usd_t": 18.0,
        "tailings_fraction": 1.0,
        "generates_slurry": True,
        "recoveries": {
            "Au": {"overburden": 0.92, "oxide": 0.92, "transition": 0.85, "sulfide": 0.72},
            "Cu": {"overburden": 0.0, "oxide": 0.0, "transition": 0.0, "sulfide": 0.0},
            "Fe": {"overburden": 0.0, "oxide": 0.0, "transition": 0.0, "sulfide": 0.0},
        },
        "default_recovery": 0.92,
    },
    "heap_leach": {
        "label": "Oxide Heap Leach Pad",
        "default_tpd": 8000.0,
        "cost_usd_t": 7.0,
        "tailings_fraction": 0.0,
        "generates_slurry": False,
        "recoveries": {
            "Au": {"overburden": 0.75, "oxide": 0.82, "transition": 0.45, "sulfide": 0.20},
            "Cu": {"overburden": 0.60, "oxide": 0.72, "transition": 0.35, "sulfide": 0.15},
            "Fe": {"overburden": 0.0, "oxide": 0.0, "transition": 0.0, "sulfide": 0.0},
        },
        "default_recovery": 0.82,
    },
    "flotation": {
        "label": "Sulfide Flotation Concentrator",
        "default_tpd": 6000.0,
        "cost_usd_t": 14.0,
        "tailings_fraction": 1.0,
        "generates_slurry": True,
        "recoveries": {
            "Au": {"overburden": 0.25, "oxide": 0.40, "transition": 0.70, "sulfide": 0.85},
            "Cu": {"overburden": 0.20, "oxide": 0.35, "transition": 0.72, "sulfide": 0.88},
            "Fe": {"overburden": 0.0, "oxide": 0.0, "transition": 0.0, "sulfide": 0.0},
        },
        "default_recovery": 0.88,
    },
    "beneficiation": {
        "label": "Iron Crush-Screen & Beneficiation",
        "default_tpd": 15000.0,
        "cost_usd_t": 6.0,
        "tailings_fraction": 0.25,
        "generates_slurry": True,
        "recoveries": {
            "Au": {"overburden": 0.0, "oxide": 0.0, "transition": 0.0, "sulfide": 0.0},
            "Cu": {"overburden": 0.0, "oxide": 0.0, "transition": 0.0, "sulfide": 0.0},
            "Fe": {"overburden": 0.85, "oxide": 0.90, "transition": 0.90, "sulfide": 0.90},
        },
        "default_recovery": 0.90,
    },
}


@dataclass
class ProcessingPlant:
    """Ore processing facility placed on the mine site."""
    rect: tuple[float, float, float, float]
    throughput_tpd: float = 4000.0
    recovery: float = 0.92
    route: str = "cil"
    unit_cost_usd_t: float | None = None
    state: str = "idle"  # "idle" | "running" | "starved"
    ore_processed_t: float = 0.0
    gold_processed_g: float = 0.0
    gold_recovered_g: float = 0.0
    gold_tailings_g: float = 0.0
    cu_processed_t: float = 0.0
    cu_recovered_t: float = 0.0
    cu_tailings_t: float = 0.0
    fe_processed_t: float = 0.0
    fe_recovered_t: float = 0.0
    fe_tailings_t: float = 0.0
    tailings_solids_t: float = 0.0
    processing_cost_usd: float = 0.0
    active_time_s: float = 0.0

    def __post_init__(self) -> None:
        self.rect = tuple(float(v) for v in self.rect)
        self.route = str(self.route or "cil").strip().lower()
        if self.route not in PROCESSING_ROUTES:
            raise ValueError(
                f"Unknown processing route {self.route!r}. Choose from: {', '.join(PROCESSING_ROUTES)}"
            )
        spec = PROCESSING_ROUTES[self.route]
        self.throughput_tpd = float(self.throughput_tpd)
        self.recovery = float(self.recovery)
        if self.unit_cost_usd_t is None:
            self.unit_cost_usd_t = float(spec["cost_usd_t"])
        else:
            self.unit_cost_usd_t = float(self.unit_cost_usd_t)
        if self.throughput_tpd <= 0.0:
            raise ValueError("Plant throughput_tpd must be positive")
        if not (0.0 <= self.recovery <= 1.0):
            raise ValueError("Plant recovery must be between 0 and 1")

    @property
    def route_spec(self) -> dict:
        return PROCESSING_ROUTES[self.route]

    @property
    def rate_t_per_s(self) -> float:
        return self.throughput_tpd / 86400.0

    @property
    def gold_recovered_oz(self) -> float:
        return grams_to_oz(self.gold_recovered_g)

    @property
    def feed_grade_gt(self) -> float:
        return self.gold_processed_g / self.ore_processed_t if self.ore_processed_t > EPS else 0.0

    def effective_recovery(self, element: str, domains: dict[str, float] | None = None) -> float:
        """Compute domain-weighted metallurgical recovery for ``element`` on this route."""
        spec = self.route_spec
        table = spec["recoveries"].get(element)
        if not table:
            return 0.0
        if not domains:
            if element == "Au" and self.route == "cil":
                return self.recovery
            return max(table.values()) if any(v > 0 for v in table.values()) else 0.0

        total_d = sum(float(domains.get(d, 0.0)) for d in DOMAIN_NAMES)
        if total_d <= EPS:
            if element == "Au" and self.route == "cil":
                return self.recovery
            return max(table.values()) if any(v > 0 for v in table.values()) else 0.0

        weighted = sum(float(domains.get(d, 0.0)) * float(table[d]) for d in DOMAIN_NAMES) / total_d
        # Respect explicit recovery override if user customized self.recovery away from route default
        default_r = float(spec["default_recovery"])
        if default_r > EPS and abs(self.recovery - default_r) > 1e-6:
            weighted = min(1.0, max(0.0, weighted * (self.recovery / default_r)))
        return weighted

    def process_multi(
        self,
        ore_t: float,
        metals: dict[str, float],
        domains: dict[str, float] | None,
        dt_s: float,
    ) -> dict:
        """Process ``ore_t`` with multi-metal inventory and domain mix over ``dt_s`` seconds."""
        ore = max(0.0, float(ore_t))
        if ore <= EPS:
            self.state = "starved"
            return {
                "ore_t": 0.0,
                "gold_recovered_g": 0.0, "gold_tailings_g": 0.0,
                "cu_recovered_t": 0.0, "cu_tailings_t": 0.0,
                "fe_recovered_t": 0.0, "fe_tailings_t": 0.0,
                "tailings_t": 0.0,
                "generates_slurry": bool(self.route_spec["generates_slurry"]),
            }

        au_g = max(0.0, float(metals.get("Au_g", 0.0)))
        cu_t = max(0.0, float(metals.get("Cu_t", 0.0)))
        fe_t = max(0.0, float(metals.get("Fe_t", 0.0)))

        r_au = self.effective_recovery("Au", domains)
        r_cu = self.effective_recovery("Cu", domains)
        r_fe = self.effective_recovery("Fe", domains)

        au_rec = au_g * r_au
        au_tail = au_g - au_rec
        cu_rec = cu_t * r_cu
        cu_tail = cu_t - cu_rec
        fe_rec = fe_t * r_fe
        fe_tail = fe_t - fe_rec

        tail_t = ore * float(self.route_spec["tailings_fraction"])

        self.ore_processed_t += ore
        self.gold_processed_g += au_g
        self.gold_recovered_g += au_rec
        self.gold_tailings_g += au_tail
        self.cu_processed_t += cu_t
        self.cu_recovered_t += cu_rec
        self.cu_tailings_t += cu_tail
        self.fe_processed_t += fe_t
        self.fe_recovered_t += fe_rec
        self.fe_tailings_t += fe_tail
        self.tailings_solids_t += tail_t
        self.processing_cost_usd += ore * float(self.unit_cost_usd_t or 0.0)
        self.active_time_s += max(0.0, float(dt_s))
        self.state = "running"

        return {
            "ore_t": ore,
            "gold_recovered_g": au_rec, "gold_tailings_g": au_tail,
            "cu_recovered_t": cu_rec, "cu_tailings_t": cu_tail,
            "fe_recovered_t": fe_rec, "fe_tailings_t": fe_tail,
            "tailings_t": tail_t,
            "generates_slurry": bool(self.route_spec["generates_slurry"]),
        }

    def process(self, ore_t: float, gold_g: float, dt_s: float) -> dict:
        """Backward-compatible single-element Au processing helper."""
        return self.process_multi(ore_t, {"Au_g": gold_g, "Cu_t": 0.0, "Fe_t": 0.0}, None, dt_s)

    def to_dict(self, plant_id: int) -> dict:
        return {
            "id": plant_id,
            "route": self.route,
            "route_label": self.route_spec["label"],
            "rect": list(self.rect),
            "throughput_tpd": round(self.throughput_tpd, 1),
            "recovery": round(self.recovery, 4),
            "unit_cost_usd_t": round(float(self.unit_cost_usd_t or 0.0), 2),
            "state": self.state,
            "ore_processed_t": round(self.ore_processed_t, 1),
            "feed_grade_gt": round(self.feed_grade_gt, 3),
            "gold_recovered_oz": round(self.gold_recovered_oz, 2),
            "cu_recovered_t": round(self.cu_recovered_t, 2),
            "fe_recovered_t": round(self.fe_recovered_t, 1),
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
    cu_recovered_t: float = 0.0,
    fe_recovered_t: float = 0.0,
    processing_cost_override_usd: float | None = None,
    lime_consumed_kg: float = 0.0,
) -> dict:
    """Compute cumulative operating costs, multi-commodity revenue, and net cashflow in USD."""
    ec = cfg.get("economics", {})
    gold_price = float(ec.get("gold_price_usd_oz", 2600.0))
    cu_price = float(ec.get("copper_price_usd_t", 9000.0))
    fe_price = float(ec.get("iron_price_usd_t", 110.0))
    lime_price = float(ec.get("lime_cost_usd_kg", 0.25))
    mining_rate = float(ec.get("mining_cost_usd_t", 3.20))
    haul_rate = float(ec.get("haul_cost_usd_tkm", 0.35))
    expl_rate = float(ec.get("explosives_cost_usd_kg", 1.50))
    proc_rate = float(ec.get("processing_cost_usd_t", 18.00))
    ga_rate = float(ec.get("ga_cost_usd_day", 15000.0))
    drill_rate = float(ec.get("drilling_cost_usd_m", 120.0))

    gold_oz = grams_to_oz(gold_recovered_g)
    au_rev = gold_oz * gold_price
    cu_rev = float(cu_recovered_t) * cu_price
    fe_rev = float(fe_recovered_t) * fe_price
    revenue = au_rev + cu_rev + fe_rev

    mining_cost = dug_t * mining_rate
    haul_cost = haul_tkm * haul_rate
    blasting_cost = explosives_kg * expl_rate
    processing_cost = (
        float(processing_cost_override_usd)
        if processing_cost_override_usd is not None
        else ore_processed_t * proc_rate
    )
    drilling_cost = drilled_metres * drill_rate
    ard_cost = float(lime_consumed_kg) * lime_price
    active = dug_t > EPS or ore_processed_t > EPS
    ga_cost = (sim_time_s / 86400.0) * ga_rate if active else 0.0
    total_cost = mining_cost + haul_cost + blasting_cost + processing_cost + drilling_cost + ga_cost + ard_cost
    net_cashflow = revenue - total_cost
    cost_per_oz = (total_cost / gold_oz) if gold_oz > EPS else None

    return {
        "gold_price_usd_oz": round(gold_price, 2),
        "gold_recovered_oz": round(gold_oz, 2),
        "cu_recovered_t": round(float(cu_recovered_t), 2),
        "fe_recovered_t": round(float(fe_recovered_t), 1),
        "au_revenue_usd": round(au_rev, 2),
        "cu_revenue_usd": round(cu_rev, 2),
        "fe_revenue_usd": round(fe_rev, 2),
        "revenue_usd": round(revenue, 2),
        "mining_cost_usd": round(mining_cost, 2),
        "haul_cost_usd": round(haul_cost, 2),
        "blasting_cost_usd": round(blasting_cost, 2),
        "processing_cost_usd": round(processing_cost, 2),
        "drilling_cost_usd": round(drilling_cost, 2),
        "ard_treatment_cost_usd": round(ard_cost, 2),
        "ga_cost_usd": round(ga_cost, 2),
        "total_cost_usd": round(total_cost, 2),
        "net_cashflow_usd": round(net_cashflow, 2),
        "cost_per_oz_usd": round(cost_per_oz, 2) if cost_per_oz is not None else None,
    }
