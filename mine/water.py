"""Tailings Storage Facility (TSF), water management ponds, and site-wide water & solids balance.

Every water and solids flow is accounted for so both balances close identically:

    Water (m3):
        (makeup + rainfall + groundwater + runoff_in)
        - (evaporation + seepage + entrained_pore_water + river_discharge)
        == tsf_pond_m3 + pit_water_m3 + water_ponds_m3

    Tailings solids (t):
        plant_tailings_solids_t == tsf_solids_t + uncontained_tailings_t
        tsf_beach_volume_m3 == tsf_solids_t / dry_density_t_m3
"""
from __future__ import annotations

from dataclasses import dataclass

from .terrain import EPS, Terrain

# Phase 13A: Seasonal Climate Regimes (12-month mean daily rainfall & pan evaporation, mm/day)
CLIMATE_PROFILES: dict[str, dict] = {
    "steady": {
        "label": "Steady (Constant)",
        "monthly_rain_mm_day": None,
        "monthly_evap_mm_day": None,
    },
    "temperate_seasonal": {
        "label": "Temperate Seasonal",
        "monthly_rain_mm_day": [4.2, 4.0, 3.3, 2.5, 1.8, 1.2, 0.9, 1.1, 1.8, 2.8, 3.8, 4.4],
        "monthly_evap_mm_day": [1.8, 2.2, 3.2, 4.5, 5.8, 7.0, 7.6, 7.0, 5.5, 3.8, 2.4, 1.8],
    },
    "monsoon_tropical": {
        "label": "Monsoon / Tropical",
        "monthly_rain_mm_day": [1.0, 1.0, 1.5, 3.5, 9.5, 16.0, 19.0, 15.0, 9.0, 3.0, 1.2, 1.0],
        "monthly_evap_mm_day": [5.8, 6.2, 6.8, 6.4, 4.6, 3.4, 3.0, 3.4, 4.2, 5.2, 5.6, 5.6],
    },
    "arid_desert": {
        "label": "Arid / Desert",
        "monthly_rain_mm_day": [0.9, 0.8, 0.6, 0.3, 0.2, 0.1, 0.4, 0.6, 0.4, 0.3, 0.5, 0.8],
        "monthly_evap_mm_day": [5.5, 6.2, 7.6, 9.2, 10.8, 12.2, 12.6, 11.8, 10.0, 8.2, 6.6, 5.6],
    },
    "custom": {
        "label": "Custom 12-Month Curve",
        "monthly_rain_mm_day": [2.5] * 12,
        "monthly_evap_mm_day": [4.5] * 12,
    },
}


def _interp_monthly(values: list[float], day_of_year: float) -> float:
    """Smooth periodic linear interpolation across 12 equal monthly bins (365-day year)."""
    d = float(day_of_year) % 365.0
    pos = (d / 365.0) * 12.0 - 0.5
    i0 = int(pos // 1) % 12
    i1 = (i0 + 1) % 12
    frac = pos - (pos // 1)
    return float(values[i0]) * (1.0 - frac) + float(values[i1]) * frac


def seasonal_rates_at_day(
    day_of_year: float,
    profile: str,
    base_rain_mm_day: float,
    base_evap_mm_day: float,
    custom_rain: list[float] | None = None,
    custom_evap: list[float] | None = None,
) -> tuple[float, float]:
    """Return (rain_mm_day, evap_mm_day) for the given simulation day under the active climate profile."""
    p = str(profile or "steady").strip().lower()
    if p == "steady":
        return float(base_rain_mm_day), float(base_evap_mm_day)
    if p == "custom" and custom_rain and len(custom_rain) == 12 and custom_evap and len(custom_evap) == 12:
        return max(0.0, _interp_monthly(custom_rain, day_of_year)), max(0.0, _interp_monthly(custom_evap, day_of_year))
    spec = CLIMATE_PROFILES.get(p)
    if spec is None or spec["monthly_rain_mm_day"] is None:
        return float(base_rain_mm_day), float(base_evap_mm_day)
    r_arr = spec["monthly_rain_mm_day"]
    e_arr = spec["monthly_evap_mm_day"]
    return max(0.0, _interp_monthly(r_arr, day_of_year)), max(0.0, _interp_monthly(e_arr, day_of_year))


def _triangular_cdf(u: float) -> float:
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0
    if u <= 0.5:
        return 2.0 * u * u
    return 1.0 - 2.0 * (1.0 - u) * (1.0 - u)


def storm_depth_mm_in_interval(storm: dict | None, t0_s: float, t1_s: float) -> float:
    """Exact analytical storm precipitation depth (mm) over [t0_s, t1_s] for a symmetric triangular hyetograph."""
    if not storm or t1_s <= t0_s:
        return 0.0
    start_s = float(storm.get("start_s", 0.0))
    dur_s = max(1.0, float(storm.get("duration_s", 86400.0)))
    depth_mm = max(0.0, float(storm.get("depth_mm", 0.0)))
    if depth_mm <= EPS or t1_s <= start_s or t0_s >= start_s + dur_s:
        return 0.0
    u0 = (t0_s - start_s) / dur_s
    u1 = (t1_s - start_s) / dur_s
    return depth_mm * max(0.0, _triangular_cdf(u1) - _triangular_cdf(u0))


def storm_intensity_mm_day(storm: dict | None, now_s: float) -> float:
    """Instantaneous triangular storm rainfall intensity (mm/day) at ``now_s``."""
    if not storm:
        return 0.0
    start_s = float(storm.get("start_s", 0.0))
    dur_s = max(1.0, float(storm.get("duration_s", 86400.0)))
    depth_mm = max(0.0, float(storm.get("depth_mm", 0.0)))
    if now_s < start_s or now_s >= start_s + dur_s or depth_mm <= EPS:
        return 0.0
    u = (now_s - start_s) / dur_s
    pdf = 4.0 * u if u <= 0.5 else 4.0 * (1.0 - u)
    return depth_mm * pdf * (86400.0 / dur_s)

WATER_POND_KINDS: dict[str, dict] = {
    "contact_pond": {
        "label": "Contact Water Pond",
        "evap_factor": 1.0,
        "default_depth_m": 6.0,
        "min_freeboard_m": 1.0,
        "seepage_m3_day": 0.0,
    },
    "sediment_pond": {
        "label": "Sediment Pond",
        "evap_factor": 1.0,
        "default_depth_m": 4.0,
        "min_freeboard_m": 0.8,
        "seepage_m3_day": 2.0,
    },
    "evap_pond": {
        "label": "Evaporation Pond",
        "evap_factor": 1.35,
        "default_depth_m": 3.0,
        "min_freeboard_m": 0.5,
        "seepage_m3_day": 0.0,
    },
}


class WaterPond:
    """Engineered water management basin (Contact Water Pond, Sediment Pond, or Evaporation Pond)."""

    def __init__(
        self,
        terrain: Terrain,
        x: float,
        y: float,
        width: float,
        length: float,
        kind: str = "contact_pond",
        depth_m: float | None = None,
        min_freeboard_m: float | None = None,
    ):
        k = str(kind or "contact_pond").strip().lower()
        if k not in WATER_POND_KINDS:
            raise ValueError(f"Unknown water pond kind {kind!r}. Choose from: {', '.join(WATER_POND_KINDS)}")
        spec = WATER_POND_KINDS[k]
        self.terrain = terrain
        self.rect = (float(x), float(y), float(width), float(length))
        self.kind = k
        self.depth_m = float(spec["default_depth_m"] if depth_m is None else depth_m)
        self.min_freeboard_m = float(spec["min_freeboard_m"] if min_freeboard_m is None else min_freeboard_m)
        if self.depth_m <= 0.0:
            raise ValueError("Pond depth_m must be positive")
        if not (0.0 <= self.min_freeboard_m < self.depth_m):
            raise ValueError("Pond min_freeboard_m must be non-negative and less than depth_m")

        cells = terrain.cells_in_rect(x, y, width, length)
        if cells.size == 0:
            raise ValueError("Water pond footprint is outside the terrain")
        self.cells = cells
        self.base_elevation_m = float(terrain.flat[cells].mean())
        self.volume_m3 = 0.0
        self.overflow_m3: float = 0.0
        self.last_overflow_m3_day: float = 0.0
        # Phase 11.1: Active operator water-level setpoint (simulated pumping drawdown)
        self.target_depth_m: float | None = None
        self.setpoint_status: str = "none"  # "none" | "holding" | "pumping" | "blocked"

    @property
    def spec(self) -> dict:
        return WATER_POND_KINDS[self.kind]

    @property
    def label(self) -> str:
        return str(self.spec["label"])

    @property
    def area_m2(self) -> float:
        return float(self.cells.size * self.terrain.cell_area)

    @property
    def crest_elevation_m(self) -> float:
        return self.base_elevation_m + self.depth_m

    @property
    def usable_capacity_m3(self) -> float:
        return max(0.0, self.depth_m - self.min_freeboard_m) * self.area_m2

    @property
    def capacity_m3(self) -> float:
        return self.depth_m * self.area_m2

    @property
    def water_depth_m(self) -> float:
        return self.volume_m3 / self.area_m2 if self.area_m2 > EPS else 0.0

    @property
    def water_elevation_m(self) -> float:
        return self.base_elevation_m + self.water_depth_m

    @property
    def freeboard_m(self) -> float:
        return self.crest_elevation_m - self.water_elevation_m

    @property
    def fill_pct(self) -> float:
        cap = self.usable_capacity_m3
        return min(100.0, (self.volume_m3 / cap) * 100.0) if cap > EPS else 0.0

    def to_dict(self, pond_id: int) -> dict:
        return {
            "id": pond_id,
            "kind": self.kind,
            "label": self.spec["label"],
            "rect": list(self.rect),
            "depth_m": round(self.depth_m, 2),
            "min_freeboard_m": round(self.min_freeboard_m, 2),
            "base_elevation_m": round(self.base_elevation_m, 2),
            "crest_elevation_m": round(self.crest_elevation_m, 2),
            "area_m2": round(self.area_m2, 1),
            "capacity_m3": round(self.usable_capacity_m3, 1),
            "volume_m3": round(self.volume_m3, 1),
            "water_depth_m": round(self.water_depth_m, 2),
            "water_elevation_m": round(self.water_elevation_m, 2),
            "freeboard_m": round(self.freeboard_m, 2),
            "fill_pct": round(self.fill_pct, 1),
            "overflow_m3": round(self.overflow_m3, 1),
            "last_overflow_m3_day": round(self.last_overflow_m3_day, 1),
            "evap_factor": float(self.spec["evap_factor"]),
            "target_depth_m": None if self.target_depth_m is None else round(self.target_depth_m, 2),
            "setpoint_status": self.setpoint_status,
        }


class TailingsFacility:
    """Rectangular diked Tailings Storage Facility (TSF) with beach and supernatant pond."""

    def __init__(
        self,
        terrain: Terrain,
        x: float,
        y: float,
        width: float,
        length: float,
        dam_height_m: float = 15.0,
        min_freeboard_m: float = 2.0,
    ):
        self.terrain = terrain
        self.rect = (float(x), float(y), float(width), float(length))
        self.dam_height_m = float(dam_height_m)
        self.min_freeboard_m = float(min_freeboard_m)
        if self.dam_height_m <= 0.0:
            raise ValueError("dam_height_m must be positive")
        if not (0.0 <= self.min_freeboard_m < self.dam_height_m):
            raise ValueError("min_freeboard_m must be non-negative and less than dam_height_m")

        cells = terrain.cells_in_rect(x, y, width, length)
        if cells.size == 0:
            raise ValueError("TSF footprint is outside the terrain")
        self.cells = cells
        self.base_elevation_m = float(terrain.flat[cells].mean())
        self.solids_t = 0.0
        self.beach_volume_m3 = 0.0
        self.pond_volume_m3 = 0.0
        # Stage V9: Per-TSF cumulative flux ledger for independent reference-model verification
        self.flux: dict[str, float] = {
            "slurry_water_in_m3": 0.0,
            "rain_in_m3": 0.0,
            "runoff_in_m3": 0.0,
            "dewater_in_m3": 0.0,
            "transfer_in_m3": 0.0,
            "entrained_out_m3": 0.0,
            "evap_out_m3": 0.0,
            "seepage_out_m3": 0.0,
            "reclaim_out_m3": 0.0,
            "transfer_out_m3": 0.0,
            "overflow_out_m3": 0.0,
            "discharge_out_m3": 0.0,
        }
        # Phase 11.1: Active operator freeboard setpoint & Phase 11.3 staged embankment raises
        self.target_freeboard_m: float | None = None
        self.setpoint_status: str = "none"  # "none" | "holding" | "pumping" | "blocked"
        self.raises_count: int = 0
        self.base_dam_height_m: float = float(self.dam_height_m)
        self.raise_target_height_m: float | None = None
        self.raise_rate_m_day: float = 1.5

    def raise_embankment(self, raise_m: float, *, staged: bool = False) -> float:
        """Raise perimeter dam crest height by ``raise_m`` (1..15 m, max total 40 m).

        When ``staged=True``, schedules progressive earthworks construction at ``raise_rate_m_day``
        so the dam wall rises visibly over simulated time (zero instant pop-in).
        """
        dh = float(raise_m)
        if not (1.0 <= dh <= 15.0):
            raise ValueError("TSF embankment raise must be between 1 and 15 m.")
        ref_h = self.raise_target_height_m if self.raise_target_height_m is not None else self.dam_height_m
        target_h = ref_h + dh
        if target_h > 40.0 + EPS:
            raise ValueError(f"TSF dam height cannot exceed 40 m (current/target {ref_h:.1f} m).")
        self.raises_count += 1
        if staged:
            self.raise_target_height_m = target_h
            return target_h
        self.dam_height_m = target_h
        self.raise_target_height_m = None
        return self.dam_height_m

    def advance_embankment_raise(self, dt_s: float) -> float:
        """Advance any staged embankment raise over ``dt_s`` simulated seconds."""
        if self.raise_target_height_m is None or dt_s <= EPS:
            return 0.0
        rem = self.raise_target_height_m - self.dam_height_m
        if rem <= EPS:
            self.dam_height_m = self.raise_target_height_m
            self.raise_target_height_m = None
            return 0.0
        step_h = min(rem, self.raise_rate_m_day * (dt_s / 86400.0))
        self.dam_height_m += step_h
        if self.raise_target_height_m - self.dam_height_m <= 1e-4:
            self.dam_height_m = self.raise_target_height_m
            self.raise_target_height_m = None
        return step_h

    @property
    def area_m2(self) -> float:
        return float(self.cells.size * self.terrain.cell_area)

    @property
    def crest_elevation_m(self) -> float:
        return self.base_elevation_m + self.dam_height_m

    @property
    def beach_height_m(self) -> float:
        return self.beach_volume_m3 / self.area_m2 if self.area_m2 > EPS else 0.0

    @property
    def beach_elevation_m(self) -> float:
        return self.base_elevation_m + self.beach_height_m

    @property
    def pond_depth_m(self) -> float:
        return self.pond_volume_m3 / self.area_m2 if self.area_m2 > EPS else 0.0

    @property
    def pond_elevation_m(self) -> float:
        return self.beach_elevation_m + self.pond_depth_m

    @property
    def freeboard_m(self) -> float:
        return self.crest_elevation_m - self.pond_elevation_m

    @property
    def max_pond_volume_m3(self) -> float:
        avail_h = max(0.0, self.crest_elevation_m - self.min_freeboard_m - self.beach_elevation_m)
        return avail_h * self.area_m2

    def wet_pool_fraction(self, full_pool_depth_m: float = 1.6) -> float:
        """Fraction of TSF basin covered by open supernatant pool (0..1, conical area-volume scaling)."""
        if self.pond_volume_m3 <= EPS or self.area_m2 <= EPS:
            return 0.0
        full_vol = max(1.0, self.area_m2 * max(0.2, float(full_pool_depth_m)))
        v_frac = max(0.0, min(1.0, self.pond_volume_m3 / full_vol))
        return min(1.0, v_frac ** 0.5)

    def effective_evap_area_m2(
        self,
        beach_evap_factor: float = 0.25,
        full_pool_depth_m: float = 1.6,
    ) -> float:
        """Effective pan-evaporation area: 100% over wet supernatant pool + beach_evap_factor over exposed moist beach."""
        if self.pond_volume_m3 <= EPS or self.area_m2 <= EPS:
            return 0.0
        wet = self.wet_pool_fraction(full_pool_depth_m)
        bf = max(0.0, min(1.0, float(beach_evap_factor)))
        return self.area_m2 * (wet + (1.0 - wet) * bf)

    def deposit_solids(self, solids_t: float, dry_density_t_m3: float) -> float:
        """Deposit ``solids_t`` of settled tailings, raising the TSF beach cells uniformly."""
        s = max(0.0, float(solids_t))
        if s <= EPS:
            return 0.0
        vol = s / float(dry_density_t_m3)
        dz = vol / self.area_m2
        self.terrain.add_flat_many(self.cells, dz)
        self.solids_t += s
        self.beach_volume_m3 += vol
        return vol

    @property
    def active_spigot_index(self) -> int:
        """V86: Rotating perimeter slurry discharge spigot station (0..3) cycling every 5,000 t solids."""
        return int(self.solids_t // 5000.0) % 4

    def to_dict(self, tsf_id: int) -> dict:
        return {
            "id": tsf_id,
            "rect": list(self.rect),
            "dam_height_m": round(self.dam_height_m, 2),
            "min_freeboard_m": round(self.min_freeboard_m, 2),
            "base_elevation_m": round(self.base_elevation_m, 2),
            "crest_elevation_m": round(self.crest_elevation_m, 2),
            "solids_t": round(self.solids_t, 1),
            "active_spigot_index": self.active_spigot_index,
            "beach_volume_m3": round(self.beach_volume_m3, 1),
            "beach_elevation_m": round(self.beach_elevation_m, 2),
            "pond_volume_m3": round(self.pond_volume_m3, 1),
            "pond_depth_m": round(self.pond_depth_m, 2),
            "pond_elevation_m": round(self.pond_elevation_m, 2),
            "wet_pool_pct": round(self.wet_pool_fraction() * 100.0, 1),
            "freeboard_m": round(self.freeboard_m, 2),
            "target_freeboard_m": None if self.target_freeboard_m is None else round(self.target_freeboard_m, 2),
            "setpoint_status": self.setpoint_status,
            "raises_count": int(self.raises_count),
            "base_dam_height_m": round(self.base_dam_height_m, 2),
            "raise_target_height_m": None if self.raise_target_height_m is None else round(self.raise_target_height_m, 2),
        }


@dataclass
class WaterBalance:
    """Cumulative mine-wide water & tailings solids balance ledger."""
    # External water inflows (m3)
    makeup_m3: float = 0.0
    rainfall_m3: float = 0.0
    groundwater_m3: float = 0.0
    runoff_in_m3: float = 0.0
    diverted_runoff_m3: float = 0.0
    # External water outflows (m3)
    evaporation_m3: float = 0.0
    seepage_m3: float = 0.0
    entrained_m3: float = 0.0
    river_discharge_m3: float = 0.0
    dust_suppression_m3: float = 0.0
    # Internal transfers (m3; cancel across the site boundary)
    reclaim_m3: float = 0.0
    dewater_to_tsf_m3: float = 0.0
    channel_flow_m3: float = 0.0
    pump_transfer_m3: float = 0.0
    overflow_to_pit_m3: float = 0.0
    # Pit sump water storage (m3)
    pit_water_m3: float = 0.0
    # Uncontained tailings solids if plant runs without a TSF (t)
    uncontained_tailings_t: float = 0.0
    # Waste rock classification & Acid Rock Drainage (ARD) ledger (Phase 8)
    naf_waste_t: float = 0.0
    paf_waste_segregated_t: float = 0.0
    paf_waste_unsegregated_t: float = 0.0
    ard_acidity_kg: float = 0.0
    ard_neutralized_kg: float = 0.0
    ard_untreated_kg: float = 0.0
    lime_consumed_kg: float = 0.0

    def check(
        self,
        tsf_pond_m3: float,
        tsf_solids_t: float,
        plant_tailings_t: float,
        waste_dumped_t: float = 0.0,
        water_ponds_m3: float = 0.0,
    ) -> dict:
        inflows = self.makeup_m3 + self.rainfall_m3 + self.groundwater_m3 + self.runoff_in_m3
        outflows = self.evaporation_m3 + self.seepage_m3 + self.entrained_m3 + self.river_discharge_m3
        storage = float(tsf_pond_m3) + self.pit_water_m3 + float(water_ponds_m3)
        water_err = (inflows - outflows) - storage
        solids_err = float(plant_tailings_t) - (float(tsf_solids_t) + self.uncontained_tailings_t)
        waste_split_err = float(waste_dumped_t) - (
            self.naf_waste_t + self.paf_waste_segregated_t + self.paf_waste_unsegregated_t
        )
        acidity_err = self.ard_acidity_kg - (self.ard_neutralized_kg + self.ard_untreated_kg)
        return {
            "inflows_m3": inflows,
            "makeup_m3": self.makeup_m3,
            "rainfall_m3": self.rainfall_m3,
            "groundwater_m3": self.groundwater_m3,
            "runoff_in_m3": self.runoff_in_m3,
            "diverted_runoff_m3": self.diverted_runoff_m3,
            "outflows_m3": outflows,
            "evaporation_m3": self.evaporation_m3,
            "seepage_m3": self.seepage_m3,
            "entrained_m3": self.entrained_m3,
            "river_discharge_m3": self.river_discharge_m3,
            "dust_suppression_m3": self.dust_suppression_m3,
            "reclaim_m3": self.reclaim_m3,
            "dewater_to_tsf_m3": self.dewater_to_tsf_m3,
            "channel_flow_m3": self.channel_flow_m3,
            "pump_transfer_m3": self.pump_transfer_m3,
            "overflow_to_pit_m3": self.overflow_to_pit_m3,
            "tsf_pond_m3": float(tsf_pond_m3),
            "water_ponds_m3": float(water_ponds_m3),
            "pit_water_m3": self.pit_water_m3,
            "storage_m3": storage,
            "water_balance_error_m3": water_err,
            "plant_tailings_t": float(plant_tailings_t),
            "tsf_solids_t": float(tsf_solids_t),
            "uncontained_tailings_t": self.uncontained_tailings_t,
            "solids_balance_error_t": solids_err,
            "naf_waste_t": self.naf_waste_t,
            "paf_waste_segregated_t": self.paf_waste_segregated_t,
            "paf_waste_unsegregated_t": self.paf_waste_unsegregated_t,
            "waste_split_error_t": waste_split_err,
            "ard_acidity_kg": self.ard_acidity_kg,
            "ard_neutralized_kg": self.ard_neutralized_kg,
            "ard_untreated_kg": self.ard_untreated_kg,
            "lime_consumed_kg": self.lime_consumed_kg,
            "acidity_balance_error_kg": acidity_err,
        }


def export_water_balance_csv(sim) -> str:
    """Export closed site water balance, TSF/pond states & 12-month climate regime as CSV (Phase 13E)."""
    import csv
    import io

    wb = sim.water_balance()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["section", "item", "value", "unit", "notes"])
    sim_days = float(sim.env.now) / 86400.0
    w.writerow(["metadata", "sim_days", f"{sim_days:.4f}", "days", ""])
    w.writerow(["metadata", "climate_profile", str(getattr(sim, "climate_profile", "steady")), "", ""])
    w.writerow(["metadata", "deposit", str(getattr(sim.block_model, "deposit", "gold")), "", ""])
    w.writerow(["metadata", "zero_discharge", str(bool(getattr(sim, "zero_discharge", True))), "", ""])

    ledger_rows = [
        ("inflow", "makeup_m3", "m3", "Fresh make-up water drawn for plant"),
        ("inflow", "rainfall_m3", "m3", "Direct precipitation onto pits, ponds & TSF"),
        ("inflow", "groundwater_m3", "m3", "Pit wall & floor groundwater inflow"),
        ("inflow", "runoff_in_m3", "m3", "Contact runoff from disturbed pads"),
        ("inflow", "inflows_m3", "m3", "Total site inflows"),
        ("outflow", "evaporation_m3", "m3", "Open-water, moist-beach & WT1 dust-spray evaporation"),
        ("outflow", "seepage_m3", "m3", "TSF basal seepage"),
        ("outflow", "entrained_m3", "m3", "Interstitial pore water locked in settled tailings"),
        ("outflow", "river_discharge_m3", "m3", "Controlled off-site discharge"),
        ("outflow", "outflows_m3", "m3", "Total site outflows"),
        ("breakdown", "dust_suppression_m3", "m3", "WT1 haul-road dust-suppression spray (included in evaporation_m3)"),
        ("internal", "reclaim_m3", "m3", "TSF supernatant water recycled to plant"),
        ("internal", "dewater_to_tsf_m3", "m3", "Pit sump water pumped to TSF"),
        ("internal", "channel_flow_m3", "m3", "Gravity drainage channel transfer"),
        ("internal", "pump_transfer_m3", "m3", "Pressurized pump/pipe water transfer"),
        ("storage", "tsf_pond_m3", "m3", "Supernatant pond stored across TSFs"),
        ("storage", "water_ponds_m3", "m3", "Water stored across site ponds"),
        ("storage", "pit_water_m3", "m3", "Water stored in pit sumps"),
        ("storage", "storage_m3", "m3", "Total site water storage"),
        ("closure", "water_balance_error_m3", "m3", "inflows - outflows - storage"),
        ("solids", "plant_tailings_t", "t", "Tailings solids discharged by plant"),
        ("solids", "tsf_solids_t", "t", "Tailings solids stored in TSFs"),
        ("solids", "solids_balance_error_t", "t", "Tailings solids residual"),
        ("ard", "ard_acidity_kg", "kg_CaCO3", "Total ARD acidity load"),
        ("ard", "lime_consumed_kg", "kg_CaOH2", "Hydrated lime dosed for neutralization"),
    ]
    for sec, key, unit, note in ledger_rows:
        w.writerow([sec, key, f"{float(wb.get(key, 0.0)):.6f}", unit, note])

    for tid, tsf in sorted(sim.mine_layout.tsfs.items()):
        w.writerow(["tsf", f"tsf_{tid}_solids_t", f"{tsf.solids_t:.3f}", "t", f"dam_h={tsf.dam_height_m:.2f}m"])
        w.writerow(["tsf", f"tsf_{tid}_pond_m3", f"{tsf.pond_volume_m3:.3f}", "m3", f"freeboard={tsf.freeboard_m:.3f}m"])
        w.writerow(["tsf", f"tsf_{tid}_eff_evap_area_m2", f"{tsf.effective_evap_area_m2():.2f}", "m2", f"basin={tsf.area_m2:.1f}m2"])

    for wpid, wp in sorted(sim.mine_layout.water_ponds.items()):
        w.writerow([
            "pond",
            f"pond_{wpid}_volume_m3",
            f"{wp.volume_m3:.3f}",
            "m3",
            f"kind={wp.kind},usable_cap={wp.usable_capacity_m3:.1f}m3,gross_cap={wp.capacity_m3:.1f}m3",
        ])
        w.writerow([
            "pond",
            f"pond_{wpid}_overflow_m3",
            f"{wp.overflow_m3:.3f}",
            "m3",
            f"last_rate={wp.last_overflow_m3_day:.1f}m3/day",
        ])

    prof = str(getattr(sim, "climate_profile", "steady") or "steady")
    if prof == "steady":
        r_arr = [float(sim.rainfall_mm_day)] * 12
        e_arr = [float(sim.evaporation_mm_day)] * 12
    elif prof == "custom" and getattr(sim, "custom_monthly_rain", None) and getattr(sim, "custom_monthly_evap", None):
        r_arr = [float(v) for v in sim.custom_monthly_rain]
        e_arr = [float(v) for v in sim.custom_monthly_evap]
    else:
        spec = CLIMATE_PROFILES.get(prof, CLIMATE_PROFILES["steady"])
        r_arr = [float(v) for v in (spec.get("monthly_rain_mm_day") or [sim.rainfall_mm_day] * 12)]
        e_arr = [float(v) for v in (spec.get("monthly_evap_mm_day") or [sim.evaporation_mm_day] * 12)]
    for m_idx in range(12):
        r_v = float(r_arr[m_idx]) if m_idx < len(r_arr) else float(sim.rainfall_mm_day)
        e_v = float(e_arr[m_idx]) if m_idx < len(e_arr) else float(sim.evaporation_mm_day)
        w.writerow(["climate", f"month_{m_idx + 1:02d}_rain_mm_day", f"{r_v:.3f}", "mm/day", f"evap={e_v:.3f}mm/day"])

    return buf.getvalue()
