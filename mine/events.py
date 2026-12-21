"""Phase 18A: Living Mine News Ticker — deterministic, seed-reproducible market & weather events.

Every event is physically and economically honest:
  - Price rallies/dips accrue revenue deltas ONLY on metal poured during the active window.
  - Fuel spikes and expedited repairs accrue real OPEX/CAPEX dollars in the live cash ledger.
  - Cloudbursts trigger the real hydrology storm engine (0.0 m3 water balance error).
  - Mechanical breakdowns reduce real fleet availability until repaired.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

DAY_S = 86400.0
HOUR_S = 3600.0

EVENT_KINDS = ("metal_rally", "metal_dip", "fuel_spike", "cloudburst", "truck_breakdown")


def _commodity_label(deposit: str) -> tuple[str, str]:
    d = str(deposit or "gold").lower()
    if d == "copper":
        return "Copper", "Cu"
    if d == "iron":
        return "Iron Ore", "Fe"
    if d == "gold_copper":
        return "Gold-Copper", "Au/Cu"
    return "Gold", "Au"


@dataclass
class NewsEvent:
    id: int
    kind: str
    headline: str
    ticker_label: str
    category: str  # "market" | "weather" | "fleet"
    why: str
    start_s: float
    end_s: float
    option_a: dict[str, str]
    option_b: dict[str, str]
    price_mult: float = 1.0
    fuel_mult: float = 1.0
    plant_rate_mult: float = 1.0
    plant_wear_usd_t: float = 0.0
    availability_mult: float = 1.0
    storm_depth_mm: float = 0.0
    storm_duration_h: float = 0.0
    chosen: str | None = None
    resolution_note: str = ""

    def is_active(self, now_s: float) -> bool:
        return self.start_s <= now_s < self.end_s

    def to_dict(self, now_s: float = 0.0) -> dict[str, Any]:
        rem_h = max(0.0, (self.end_s - now_s) / HOUR_S)
        return {
            "id": self.id,
            "kind": self.kind,
            "headline": self.headline,
            "ticker_label": self.ticker_label,
            "category": self.category,
            "why": self.why,
            "start_s": round(self.start_s, 1),
            "end_s": round(self.end_s, 1),
            "remaining_hours": round(rem_h, 1),
            "active": self.is_active(now_s),
            "option_a": dict(self.option_a),
            "option_b": dict(self.option_b),
            "price_mult": round(self.price_mult, 3),
            "fuel_mult": round(self.fuel_mult, 3),
            "plant_rate_mult": round(self.plant_rate_mult, 3),
            "plant_wear_usd_t": round(self.plant_wear_usd_t, 2),
            "availability_mult": round(self.availability_mult, 3),
            "storm_depth_mm": round(self.storm_depth_mm, 1),
            "storm_duration_h": round(self.storm_duration_h, 1),
            "chosen": self.chosen,
            "resolution_note": self.resolution_note,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "NewsEvent":
        return cls(
            id=int(d["id"]),
            kind=str(d["kind"]),
            headline=str(d["headline"]),
            ticker_label=str(d["ticker_label"]),
            category=str(d.get("category", "market")),
            why=str(d.get("why", "")),
            start_s=float(d["start_s"]),
            end_s=float(d["end_s"]),
            option_a=dict(d.get("option_a") or {}),
            option_b=dict(d.get("option_b") or {}),
            price_mult=float(d.get("price_mult", 1.0)),
            fuel_mult=float(d.get("fuel_mult", 1.0)),
            plant_rate_mult=float(d.get("plant_rate_mult", 1.0)),
            plant_wear_usd_t=float(d.get("plant_wear_usd_t", 0.0)),
            availability_mult=float(d.get("availability_mult", 1.0)),
            storm_depth_mm=float(d.get("storm_depth_mm", 0.0)),
            storm_duration_h=float(d.get("storm_duration_h", 0.0)),
            chosen=d.get("chosen"),
            resolution_note=str(d.get("resolution_note", "")),
        )


class EventEngine:
    """Seed-reproducible schedule of student-friendly mining market & weather events."""

    def __init__(self, seed: int = 42, deposit: str = "gold", enabled: bool = True) -> None:
        self.seed = int(seed)
        self.deposit = str(deposit or "gold")
        self.enabled = bool(enabled)
        self._rng = random.Random(self.seed * 7919 + 1801)
        self._next_id = 1
        # Give students a calm 5-7 day early-game runway before the first news event arrives
        self._next_schedule_s = 5.0 * DAY_S + self._rng.uniform(0.0, 2.0 * DAY_S)
        self._deck: list[str] = []
        self.events: list[NewsEvent] = []
        self.pending_event_id: int | None = None

    def _next_kind(self) -> str:
        if not self._deck:
            self._deck = list(EVENT_KINDS)
            self._rng.shuffle(self._deck)
        return self._deck.pop(0)

    def make_event(self, kind: str, now_s: float) -> NewsEvent:
        k = str(kind).strip().lower()
        if k not in EVENT_KINDS:
            raise ValueError(f"Unknown event kind '{kind}'. Choose one of: {', '.join(EVENT_KINDS)}.")
        cname, sym = _commodity_label(self.deposit)
        eid = self._next_id
        self._next_id += 1

        if k == "metal_rally":
            return NewsEvent(
                id=eid,
                kind=k,
                headline=f"{cname} Spot Price Rallies +18%!",
                ticker_label=f"{sym} RALLY +18%",
                category="market",
                why=(
                    f"Global {cname.lower()} demand spiked! Every unit poured over the next 4 days earns +18% more revenue. "
                    "You can push your plant harder (+15% throughput, +$0.80/t liner wear) or bank steady high-margin output."
                ),
                start_s=now_s,
                end_s=now_s + 4.0 * DAY_S,
                price_mult=1.18,
                option_a={
                    "label": "Ramp Mill +15% Throughput",
                    "hint": "+15% feed rate & +$0.80/t wear OPEX for 4 d — capture peak prices!",
                },
                option_b={
                    "label": "Hold Steady & Bank Margin",
                    "hint": "Keep normal mill rate, zero extra wear, enjoy +18% spot price.",
                },
            )
        if k == "metal_dip":
            return NewsEvent(
                id=eid,
                kind=k,
                headline=f"{cname} Market Dip (-15% Spot Price)",
                ticker_label=f"{sym} DIP -15%",
                category="market",
                why=(
                    f"{cname} prices softened -15% for the next 4 days. Mining engineers often respond by raising "
                    "the cut-off grade (+20%) to feed only richer ore to the mill while margins are tight."
                ),
                start_s=now_s,
                end_s=now_s + 4.0 * DAY_S,
                price_mult=0.85,
                option_a={
                    "label": "High-Grade (+20% Cutoff)",
                    "hint": "Raise cutoff grade +20% to send richer ore to the plant and protect margin.",
                },
                option_b={
                    "label": "Keep Current Mine Plan",
                    "hint": "Maintain existing cutoff grade and steady mill throughput.",
                },
            )
        if k == "fuel_spike":
            return NewsEvent(
                id=eid,
                kind=k,
                headline="Diesel Fuel Spike (+35% Haul Fuel Cost)",
                ticker_label="DIESEL +35%",
                category="market",
                why=(
                    "Regional diesel prices surged +35% for 3 days, raising haulage OPEX per tonne moved. "
                    "Switching to Queue-Aware GPS Dispatch cuts truck idle queueing and trims fuel waste."
                ),
                start_s=now_s,
                end_s=now_s + 3.0 * DAY_S,
                fuel_mult=1.35,
                option_a={
                    "label": "Enable Queue-Aware GPS Dispatch",
                    "hint": "Optimize shovel-truck routing to cut idle queue burn during the spike.",
                },
                option_b={
                    "label": "Absorb Fuel Surcharge",
                    "hint": "Keep current dispatch settings and pay the +35% fuel surcharge.",
                },
            )
        if k == "cloudburst":
            return NewsEvent(
                id=eid,
                kind=k,
                headline="Storm Warning: 85 mm Cloudburst Inbound!",
                ticker_label="CLOUDBURST 85mm",
                category="weather",
                why=(
                    "Meteorologists forecast a heavy 85 mm / 12 h cloudburst over your catchment. "
                    "Activating pit dewatering pumps immediately keeps your sump dry so excavators don't flood!"
                ),
                start_s=now_s,
                end_s=now_s + 12.0 * HOUR_S,
                storm_depth_mm=85.0,
                storm_duration_h=12.0,
                option_a={
                    "label": "Pre-Emptive Dewatering Surge",
                    "hint": "Force Pit Dewatering ON and brace ponds for the real 85 mm / 12 h storm.",
                },
                option_b={
                    "label": "Ride Out Storm As-Is",
                    "hint": "Leave current pump settings unchanged as the 85 mm / 12 h storm hits.",
                },
            )
        # truck_breakdown
        return NewsEvent(
            id=eid,
            kind=k,
            headline="Haul Fleet Breakdown: Transmission Fault",
            ticker_label="FLEET REPAIR",
            category="fleet",
            why=(
                "A haul truck suffered a transmission fault on the ramp, cutting fleet availability. "
                "You can pay $35,000 for an expedited field repair (2 h downtime) or wait for the standard shop (12 h)."
            ),
            start_s=now_s,
            end_s=now_s + 12.0 * HOUR_S,
            availability_mult=0.75,
            option_a={
                "label": "Expedited Field Repair ($35k)",
                "hint": "Pay $35,000 maintenance cost to cut downtime from 12 h to 2 h.",
            },
            option_b={
                "label": "Standard Workshop ($0 Extra)",
                "hint": "Save $35,000 cash; run at 75% fleet availability for 12 h.",
            },
        )

    def maybe_trigger(self, now_s: float, *, mine_operating: bool) -> NewsEvent | None:
        """Deterministically trigger the next scheduled event once the mine is operating.

        Playtest-tuned pacing:
          - Never stacks while a pending popup is unanswered.
          - Never interrupts while another market/weather event is still active.
          - Guarantees at least 2.0 calm days after the previous event ends before firing again.
        """
        if not self.enabled or not mine_operating:
            return None
        if self.pending_event_id is not None:
            return None
        if self.active_events(now_s):
            return None
        if self.events:
            last_end = max(ev.end_s for ev in self.events)
            if now_s < last_end + 2.0 * DAY_S:
                return None
        if now_s < self._next_schedule_s:
            return None
        ev = self.trigger(now_s)
        self._next_schedule_s = now_s + (7.5 + self._rng.uniform(0.0, 3.0)) * DAY_S
        return ev

    def trigger(self, now_s: float, kind: str | None = None) -> NewsEvent:
        k = kind if kind else self._next_kind()
        ev = self.make_event(k, now_s)
        self.events.append(ev)
        if len(self.events) > 25:
            self.events = self.events[-25:]
        self.pending_event_id = ev.id
        return ev

    def get_event(self, event_id: int | None = None) -> NewsEvent | None:
        if event_id is None:
            event_id = self.pending_event_id
        if event_id is None:
            return None
        for ev in reversed(self.events):
            if ev.id == int(event_id):
                return ev
        return None

    def active_events(self, now_s: float) -> list[NewsEvent]:
        return [ev for ev in self.events if ev.is_active(now_s)]

    def price_mult(self, now_s: float) -> float:
        m = 1.0
        for ev in self.active_events(now_s):
            m *= ev.price_mult
        return m

    def fuel_mult(self, now_s: float) -> float:
        m = 1.0
        for ev in self.active_events(now_s):
            m *= ev.fuel_mult
        return m

    def plant_rate_mult(self, now_s: float) -> float:
        m = 1.0
        for ev in self.active_events(now_s):
            m *= ev.plant_rate_mult
        return m

    def plant_wear_usd_t(self, now_s: float) -> float:
        return sum(ev.plant_wear_usd_t for ev in self.active_events(now_s))

    def availability_mult(self, now_s: float) -> float:
        m = 1.0
        for ev in self.active_events(now_s):
            m *= ev.availability_mult
        return max(0.50, min(1.0, m))

    def snapshot(self, now_s: float, cfg: dict[str, Any]) -> dict[str, Any]:
        ec = cfg.get("economics", {})
        pm = self.price_mult(now_s)
        active = [ev.to_dict(now_s) for ev in self.active_events(now_s)]
        pending = self.get_event(self.pending_event_id)
        return {
            "enabled": self.enabled,
            "seed": self.seed,
            "price_mult": round(pm, 3),
            "fuel_mult": round(self.fuel_mult(now_s), 3),
            "plant_rate_mult": round(self.plant_rate_mult(now_s), 3),
            "availability_mult": round(self.availability_mult(now_s), 3),
            "spot_prices": {
                "gold_usd_oz": round(float(ec.get("gold_price_usd_oz", 2600.0)) * pm, 0),
                "copper_usd_t": round(float(ec.get("copper_price_usd_t", 9120.0)) * pm, 0),
                "iron_usd_t": round(float(ec.get("iron_price_usd_t", 110.0)) * pm, 1),
            },
            "pending_event": pending.to_dict(now_s) if pending and pending.chosen is None else None,
            "active_events": active,
            "recent_history": [ev.to_dict(now_s) for ev in self.events[-5:]],
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "seed": self.seed,
            "deposit": self.deposit,
            "enabled": self.enabled,
            "next_id": self._next_id,
            "next_schedule_s": round(self._next_schedule_s, 1),
            "deck": list(self._deck),
            "pending_event_id": self.pending_event_id,
            "events": [ev.to_dict(0.0) for ev in self.events],
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None, *, seed: int = 42, deposit: str = "gold") -> "EventEngine":
        if not isinstance(d, dict):
            return cls(seed=seed, deposit=deposit)
        eng = cls(
            seed=int(d.get("seed", seed)),
            deposit=str(d.get("deposit", deposit)),
            enabled=bool(d.get("enabled", True)),
        )
        eng._next_id = int(d.get("next_id", 1))
        eng._next_schedule_s = float(d.get("next_schedule_s", 4.0 * DAY_S))
        eng._deck = [str(x) for x in d.get("deck", []) if str(x) in EVENT_KINDS]
        eng.pending_event_id = d.get("pending_event_id")
        eng.events = [NewsEvent.from_dict(ev) for ev in d.get("events", [])]
        return eng
