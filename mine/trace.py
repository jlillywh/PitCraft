"""Machine-readable simulation step tracer for E2E verification (Stages V1–V7).

Pure Python (zero Django imports). Captures per-step time series of blueprint,
construction, mass, volume, metal, water, cashflow, energy/carbon, and closure
invariants and exports cleanly to JSON or CSV.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any


class SimTracer:
    """Collects structured per-step simulation records for verification & audit."""

    def __init__(self, stage: str, scenario: str = "") -> None:
        self.stage = str(stage)
        self.scenario = str(scenario)
        self.rows: list[dict[str, Any]] = []

    def record(self, sim_time_s: float, **metrics: Any) -> dict[str, Any]:
        row: dict[str, Any] = {
            "step": len(self.rows) + 1,
            "sim_time_s": round(float(sim_time_s), 3),
            "sim_day": round(float(sim_time_s) / 86400.0, 4),
        }
        row.update(metrics)
        self.rows.append(row)
        return row

    def record_sim(self, sim, **extra: Any) -> dict[str, Any]:
        """Capture a standard physics, mass, metal, water, and economics snapshot from MineSim."""
        now_s = float(sim.env.now)
        mb = sim.mass_balance()
        wb = sim.water_balance()
        ec = sim.economics()
        lc = sim.lifecycle_economics(ec)
        bp = sim.blueprint.snapshot()
        return self.record(
            now_s,
            dug_t=round(float(sim.dug_t), 3),
            ore_dug_t=round(float(sim.ore_dug_t), 3),
            waste_dug_t=round(float(sim.waste_dug_t), 3),
            ore_processed_t=round(float(sim.ore_processed_t), 3),
            gold_recovered_oz=round(float(ec["gold_recovered_oz"]), 4),
            cu_recovered_t=round(float(ec["cu_recovered_t"]), 4),
            fe_recovered_t=round(float(ec["fe_recovered_t"]), 3),
            mass_balance_error_t=float(mb["error_t"]),
            water_balance_error_m3=float(wb["water_balance_error_m3"]),
            solids_balance_error_t=float(wb["solids_balance_error_t"]),
            revenue_usd=float(ec["revenue_usd"]),
            total_cost_usd=float(ec["total_cost_usd"]),
            capex_usd=float(ec["capex_usd"]),
            cash_balance_usd=float(ec["cash_balance_usd"]),
            npv_usd=float(lc["npv_usd"]),
            waste_rehab_pct=float(lc["waste_rehab_pct"]),
            bp_built_tasks=int(bp["built_tasks"]),
            bp_total_tasks=int(bp["total_tasks"]),
            bp_overall_progress=float(bp["overall_progress"]),
            **extra,
        )

    def max_abs(self, key: str) -> float:
        vals = [abs(float(r[key])) for r in self.rows if key in r and r[key] is not None]
        return max(vals) if vals else 0.0

    def is_monotonic_nondecreasing(self, key: str, tol: float = 1e-9) -> bool:
        prev = None
        for r in self.rows:
            if key not in r or r[key] is None:
                continue
            cur = float(r[key])
            if prev is not None and cur < prev - tol:
                return False
            prev = cur
        return True

    def write_json(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "stage": self.stage,
            "scenario": self.scenario,
            "count": len(self.rows),
            "rows": self.rows,
        }
        p.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return p

    def write_csv(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        if not self.rows:
            p.write_text("", encoding="utf-8")
            return p
        fieldnames: list[str] = []
        seen: set[str] = set()
        for r in self.rows:
            for k in r.keys():
                if k not in seen:
                    seen.add(k)
                    fieldnames.append(k)
        with p.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=fieldnames)
            w.writeheader()
            w.writerows(self.rows)
        return p
