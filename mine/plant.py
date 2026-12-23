"""Processing routes (CIL, Heap Leach, Flotation, Iron Beneficiation) and economics (Phase 5 + Phase 8).

Each processing plant reclaims ore from ore stockpiles at ``throughput_tpd``,
applies domain-aware metallurgical recoveries for Au, Cu, and Fe, generates
tailings solids (or zero slurry tailings for heap leach), and tracks route-
specific operating costs and multi-commodity revenue in USD.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .geology import DOMAIN_NAMES, EPS, grams_to_oz

PROCESSING_ROUTES: dict[str, dict] = {
    "cil": {
        "label": "CIL/CIP Gold Mill",
        "default_tpd": 4000.0,
        "cost_usd_t": 18.0,
        "capex_factor": 1.00,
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
        "capex_factor": 0.45,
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
        "capex_factor": 0.90,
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
        "capex_factor": 0.40,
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
    # Phase 10.4 metallurgy & mill feed telemetry
    rom_buffer_hours: float = 0.0
    low_feed: bool = False
    last_domains: dict[str, float] = field(default_factory=lambda: {d: 0.0 for d in DOMAIN_NAMES})
    last_fe_grade_pct: float = 0.0
    last_eff_recovery: float = 0.0
    last_mismatch_kind: str = ""
    last_mismatch_pct: float = 0.0
    iron_revenue_penalty_usd: float = 0.0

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
        *,
        iron_spec_fe_pct: float = 52.0,
        iron_price_usd_t: float = 110.0,
        iron_penalty_max: float = 0.20,
        mismatch_frac: float = 0.35,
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

        tail_frac = float(self.route_spec["tailings_fraction"])
        dom_map = {d: float((domains or {}).get(d, 0.0)) for d in DOMAIN_NAMES}
        dom_tot = sum(dom_map.values())
        self.last_domains = dom_map
        self.last_mismatch_kind = ""
        self.last_mismatch_pct = 0.0

        # Phase 10.4: Ore-domain & commodity metallurgy diagnostics + Iron dilution tailings/price impact
        if self.route == "heap_leach":
            self.last_eff_recovery = r_au if au_g >= cu_t else r_cu
            if dom_tot > EPS:
                sulf_share = dom_map["sulfide"] / dom_tot
                if sulf_share >= mismatch_frac - 1e-6:
                    self.last_mismatch_kind = "gold_sulfide_on_heap"
                    self.last_mismatch_pct = round(sulf_share * 100.0, 1)
        elif self.route == "flotation":
            self.last_eff_recovery = r_cu if cu_t > EPS else r_au
            if dom_tot > EPS:
                ox_share = (dom_map["oxide"] + dom_map["overburden"]) / dom_tot
                if ox_share >= mismatch_frac - 1e-6:
                    self.last_mismatch_kind = "copper_oxide_on_flotation"
                    self.last_mismatch_pct = round(ox_share * 100.0, 1)
        elif self.route == "beneficiation":
            self.last_eff_recovery = r_fe
            fe_pct = (fe_t / ore) * 100.0 if ore > EPS else 0.0
            self.last_fe_grade_pct = fe_pct
            if fe_t > EPS and fe_pct < iron_spec_fe_pct - 1e-6:
                shortfall = min(1.0, (iron_spec_fe_pct - fe_pct) / max(iron_spec_fe_pct * 0.4, 1.0))
                # Sub-spec diluted iron ore rejects more silica/gangue to tailings and incurs a price discount
                tail_frac = min(0.50, tail_frac + 0.20 * shortfall)
                self.iron_revenue_penalty_usd += fe_rec * float(iron_price_usd_t) * (float(iron_penalty_max) * shortfall)
                self.last_mismatch_kind = "iron_low_grade_dilution"
                self.last_mismatch_pct = round(fe_pct, 1)
        else:
            self.last_eff_recovery = r_au

        tail_t = ore * tail_frac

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
            "rom_buffer_hours": round(self.rom_buffer_hours, 2),
            "low_feed": bool(self.low_feed),
            "eff_recovery_pct": round(self.last_eff_recovery * 100.0, 1),
            "mismatch_kind": self.last_mismatch_kind,
            "iron_revenue_penalty_usd": round(self.iron_revenue_penalty_usd, 2),
        }


def estimate_plant_capex_usd(cfg: dict, route: str, throughput_tpd: float) -> float:
    """Estimate processing plant construction CAPEX from route and nameplate capacity."""
    ec = cfg.get("economics", {})
    base = float(ec.get("plant_capex_usd_per_tpd", 1500.0))
    spec = PROCESSING_ROUTES.get(str(route or "cil").strip().lower(), PROCESSING_ROUTES["cil"])
    factor = float(spec.get("capex_factor", 1.0))
    return max(0.0, float(throughput_tpd)) * base * factor


def estimate_tsf_capex_usd(cfg: dict, width_m: float, length_m: float) -> float:
    """Estimate Tailings Storage Facility construction CAPEX from basin footprint area."""
    rate = float(cfg.get("economics", {}).get("tsf_capex_usd_m2", 45.0))
    return max(0.0, float(width_m) * float(length_m)) * rate


def estimate_paf_dump_capex_usd(cfg: dict, width_m: float, length_m: float) -> float:
    """Estimate engineered PAF dump basal liner & encapsulation prep CAPEX."""
    rate = float(cfg.get("economics", {}).get("paf_dump_capex_usd_m2", 25.0))
    return max(0.0, float(width_m) * float(length_m)) * rate


def estimate_road_capex_usd(cfg: dict, length_m: float) -> float:
    """Estimate engineered haul road construction CAPEX from total polyline length."""
    rate = float(cfg.get("economics", {}).get("road_capex_usd_m", 250.0))
    return max(0.0, float(length_m)) * rate


def estimate_conveyor_capex_usd(cfg: dict, length_m: float) -> float:
    """Estimate overland ore conveyor & feeder construction CAPEX from polyline length."""
    rate = float(cfg.get("economics", {}).get("conveyor_capex_usd_m", 450.0))
    return max(0.0, float(length_m)) * rate


def estimate_pipeline_capex_usd(cfg: dict, length_m: float) -> float:
    """Estimate twin HDPE tailings slurry + reclaim water pipeline CAPEX from polyline length."""
    rate = float(cfg.get("economics", {}).get("pipeline_capex_usd_m", 320.0))
    return max(0.0, float(length_m)) * rate


def estimate_water_pond_capex_usd(cfg: dict, width_m: float, length_m: float) -> float:
    """Estimate HDPE-lined water management pond CAPEX from basin footprint area."""
    rate = float(cfg.get("economics", {}).get("water_pond_capex_usd_m2", 35.0))
    return max(0.0, float(width_m) * float(length_m)) * rate


def estimate_channel_capex_usd(cfg: dict, length_m: float) -> float:
    """Estimate diversion or drainage water channel CAPEX from polyline length."""
    rate = float(cfg.get("economics", {}).get("channel_capex_usd_m", 150.0))
    return max(0.0, float(length_m)) * rate


def estimate_water_pipe_capex_usd(cfg: dict, length_m: float) -> float:
    """Estimate pressurized HDPE water transfer pipeline CAPEX from polyline length."""
    rate = float(cfg.get("economics", {}).get("water_pipe_capex_usd_m", 220.0))
    return max(0.0, float(length_m)) * rate


def estimate_pump_capex_usd(cfg: dict, count: int = 1) -> float:
    """Estimate centrifugal pump station CAPEX."""
    rate = float(cfg.get("economics", {}).get("pump_station_capex_usd", 180000.0))
    return max(0, int(count)) * rate


def compute_layout_capex(cfg: dict, layout, blueprint=None) -> dict:
    """Compute itemized infrastructure CAPEX (USD) for built facilities + progressive blueprint works."""
    def _is_built(ref: str) -> bool:
        return True if blueprint is None else blueprint.is_built(ref)

    plant_capex = sum(
        estimate_plant_capex_usd(cfg, p.route, p.throughput_tpd)
        for pid, p in getattr(layout, "plants", {}).items()
        if _is_built(f"plant:{pid}")
    )
    tsf_capex = sum(
        estimate_tsf_capex_usd(cfg, t.rect[2], t.rect[3])
        for tid, t in getattr(layout, "tsfs", {}).items()
        if _is_built(f"tsf:{tid}")
    )
    paf_capex = sum(
        estimate_paf_dump_capex_usd(cfg, d.rect[2], d.rect[3])
        for did, d in getattr(layout, "dumps", {}).items()
        if getattr(d, "waste_class", "naf") == "paf" and _is_built(f"dump:{did}")
    )
    road_len = 0.0
    rn = getattr(layout, "roads", None)
    if rn is not None:
        roads_dict = getattr(rn, "roads", None)
        nodes_dict = getattr(rn, "nodes", None)
        if blueprint is not None and isinstance(roads_dict, dict) and isinstance(nodes_dict, dict):
            for rid, nids in roads_dict.items():
                if not _is_built(f"road:{rid}"):
                    continue
                for a, b in zip(nids, nids[1:]):
                    pa, pb = nodes_dict.get(a), nodes_dict.get(b)
                    if pa is not None and pb is not None:
                        road_len += math.hypot(pb[0] - pa[0], pb[1] - pa[1])
        else:
            adj = getattr(rn, "adj", None)
            if isinstance(adj, dict):
                for u, nbrs in adj.items():
                    for v, w in nbrs.items():
                        if u < v:
                            road_len += float(w)
    road_capex = estimate_road_capex_usd(cfg, road_len)
    conv_len = sum(
        float(c.get("length_m", 0.0))
        for cid, c in getattr(layout, "conveyors", {}).items()
        if _is_built(f"conveyor:{cid}")
    )
    conv_capex = estimate_conveyor_capex_usd(cfg, conv_len)
    pipe_len = sum(
        float(p.get("length_m", 0.0))
        for pid, p in getattr(layout, "pipelines", {}).items()
        if _is_built(f"pipeline:{pid}")
    )
    pipe_capex = estimate_pipeline_capex_usd(cfg, pipe_len)
    wpond_capex = sum(
        estimate_water_pond_capex_usd(cfg, wp.rect[2], wp.rect[3])
        for wpid, wp in getattr(layout, "water_ponds", {}).items()
        if _is_built(f"pond:{wpid}")
    )
    chan_len = sum(
        float(ch.get("length_m", 0.0))
        for chid, ch in getattr(layout, "channels", {}).items()
        if _is_built(f"channel:{chid}")
    )
    chan_capex = estimate_channel_capex_usd(cfg, chan_len)
    wpipe_len = sum(
        float(wp.get("length_m", 0.0))
        for wpid, wp in getattr(layout, "water_pipes", {}).items()
        if _is_built(f"water_pipe:{wpid}")
    )
    wpipe_capex = estimate_water_pipe_capex_usd(cfg, wpipe_len)
    pump_cnt = sum(1 for pmid in getattr(layout, "pumps", {}) if _is_built(f"pump:{pmid}"))
    pump_capex = estimate_pump_capex_usd(cfg, pump_cnt)
    bp_wip_capex = float(blueprint.building_and_early_works_capex_spent_usd()) if blueprint is not None else 0.0
    water_infra_capex = wpond_capex + chan_capex + wpipe_capex + pump_capex
    total = plant_capex + tsf_capex + paf_capex + road_capex + conv_capex + pipe_capex + water_infra_capex + bp_wip_capex
    return {
        "plant_capex_usd": round(plant_capex, 2),
        "tsf_capex_usd": round(tsf_capex, 2),
        "paf_capex_usd": round(paf_capex, 2),
        "road_capex_usd": round(road_capex, 2),
        "conveyor_capex_usd": round(conv_capex, 2),
        "pipeline_capex_usd": round(pipe_capex, 2),
        "water_infra_capex_usd": round(water_infra_capex, 2),
        "capex_usd": round(total, 2),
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
    investor_budget_usd: float | None = None,
    capex_breakdown: dict | None = None,
    equipment_capex_usd: float = 0.0,
    topsoil_stripped_t: float = 0.0,
    iron_revenue_penalty_usd: float = 0.0,
    event_revenue_delta_usd: float = 0.0,
    event_opex_delta_usd: float = 0.0,
) -> dict:
    """Compute cumulative operating costs, CAPEX, revenue, cash balance, and cashflow in USD."""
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
    budget = float(
        ec.get("investor_budget_usd", 25000000.0)
        if investor_budget_usd is None
        else investor_budget_usd
    )

    cap = capex_breakdown or {}
    plant_capex = float(cap.get("plant_capex_usd", 0.0))
    tsf_capex = float(cap.get("tsf_capex_usd", 0.0))
    paf_capex = float(cap.get("paf_capex_usd", 0.0))
    road_capex = float(cap.get("road_capex_usd", 0.0))
    conv_capex = float(cap.get("conveyor_capex_usd", 0.0))
    pipe_capex = float(cap.get("pipeline_capex_usd", 0.0))
    water_infra_capex = float(cap.get("water_infra_capex_usd", 0.0))
    equip_capex = max(0.0, float(equipment_capex_usd))
    infra_capex = float(
        cap.get(
            "capex_usd",
            plant_capex + tsf_capex + paf_capex + road_capex + conv_capex + pipe_capex + water_infra_capex,
        )
    )
    capex_usd = infra_capex + equip_capex

    gold_oz = grams_to_oz(gold_recovered_g)
    au_rev = gold_oz * gold_price
    cu_rev = float(cu_recovered_t) * cu_price
    fe_rev = max(0.0, float(fe_recovered_t) * fe_price - max(0.0, float(iron_revenue_penalty_usd)))
    revenue = max(0.0, au_rev + cu_rev + fe_rev + float(event_revenue_delta_usd))

    mining_cost = (dug_t + float(topsoil_stripped_t)) * mining_rate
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
    total_cost = (
        mining_cost + haul_cost + blasting_cost + processing_cost
        + drilling_cost + ga_cost + ard_cost + max(0.0, float(event_opex_delta_usd))
    )
    net_cashflow = revenue - total_cost
    project_cashflow = revenue - total_cost - capex_usd
    cash_balance = budget + project_cashflow
    cost_per_oz = (total_cost / gold_oz) if gold_oz > EPS else None

    return {
        "investor_budget_usd": round(budget, 2),
        "gold_price_usd_oz": round(gold_price, 2),
        "gold_recovered_oz": round(gold_oz, 2),
        "cu_recovered_t": round(float(cu_recovered_t), 2),
        "fe_recovered_t": round(float(fe_recovered_t), 1),
        "au_revenue_usd": round(au_rev, 2),
        "cu_revenue_usd": round(cu_rev, 2),
        "fe_revenue_usd": round(fe_rev, 2),
        "revenue_usd": round(revenue, 2),
        "drilled_metres": round(float(drilled_metres), 1),
        "mining_cost_usd": round(mining_cost, 2),
        "haul_cost_usd": round(haul_cost, 2),
        "blasting_cost_usd": round(blasting_cost, 2),
        "processing_cost_usd": round(processing_cost, 2),
        "drilling_cost_usd": round(drilling_cost, 2),
        "ard_treatment_cost_usd": round(ard_cost, 2),
        "ga_cost_usd": round(ga_cost, 2),
        "event_revenue_delta_usd": round(float(event_revenue_delta_usd), 2),
        "event_opex_delta_usd": round(max(0.0, float(event_opex_delta_usd)), 2),
        "total_cost_usd": round(total_cost, 2),
        "plant_capex_usd": round(plant_capex, 2),
        "tsf_capex_usd": round(tsf_capex, 2),
        "paf_capex_usd": round(paf_capex, 2),
        "road_capex_usd": round(road_capex, 2),
        "conveyor_capex_usd": round(conv_capex, 2),
        "pipeline_capex_usd": round(pipe_capex, 2),
        "water_infra_capex_usd": round(water_infra_capex, 2),
        "equipment_capex_usd": round(equip_capex, 2),
        "capex_usd": round(capex_usd, 2),
        "total_spend_usd": round(total_cost + capex_usd, 2),
        "net_cashflow_usd": round(net_cashflow, 2),
        "project_cashflow_usd": round(project_cashflow, 2),
        "cash_balance_usd": round(cash_balance, 2),
        "budget_remaining_pct": round((cash_balance / budget) * 100.0, 1) if budget > EPS else 0.0,
        "cost_per_oz_usd": round(cost_per_oz, 2) if cost_per_oz is not None else None,
    }


def compute_lifecycle_economics(
    cfg: dict,
    *,
    econ: dict,
    sim_time_s: float,
    disturbed_area_m2: float,
    rehab_area_m2: float,
    rehab_cost_usd: float,
    remaining_pit_bank_m3: float,
    dug_t: float,
    ore_stockpile_t: float,
    plant_tpd: float,
) -> dict:
    """Phase 13C: Compute Closure Bond Liability, Progressive Rehab %, Mine-Life NPV (@8%), IRR & Payback."""
    cl = cfg.get("closure", {})
    bond_rate = float(cl.get("closure_bond_usd_m2", 4.00))
    disc_r = max(0.001, min(0.50, float(cl.get("discount_rate_annual", 0.08))))

    disturbed = max(0.0, float(disturbed_area_m2))
    rehab = min(disturbed, max(0.0, float(rehab_area_m2)))
    unrehab = max(0.0, disturbed - rehab)
    rehab_pct = (rehab / disturbed * 100.0) if disturbed > EPS else 0.0
    closure_bond_usd = unrehab * bond_rate

    capex_usd = float(econ.get("capex_usd", 0.0)) + float(econ.get("drilling_cost_usd", 0.0))
    net_op_cf = float(econ.get("net_cashflow_usd", 0.0))
    sim_days = max(sim_time_s / 86400.0, 0.0)
    daily_net_cf = (net_op_cf / sim_days) if sim_days >= 0.05 else 0.0

    # Estimate remaining mine life from unmined pit rock + ROM stockpile
    bank_dens = float(cfg.get("material", {}).get("bank_density_t_m3", 2.7))
    rem_rock_t = max(0.0, float(remaining_pit_bank_m3)) * bank_dens
    if sim_days >= 0.05 and dug_t > EPS:
        mine_tpd = max(500.0, dug_t / sim_days)
        rem_mine_days = rem_rock_t / mine_tpd
    else:
        rem_mine_days = 0.0
    rem_mill_days = (max(0.0, float(ore_stockpile_t)) / max(float(plant_tpd), 1.0)) if plant_tpd > EPS else 0.0
    rem_life_days = min(3650.0, max(rem_mine_days, rem_mill_days))
    total_life_years = max(0.25, (sim_days + rem_life_days) / 365.0)

    # Build annual cashflow stream [CF_0 = -CAPEX, CF_1..CF_N = annual operating CF, CF_N -= closure_bond]
    n_years = max(1, min(15, int(round(total_life_years + 0.49))))
    ann_cf = daily_net_cf * 365.0
    if sim_days < 0.05 or capex_usd <= EPS:
        npv_usd = -capex_usd - float(rehab_cost_usd)
        irr_pct = None
        payback_days = None
    else:
        flows = [-capex_usd - float(rehab_cost_usd)]
        # Project remaining operating years proportionally (realized + remaining)
        total_op_days = sim_days + rem_life_days
        for yr in range(1, n_years + 1):
            yr_days = min(365.0, max(0.0, total_op_days - (yr - 1) * 365.0))
            cf_y = daily_net_cf * yr_days
            if yr == n_years:
                cf_y -= closure_bond_usd
            flows.append(cf_y)
        npv_usd = sum(cf / ((1.0 + disc_r) ** t) for t, cf in enumerate(flows))
        payback_days = (capex_usd / daily_net_cf) if daily_net_cf > 1.0 else None

        # Robust bisection IRR solver when cashflow stream changes sign
        def _npv_at(rate: float) -> float:
            return sum(cf / ((1.0 + rate) ** t) for t, cf in enumerate(flows))

        lo, hi = -0.45, 2.50
        f_lo, f_hi = _npv_at(lo), _npv_at(hi)
        if f_lo * f_hi <= 0.0:
            for _ in range(36):
                mid = 0.5 * (lo + hi)
                if _npv_at(mid) * f_lo <= 0.0:
                    hi = mid
                else:
                    lo = mid
                    f_lo = _npv_at(mid)
            irr_pct = round(0.5 * (lo + hi) * 100.0, 1)
        else:
            irr_pct = None

    return {
        "disturbed_area_m2": round(disturbed, 1),
        "rehab_area_m2": round(rehab, 1),
        "rehab_pct": round(rehab_pct, 1),
        "rehab_cost_usd": round(float(rehab_cost_usd), 2),
        "closure_bond_usd": round(closure_bond_usd, 2),
        "discount_rate_pct": round(disc_r * 100.0, 1),
        "remaining_life_days": round(rem_life_days, 1),
        "npv_usd": round(npv_usd, 2),
        "irr_pct": irr_pct,
        "payback_days": round(payback_days, 1) if payback_days is not None else None,
    }


def export_economics_csv(sim) -> str:
    """Export closed mass balance, metal production, CAPEX/OPEX, NPV/IRR & Scope 1/2 carbon as CSV."""
    import csv
    import io

    ec = sim.economics()
    mb = sim.mass_balance()
    st = sim.stats()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["section", "item", "value", "unit", "notes"])
    sim_days = float(sim.env.now) / 86400.0
    w.writerow(["metadata", "sim_days", f"{sim_days:.4f}", "days", ""])
    w.writerow(["metadata", "deposit", str(getattr(sim.block_model, "deposit", "gold")), "", ""])
    w.writerow(["metadata", "seed_code", str(getattr(sim.block_model, "seed_code", "")), "", ""])

    rows = [
        ("production", "tonnes_dug", st.get("tonnes_dug", 0.0), "t", "Total rock excavated from pits"),
        ("production", "ore_dug_t", st.get("ore_dug_t", 0.0), "t", "Payable ore mined"),
        ("production", "waste_dug_t", st.get("waste_dug_t", 0.0), "t", "Waste rock mined"),
        ("production", "topsoil_stripped_t", st.get("topsoil_stripped_t", 0.0), "t", "Organic topsoil salvaged"),
        ("production", "ore_processed_t", st.get("ore_processed_t", 0.0), "t", "Ore fed through processing plants"),
        ("production", "mass_balance_error_t", mb.get("error_t", 0.0), "t", "dug - on_trucks - delivered"),
        ("metal", "gold_recovered_oz", ec.get("gold_recovered_oz", 0.0), "oz_Au", "Gold poured"),
        ("metal", "cu_recovered_t", ec.get("cu_recovered_t", 0.0), "t_Cu", "Copper recovered"),
        ("metal", "fe_recovered_t", ec.get("fe_recovered_t", 0.0), "t_Fe", "Iron product recovered"),
        ("revenue", "au_revenue_usd", ec.get("au_revenue_usd", 0.0), "USD", ""),
        ("revenue", "cu_revenue_usd", ec.get("cu_revenue_usd", 0.0), "USD", ""),
        ("revenue", "fe_revenue_usd", ec.get("fe_revenue_usd", 0.0), "USD", ""),
        ("revenue", "revenue_usd", ec.get("revenue_usd", 0.0), "USD", "Total realized metal revenue"),
        ("opex", "mining_cost_usd", ec.get("mining_cost_usd", 0.0), "USD", ""),
        ("opex", "haul_cost_usd", ec.get("haul_cost_usd", 0.0), "USD", ""),
        ("opex", "blasting_cost_usd", ec.get("blasting_cost_usd", 0.0), "USD", ""),
        ("opex", "processing_cost_usd", ec.get("processing_cost_usd", 0.0), "USD", ""),
        ("opex", "drilling_cost_usd", ec.get("drilling_cost_usd", 0.0), "USD", ""),
        ("opex", "ard_treatment_cost_usd", ec.get("ard_treatment_cost_usd", 0.0), "USD", ""),
        ("opex", "ga_cost_usd", ec.get("ga_cost_usd", 0.0), "USD", ""),
        ("opex", "total_cost_usd", ec.get("total_cost_usd", 0.0), "USD", "Total operating cost"),
        ("capex", "plant_capex_usd", ec.get("plant_capex_usd", 0.0), "USD", ""),
        ("capex", "tsf_capex_usd", ec.get("tsf_capex_usd", 0.0), "USD", ""),
        ("capex", "road_capex_usd", ec.get("road_capex_usd", 0.0), "USD", ""),
        ("capex", "water_infra_capex_usd", ec.get("water_infra_capex_usd", 0.0), "USD", ""),
        ("capex", "equipment_capex_usd", ec.get("equipment_capex_usd", 0.0), "USD", ""),
        ("capex", "capex_usd", ec.get("capex_usd", 0.0), "USD", "Total capital expenditure"),
        ("cashflow", "investor_budget_usd", ec.get("investor_budget_usd", 0.0), "USD", "Initial equity seed"),
        ("cashflow", "net_cashflow_usd", ec.get("net_cashflow_usd", 0.0), "USD", "revenue - total_cost"),
        ("cashflow", "cash_balance_usd", ec.get("cash_balance_usd", 0.0), "USD", "budget + revenue - opex - capex"),
        ("lifecycle", "npv_usd", st.get("npv_usd", 0.0), "USD", "Discounted mine-life NPV"),
        ("lifecycle", "closure_bond_usd", st.get("closure_bond_usd", 0.0), "USD", "Unrehabilitated bond liability"),
        ("lifecycle", "waste_rehab_pct", st.get("waste_rehab_pct", 0.0), "%", "Waste dumps rehabilitated"),
        ("carbon", "diesel_total_l", st.get("diesel_total_l", 0.0), "L", "Scope 1 diesel fuel burned"),
        ("carbon", "plant_kwh", st.get("plant_kwh", 0.0), "kWh", "Scope 2 plant electricity"),
        ("carbon", "scope1_co2_t", st.get("scope1_co2_t", 0.0), "t_CO2e", "Scope 1 diesel + ANFO emissions"),
        ("carbon", "scope2_co2_t", st.get("scope2_co2_t", 0.0), "t_CO2e", "Scope 2 grid electricity emissions"),
        ("carbon", "total_co2_t", st.get("total_co2_t", 0.0), "t_CO2e", "Combined Scope 1 + Scope 2 emissions"),
    ]
    for sec, key, val, unit, note in rows:
        w.writerow([sec, key, f"{float(val or 0.0):.4f}", unit, note])
    return buf.getvalue()
