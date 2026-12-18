"""Tailings Storage Facility (TSF) and site-wide water & solids balance (Phase 6).

Every water and solids flow is accounted for so both balances close identically:

    Water (m3):
        (makeup + rainfall + groundwater)
        - (evaporation + seepage + entrained_pore_water + river_discharge)
        == tsf_pond_m3 + pit_water_m3

    Tailings solids (t):
        plant_tailings_solids_t == tsf_solids_t + uncontained_tailings_t
        tsf_beach_volume_m3 == tsf_solids_t / dry_density_t_m3
"""
from __future__ import annotations

from dataclasses import dataclass

from .terrain import EPS, Terrain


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

    def deposit_solids(self, solids_t: float, dry_density_t_m3: float) -> float:
        """Deposit ``solids_t`` of settled tailings, raising the TSF beach cells uniformly."""
        s = max(0.0, float(solids_t))
        if s <= EPS:
            return 0.0
        vol = s / float(dry_density_t_m3)
        dz = vol / self.area_m2
        flat = self.terrain.flat
        for idx in self.cells:
            self.terrain.set_flat(int(idx), float(flat[idx]) + dz)
        self.solids_t += s
        self.beach_volume_m3 += vol
        return vol

    def to_dict(self, tsf_id: int) -> dict:
        return {
            "id": tsf_id,
            "rect": list(self.rect),
            "dam_height_m": round(self.dam_height_m, 2),
            "min_freeboard_m": round(self.min_freeboard_m, 2),
            "base_elevation_m": round(self.base_elevation_m, 2),
            "crest_elevation_m": round(self.crest_elevation_m, 2),
            "solids_t": round(self.solids_t, 1),
            "beach_volume_m3": round(self.beach_volume_m3, 1),
            "beach_elevation_m": round(self.beach_elevation_m, 2),
            "pond_volume_m3": round(self.pond_volume_m3, 1),
            "pond_depth_m": round(self.pond_depth_m, 2),
            "pond_elevation_m": round(self.pond_elevation_m, 2),
            "freeboard_m": round(self.freeboard_m, 2),
        }


@dataclass
class WaterBalance:
    """Cumulative mine-wide water & tailings solids balance ledger."""
    # External water inflows (m3)
    makeup_m3: float = 0.0
    rainfall_m3: float = 0.0
    groundwater_m3: float = 0.0
    # External water outflows (m3)
    evaporation_m3: float = 0.0
    seepage_m3: float = 0.0
    entrained_m3: float = 0.0
    river_discharge_m3: float = 0.0
    # Internal transfers (m3; cancel across the site boundary)
    reclaim_m3: float = 0.0
    dewater_to_tsf_m3: float = 0.0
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
    ) -> dict:
        inflows = self.makeup_m3 + self.rainfall_m3 + self.groundwater_m3
        outflows = self.evaporation_m3 + self.seepage_m3 + self.entrained_m3 + self.river_discharge_m3
        storage = float(tsf_pond_m3) + self.pit_water_m3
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
            "outflows_m3": outflows,
            "evaporation_m3": self.evaporation_m3,
            "seepage_m3": self.seepage_m3,
            "entrained_m3": self.entrained_m3,
            "river_discharge_m3": self.river_discharge_m3,
            "reclaim_m3": self.reclaim_m3,
            "dewater_to_tsf_m3": self.dewater_to_tsf_m3,
            "tsf_pond_m3": float(tsf_pond_m3),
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
