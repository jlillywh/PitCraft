"""Phase 16c & 16d: Kuz-Ram Blasting Fragmentation & Fuel/Energy/Carbon (Scope 1 & 2) Ledger.

Physically honest, student-readable mining engineering models:
- Kuz-Ram fragmentation (Cunningham 1983/2005): couples explosive powder factor (kg/t)
  to rock P80 (mm) and Mine-to-Mill crusher/grinding throughput & specific energy (kWh/t).
- Scope 1 & 2 GHG Ledger: haul truck & excavator diesel (2.68 kg CO2e/L), ANFO detonation
  (0.17 kg CO2e/kg), and processing plant grid power (kWh/t * grid emission factor).
"""
from __future__ import annotations

import math

DIESEL_KG_CO2_PER_L = 2.68     # IPCC standard diesel combustion factor
ANFO_KG_CO2_PER_KG = 0.17      # Bulk ANFO detonation emission factor

ROUTE_BASE_KWH_T: dict[str, float] = {
    "cil": 26.0,
    "flotation": 22.0,
    "beneficiation": 12.0,
    "heap_leach": 6.0,
}


def compute_kuz_ram(
    powder_factor_kg_t: float,
    *,
    rock_factor_a: float = 4.2,
    density_t_m3: float = 2.7,
    rws_anfo: float = 100.0,
    uniformity_n: float = 1.35,
    baseline_p80_mm: float = 185.0,
) -> dict:
    """Compute Kuz-Ram mean size X50, P80 (mm), and Mine-to-Mill throughput/energy multipliers."""
    pf = max(0.12, min(0.60, float(powder_factor_kg_t)))
    # Explosive charge per m3 (kg/m3) -> V0/Q = 1 / (pf * density)
    q_kg_m3 = max(0.25, pf * float(density_t_m3))
    v0_over_q = 1.0 / q_kg_m3
    # Reference single-hole charge ~250 kg ANFO (standard 165 mm production blasthole, 10 m bench)
    q_hole_kg = 250.0 * (pf / 0.25)
    # Cunningham Kuz-Ram X50 in cm -> convert to mm (*10)
    x50_cm = float(rock_factor_a) * (v0_over_q ** 0.8) * (q_hole_kg ** (1.0 / 6.0)) * ((115.0 / float(rws_anfo)) ** 0.633)
    x50_mm = max(35.0, x50_cm * 10.0)
    # Rosin-Rammler P80 from X50: P80 = X50 * (ln(5) / ln(2))^(1/n)
    rr_ratio = (math.log(5.0) / math.log(2.0)) ** (1.0 / max(0.8, float(uniformity_n)))
    p80_mm = max(55.0, min(600.0, x50_mm * rr_ratio))

    # Mine-to-Mill coupling: finer P80 boosts mill throughput and reduces specific grinding kWh/t
    ratio = baseline_p80_mm / p80_mm
    mill_throughput_mult = max(0.82, min(1.20, ratio ** 0.28))
    mill_energy_mult = max(0.80, min(1.25, (p80_mm / baseline_p80_mm) ** 0.35))

    if p80_mm <= 145.0:
        frag_label = "Fine (high mill throughput)"
    elif p80_mm <= 210.0:
        frag_label = "Optimal (balanced blast/mill)"
    else:
        frag_label = "Coarse (boulders slow crusher)"

    return {
        "powder_factor_kg_t": round(pf, 3),
        "x50_mm": round(x50_mm, 1),
        "p80_mm": round(p80_mm, 1),
        "mill_throughput_mult": round(mill_throughput_mult, 3),
        "mill_energy_mult": round(mill_energy_mult, 3),
        "fragmentation_label": frag_label,
    }


def compute_energy_carbon_ledger(
    cfg: dict,
    *,
    dug_t: float,
    haul_tkm: float,
    explosives_kg: float,
    ore_processed_t: float,
    plant_route: str = "cil",
    max_route_grade_pct: float = 0.0,
    mill_energy_mult: float = 1.0,
    plant_ore_by_route: dict[str, float] | None = None,
) -> dict:
    """Compute Scope 1 (diesel + ANFO) and Scope 2 (plant electricity) energy & CO2e ledger."""
    en = cfg.get("energy", {})
    diesel_haul_l_tkm = float(en.get("diesel_haul_l_per_tkm", 0.045))
    diesel_dig_l_t = float(en.get("diesel_dig_l_per_t", 0.18))
    grid_kg_co2_kwh = float(en.get("grid_kg_co2_per_kwh", 0.42))

    grade_mult = 1.0 + 0.04 * max(0.0, float(max_route_grade_pct))
    haul_diesel_l = max(0.0, float(haul_tkm)) * diesel_haul_l_tkm * grade_mult
    dig_diesel_l = max(0.0, float(dug_t)) * diesel_dig_l_t
    total_diesel_l = haul_diesel_l + dig_diesel_l

    e_mult = max(0.75, min(1.30, float(mill_energy_mult)))
    if plant_ore_by_route and sum(max(0.0, float(v)) for v in plant_ore_by_route.values()) > 0.0:
        tot_route_ore = sum(max(0.0, float(v)) for v in plant_ore_by_route.values())
        plant_kwh = sum(
            max(0.0, float(v)) * float(ROUTE_BASE_KWH_T.get(str(r or "cil").lower(), 26.0)) * e_mult
            for r, v in plant_ore_by_route.items()
        )
        eff_kwh_t = plant_kwh / tot_route_ore
    else:
        base_kwh_t = float(ROUTE_BASE_KWH_T.get(str(plant_route or "cil").lower(), 26.0))
        eff_kwh_t = base_kwh_t * e_mult
        plant_kwh = max(0.0, float(ore_processed_t)) * eff_kwh_t

    scope1_co2_t = (total_diesel_l * DIESEL_KG_CO2_PER_L + max(0.0, float(explosives_kg)) * ANFO_KG_CO2_PER_KG) / 1000.0
    scope2_co2_t = (plant_kwh * grid_kg_co2_kwh) / 1000.0
    total_co2_t = scope1_co2_t + scope2_co2_t
    denom_t = max(float(ore_processed_t), float(dug_t), 1.0)
    co2_kg_per_t = (total_co2_t * 1000.0) / denom_t if (ore_processed_t > 0 or dug_t > 0) else 0.0

    if co2_kg_per_t <= 8.0:
        rating = "A (Low Carbon)"
    elif co2_kg_per_t <= 16.0:
        rating = "B (Industry Typical)"
    else:
        rating = "C (High Intensity)"

    return {
        "diesel_total_l": round(total_diesel_l, 1),
        "diesel_haul_l": round(haul_diesel_l, 1),
        "diesel_dig_l": round(dig_diesel_l, 1),
        "plant_kwh": round(plant_kwh, 1),
        "mill_kwh_per_t": round(eff_kwh_t, 2),
        "scope1_co2_t": round(scope1_co2_t, 2),
        "scope2_co2_t": round(scope2_co2_t, 2),
        "total_co2_t": round(total_co2_t, 2),
        "co2_kg_per_t": round(co2_kg_per_t, 2),
        "carbon_rating": rating,
    }
