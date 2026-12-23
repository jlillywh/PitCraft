"""Synthetic 3D mineral block model with ore domains and multi-commodity presets (Phase 4 + Phase 8).

Supports four realistic open-pit deposit presets:
- ``gold``: Gold-only deposit (Au g/t, CIL / heap leach)
- ``gold_copper``: Polymetallic Au-Cu porphyry (shallow Au cap + deeper Cu-Au sulfide core)
- ``copper``: Copper porphyry deposit (Cu %, flotation / oxide leach)
- ``iron``: Banded iron / hematitic ironstone deposit (Fe %, crush-screen & beneficiation)

Every block also carries a weathering/lithology domain (0=overburden, 1=oxide,
2=transition, 3=sulfide) and an acid-forming (PAF vs. NAF) classification.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

TROY_OZ_G = 31.1034768  # exact grams per troy ounce
EPS = 1e-9

DOMAIN_OVERBURDEN = 0
DOMAIN_OXIDE = 1
DOMAIN_TRANSITION = 2
DOMAIN_SULFIDE = 3

DOMAIN_NAMES: tuple[str, ...] = ("overburden", "oxide", "transition", "sulfide")

# Educational geological strata descriptions keyed by (deposit, domain)
STRATA_INFO: dict[str, dict[str, dict]] = {
    "gold": {
        "overburden": {"code": "OVB", "lithology": "Alluvium & colluvium", "texture": "Unconsolidated soil, sand & gravel", "rqd_base": 30},
        "oxide": {"code": "OXD", "lithology": "Oxidized saprolite", "texture": "Limonite-stained clay & weathered host rock; free-milling gold", "rqd_base": 54},
        "transition": {"code": "TRN", "lithology": "Transition rock", "texture": "Partially oxidized rock with minor fresh pyrite veinlets", "rqd_base": 70},
        "sulfide": {"code": "SUL", "lithology": "Fresh pyritic host rock", "texture": "Competent quartz-veined bedrock with disseminated pyrite (PAF)", "rqd_base": 86},
    },
    "gold_copper": {
        "overburden": {"code": "OVB", "lithology": "Alluvium & colluvium", "texture": "Unconsolidated valley fill & weathered regolith", "rqd_base": 30},
        "oxide": {"code": "OXD", "lithology": "Oxide gold cap", "texture": "Iron-oxide gossan & weathered porphyry with malachite stains", "rqd_base": 55},
        "transition": {"code": "TRN", "lithology": "Supergene transition", "texture": "Mixed oxides with secondary chalcocite & covellite enrichment", "rqd_base": 72},
        "sulfide": {"code": "SUL", "lithology": "Hypogene Au-Cu porphyry", "texture": "Fresh intrusive stockwork with chalcopyrite + pyrite (PAF)", "rqd_base": 88},
    },
    "copper": {
        "overburden": {"code": "OVB", "lithology": "Alluvium & leached cap", "texture": "Barren weathered cover & leached iron-oxide cap", "rqd_base": 32},
        "oxide": {"code": "OXD", "lithology": "Oxide copper blanket", "texture": "Green malachite & chrysocolla fractures in weathered rock", "rqd_base": 56},
        "transition": {"code": "TRN", "lithology": "Supergene enriched zone", "texture": "Chalcocite-coated fractures & transitional porphyry", "rqd_base": 73},
        "sulfide": {"code": "SUL", "lithology": "Primary Cu porphyry", "texture": "Competent intrusive with chalcopyrite-pyrite stockwork (PAF)", "rqd_base": 88},
    },
    "iron": {
        "overburden": {"code": "OVB", "lithology": "Lateritic canga & soil", "texture": "Weathered iron-rich duricrust & loose gravel cover", "rqd_base": 38},
        "oxide": {"code": "OXD", "lithology": "Supergene hematite beds", "texture": "Red-brown friable martite-goethite banded ironstone", "rqd_base": 66},
        "transition": {"code": "TRN", "lithology": "Martite-hematite BIF", "texture": "Interbedded silica & hematitic banded iron formation", "rqd_base": 78},
        "sulfide": {"code": "SUL", "lithology": "Primary magnetite BIF", "texture": "Dense dark-grey banded magnetite-chert bedrock (NAF)", "rqd_base": 90},
    },
}


def describe_strata_interval(
    deposit: str,
    domain: str,
    grade_val: float,
    cutoff_val: float,
    paf: bool,
    depth_m: float,
) -> dict:
    """Return educational lithology, alteration halo, and geotechnical RQD for a drill interval."""
    dep_map = STRATA_INFO.get(deposit, STRATA_INFO["gold"])
    meta = dep_map.get(domain, dep_map["overburden"])

    ratio = (float(grade_val) / max(float(cutoff_val), 1e-6)) if cutoff_val > 0 else 0.0
    if domain == "overburden":
        alteration = "Unaltered surficial cover"
    elif ratio >= 2.2:
        alteration = "Intense mineralized core / rich veining" if deposit != "iron" else "High-grade direct-shipping ironstone"
    elif ratio >= 1.0:
        alteration = "Ore-grade stockwork / mineralization" if deposit != "iron" else "Ore-grade banded ironstone"
    elif ratio >= 0.45:
        alteration = "Proximal alteration halo (ore nearby)"
    else:
        alteration = "Weakly altered barren host"

    # Slight deterministic RQD increase with depth inside each domain
    rqd = int(min(96, max(15, round(meta["rqd_base"] + min(depth_m * 0.12, 8.0)))))
    return {
        "rock_code": meta["code"],
        "lithology": meta["lithology"],
        "texture": meta["texture"],
        "alteration": alteration,
        "rqd_pct": rqd,
        "geochem": "PAF" if paf else "NAF",
    }

DEPOSIT_PRESETS: dict[str, dict] = {
    "gold": {
        "label": "Gold (Au)",
        "primary_element": "Au",
        "elements": ("Au",),
        "unit": "g/t",
        "default_cutoff": 0.8,
        "default_route": "cil",
        "paf_sulfide": True,
    },
    "gold_copper": {
        "label": "Gold-Copper Porphyry (Au + Cu)",
        "primary_element": "Au",
        "elements": ("Au", "Cu"),
        "unit": "g/t Au / % Cu",
        "default_cutoff": 0.6,
        "default_route": "flotation",
        "paf_sulfide": True,
    },
    "copper": {
        "label": "Copper Porphyry (Cu)",
        "primary_element": "Cu",
        "elements": ("Cu",),
        "unit": "% Cu",
        "default_cutoff": 0.35,
        "default_route": "flotation",
        "paf_sulfide": True,
    },
    "iron": {
        "label": "Iron Ore (Fe)",
        "primary_element": "Fe",
        "elements": ("Fe",),
        "unit": "% Fe",
        "default_cutoff": 50.0,
        "default_route": "beneficiation",
        "paf_sulfide": False,
    },
}

GEOLOGY_DIFFICULTIES: tuple[str, ...] = ("easy", "standard", "hard")
_DEP_TO_CODE = {"gold": "AU", "gold_copper": "AUCU", "copper": "CU", "iron": "FE"}
_CODE_TO_DEP = {v: k for k, v in _DEP_TO_CODE.items()}
_DIFF_TO_CODE = {"easy": "EASY", "standard": "STD", "hard": "HARD"}
_CODE_TO_DIFF = {"EASY": "easy", "STD": "standard", "STANDARD": "standard", "HARD": "hard"}


def encode_seed_code(deposit: str, difficulty: str, seed: int) -> str:
    """Format a human-readable shareable geology seed code (e.g. 'AU-EASY-42')."""
    dep = str(deposit or "gold").strip().lower()
    diff = str(difficulty or "standard").strip().lower()
    if dep not in _DEP_TO_CODE:
        raise ValueError(f"Unknown deposit {deposit!r}")
    if diff not in _DIFF_TO_CODE:
        raise ValueError(f"Unknown difficulty {difficulty!r}; choose easy, standard, or hard")
    return f"{_DEP_TO_CODE[dep]}-{_DIFF_TO_CODE[diff]}-{int(seed)}"


def decode_seed_code(code: str) -> dict:
    """Parse a shareable seed code (e.g. 'AU-EASY-42') into {deposit, difficulty, seed}."""
    raw = str(code or "").strip().upper()
    parts = raw.split("-")
    if len(parts) != 3 or any(not p for p in parts):
        raise ValueError("Seed code must match <DEPOSIT>-<DIFFICULTY>-<SEED>, e.g. 'AU-EASY-42'.")
    dep = _CODE_TO_DEP.get(parts[0])
    diff = _CODE_TO_DIFF.get(parts[1])
    if dep is None:
        raise ValueError(f"Unknown deposit prefix {parts[0]!r} (use AU, AUCU, CU, or FE).")
    if diff is None:
        raise ValueError(f"Unknown difficulty token {parts[1]!r} (use EASY, STD, or HARD).")
    try:
        seed = int(parts[2])
    except ValueError as exc:
        raise ValueError(f"Seed must be an integer, got {parts[2]!r}.") from exc
    if seed < 0 or seed > 2_147_483_647:
        raise ValueError("Seed must be between 0 and 2,147,483,647.")
    return {"deposit": dep, "difficulty": diff, "seed": seed}


def grams_to_oz(grams: float) -> float:
    """Convert grams of gold to troy ounces."""
    return float(grams) / TROY_OZ_G


@dataclass(frozen=True)
class OreZone:
    """Ellipsoidal mineralized zone in local mine coordinates."""
    name: str
    cx: float
    cy: float
    depth_m: float
    rx: float
    ry: float
    rz: float
    peak_grade_gt: float
    element: str = "Au"


@dataclass
class Drillhole:
    """One vertical exploration drillhole with downhole assay & lithology intervals."""
    id: int
    x: float
    y: float
    collar_z: float
    depth_m: float
    intervals: list[dict]
    primary_element: str = "Au"
    unit: str = "g/t"

    @property
    def max_grade_gt(self) -> float:
        if not self.intervals:
            return 0.0
        return max(float(iv["grade_gt"]) for iv in self.intervals)

    @property
    def avg_grade_gt(self) -> float:
        total_len = sum(float(iv["to_m"]) - float(iv["from_m"]) for iv in self.intervals)
        if total_len <= EPS:
            return 0.0
        weighted = sum(
            (float(iv["to_m"]) - float(iv["from_m"])) * float(iv["grade_gt"])
            for iv in self.intervals
        )
        return weighted / total_len

    @property
    def max_cu_pct(self) -> float:
        return max((float(iv.get("cu_pct", 0.0)) for iv in self.intervals), default=0.0)

    @property
    def max_fe_pct(self) -> float:
        return max((float(iv.get("fe_pct", 0.0)) for iv in self.intervals), default=0.0)

    @property
    def has_paf(self) -> bool:
        return any(bool(iv.get("paf", False)) for iv in self.intervals)

    @property
    def best_interval(self) -> dict | None:
        if not self.intervals:
            return None
        return max(self.intervals, key=lambda iv: float(iv["grade_gt"]))

    def ore_metres(self, cutoff_gt: float) -> float:
        c = float(cutoff_gt)
        return sum(
            float(iv["to_m"]) - float(iv["from_m"])
            for iv in self.intervals
            if float(iv["grade_gt"]) >= c - EPS
        )

    def strata_summary(self) -> list[dict]:
        """Merge contiguous intervals with the same domain into stratigraphic layers."""
        layers: list[dict] = []
        for iv in self.intervals:
            dom = str(iv.get("domain", "overburden"))
            lith = str(iv.get("lithology", dom))
            code = str(iv.get("rock_code", dom[:3].upper()))
            paf = bool(iv.get("paf", False))
            f0 = float(iv["from_m"])
            f1 = float(iv["to_m"])
            if layers and layers[-1]["domain"] == dom and abs(layers[-1]["to_m"] - f0) < 1e-3:
                layers[-1]["to_m"] = round(f1, 2)
                layers[-1]["thickness_m"] = round(layers[-1]["to_m"] - layers[-1]["from_m"], 2)
                layers[-1]["paf"] = layers[-1]["paf"] or paf
            else:
                layers.append(
                    {
                        "domain": dom,
                        "rock_code": code,
                        "lithology": lith,
                        "from_m": round(f0, 2),
                        "to_m": round(f1, 2),
                        "thickness_m": round(f1 - f0, 2),
                        "paf": paf,
                    }
                )
        return layers

    def to_dict(self, cutoff_gt: float = 0.8) -> dict:
        return {
            "id": self.id,
            "x": round(self.x, 2),
            "y": round(self.y, 2),
            "collar_z": round(self.collar_z, 2),
            "depth_m": round(self.depth_m, 2),
            "primary_element": self.primary_element,
            "unit": self.unit,
            "max_grade_gt": round(self.max_grade_gt, 3),
            "avg_grade_gt": round(self.avg_grade_gt, 3),
            "max_cu_pct": round(self.max_cu_pct, 3),
            "max_fe_pct": round(self.max_fe_pct, 2),
            "has_paf": self.has_paf,
            "ore_metres": round(self.ore_metres(cutoff_gt), 2),
            "strata": self.strata_summary(),
            "intervals": [dict(iv) for iv in self.intervals],
        }


class BlockModel:
    """Seeded 3D multi-mineral and ore-domain block model (`[kz, jy, ix]`)."""

    def __init__(
        self,
        width_m: float,
        length_m: float,
        ground_elevation_m: float,
        seed: int = 42,
        block_size_xy_m: float = 5.0,
        block_size_z_m: float = 5.0,
        max_depth_m: float = 100.0,
        background_grade_gt: float = 0.05,
        deposit: str = "gold",
        difficulty: str = "standard",
        overburden_depth_m: float = 4.0,
        oxide_depth_m: float = 18.0,
        transition_depth_m: float = 26.0,
    ):
        dep = str(deposit or "gold").strip().lower()
        if dep not in DEPOSIT_PRESETS:
            raise ValueError(
                f"Unknown deposit preset {deposit!r}. Choose from: {', '.join(DEPOSIT_PRESETS)}"
            )
        diff = str(difficulty or "standard").strip().lower()
        if diff not in GEOLOGY_DIFFICULTIES:
            raise ValueError(
                f"Unknown geology difficulty {difficulty!r}. Choose from: {', '.join(GEOLOGY_DIFFICULTIES)}"
            )
        self.deposit = dep
        self.difficulty = diff
        self.preset = DEPOSIT_PRESETS[dep]
        self.primary_element: str = self.preset["primary_element"]
        self.unit: str = self.preset["unit"]
        self.paf_sulfide: bool = bool(self.preset["paf_sulfide"])

        self.width_m = float(width_m)
        self.length_m = float(length_m)
        self.ground_elevation_m = float(ground_elevation_m)
        self.seed = int(seed)
        self.seed_code: str = encode_seed_code(self.deposit, self.difficulty, self.seed)
        self.block_xy = float(block_size_xy_m)
        self.block_z = float(block_size_z_m)
        self.max_depth_m = float(max_depth_m)
        self.background_grade_gt = float(background_grade_gt)
        # Apply difficulty weathering horizon adjustments (standard preserves exact baseline!)
        if diff == "easy":
            self.overburden_depth_m = min(float(overburden_depth_m), 2.5)
            self.oxide_depth_m = max(float(oxide_depth_m), 24.0)
            self.transition_depth_m = max(float(transition_depth_m), 34.0)
        elif diff == "hard":
            self.overburden_depth_m = max(float(overburden_depth_m), 6.0)
            self.oxide_depth_m = min(float(oxide_depth_m), 12.0)
            self.transition_depth_m = min(float(transition_depth_m), 18.0)
        else:
            self.overburden_depth_m = float(overburden_depth_m)
            self.oxide_depth_m = float(oxide_depth_m)
            self.transition_depth_m = float(transition_depth_m)

        if self.block_xy <= 0.0 or self.block_z <= 0.0 or self.max_depth_m <= 0.0:
            raise ValueError("block sizes and max_depth_m must be positive")
        if self.background_grade_gt < 0.0:
            raise ValueError("background_grade_gt must be non-negative")

        self.nx = max(1, int(math.ceil(self.width_m / self.block_xy - EPS)))
        self.ny = max(1, int(math.ceil(self.length_m / self.block_xy - EPS)))
        self.nz = max(1, int(math.ceil(self.max_depth_m / self.block_z - EPS)))

        # Primary RNG preserves exact Phase 4 gold grades bit-for-bit when deposit == "gold".
        rng = np.random.default_rng(self.seed)
        self.zones: tuple[OreZone, ...] = self._generate_zones(rng)
        self.grades: dict[str, np.ndarray] = self._build_grade_grids(rng)

        # Separate RNG for weathering horizons so deep gold grades stay untouched.
        dom_rng = np.random.default_rng(self.seed + 1009)
        self.domains: np.ndarray = self._build_domains(dom_rng)
        # Shallow surficial overburden (alluvium/colluvium, 0-4 m) is leached/barren waste above the orebody.
        self._apply_barren_overburden_cap()
        self.grades_gt: np.ndarray = self.grades[self.primary_element]

    @classmethod
    def from_config(cls, cfg: dict) -> "BlockModel":
        t = cfg["terrain"]
        g = cfg.get("geology", {})
        return cls(
            width_m=t["width_m"],
            length_m=t["length_m"],
            ground_elevation_m=t["ground_elevation_m"],
            seed=int(g.get("seed", 42)),
            block_size_xy_m=float(g.get("block_size_xy_m", 5.0)),
            block_size_z_m=float(g.get("block_size_z_m", 5.0)),
            max_depth_m=float(g.get("max_depth_m", 100.0)),
            background_grade_gt=float(g.get("background_grade_gt", 0.05)),
            deposit=str(g.get("deposit", "gold")),
            difficulty=str(g.get("difficulty", "standard")),
            overburden_depth_m=float(g.get("overburden_depth_m", 4.0)),
            oxide_depth_m=float(g.get("oxide_depth_m", 18.0)),
            transition_depth_m=float(g.get("transition_depth_m", 26.0)),
        )

    def _generate_zones(self, rng: np.random.Generator) -> tuple[OreZone, ...]:
        """Generate ellipsoidal ore zones for the active deposit preset and difficulty."""
        w, l = self.width_m, self.length_m
        max_d = self.max_depth_m

        if self.difficulty == "easy":
            # Compact, readable, shallow high-grade core so beginners discover & mine ore cleanly
            cx = float(rng.uniform(0.32 * w, 0.48 * w))
            cy = float(rng.uniform(0.38 * l, 0.62 * l))
            d1 = float(rng.uniform(min(11.0, 0.14 * max_d), min(17.0, 0.22 * max_d)))
            rx = float(rng.uniform(44.0, 56.0))
            ry = float(rng.uniform(38.0, 48.0))
            rz = float(rng.uniform(13.0, 18.0))
            if self.deposit in ("gold", "gold_copper"):
                peak_au = float(rng.uniform(4.8, 6.0))
                zones = [OreZone("Compact High-Grade Core", cx, cy, d1, rx, ry, rz, peak_au, element="Au")]
                if self.deposit == "gold_copper":
                    zones.append(OreZone("Compact Cu Core", cx + 4.0, cy, min(d1 + 7.0, 0.55 * max_d), rx * 1.05, ry * 1.05, rz * 1.1, 1.85, element="Cu"))
                return tuple(zones)
            if self.deposit == "copper":
                peak_cu = float(rng.uniform(2.0, 2.7))
                return (OreZone("Compact Cu Core", cx, cy, d1, rx * 1.1, ry * 1.05, rz * 1.1, peak_cu, element="Cu"),)
            peak_fe = float(rng.uniform(63.0, 67.0))
            return (OreZone("Compact Hematite Core", cx, cy, min(11.0, 0.15 * max_d), rx * 1.25, ry * 1.2, rz * 1.0, peak_fe, element="Fe"),)

        if self.difficulty == "hard":
            # Dispersed, deeper, lower-grade lenses requiring selective mining & PAF management
            cx1 = float(rng.uniform(0.18 * w, 0.40 * w))
            cy1 = float(rng.uniform(0.22 * l, 0.78 * l))
            d1 = float(rng.uniform(min(26.0, 0.30 * max_d), min(42.0, 0.50 * max_d)))
            cx2 = float(rng.uniform(0.60 * w, 0.82 * w))
            cy2 = float(rng.uniform(0.22 * l, 0.78 * l))
            d2 = float(rng.uniform(min(34.0, 0.38 * max_d), min(52.0, 0.62 * max_d)))
            if self.deposit in ("gold", "gold_copper"):
                zones = [
                    OreZone("Deep West Lens", cx1, cy1, d1, float(rng.uniform(24.0, 32.0)), float(rng.uniform(20.0, 28.0)), float(rng.uniform(9.0, 13.0)), float(rng.uniform(2.4, 3.2)), element="Au"),
                    OreZone("Deep East Lens", cx2, cy2, d2, float(rng.uniform(22.0, 30.0)), float(rng.uniform(18.0, 26.0)), float(rng.uniform(8.0, 12.0)), float(rng.uniform(1.8, 2.5)), element="Au"),
                ]
                if self.deposit == "gold_copper":
                    zones.append(OreZone("Deep Cu Root", cx1, cy1, min(d1 + 8.0, 0.78 * max_d), 28.0, 26.0, 11.0, 1.05, element="Cu"))
                return tuple(zones)
            if self.deposit == "copper":
                return (
                    OreZone("Deep Cu Lens W", cx1, cy1, d1, 30.0, 26.0, 11.0, float(rng.uniform(1.0, 1.5)), element="Cu"),
                    OreZone("Deep Cu Lens E", cx2, cy2, d2, 26.0, 22.0, 10.0, float(rng.uniform(0.75, 1.15)), element="Cu"),
                )
            return (
                OreZone("Deep BIF Lens W", cx1, cy1, d1, 36.0, 30.0, 10.0, float(rng.uniform(53.0, 58.0)), element="Fe"),
                OreZone("Deep BIF Lens E", cx2, cy2, d2, 32.0, 26.0, 9.0, float(rng.uniform(51.0, 56.0)), element="Fe"),
            )

        if self.deposit in ("gold", "gold_copper"):
            # Identical RNG sequence to Phase 4 so seed=42 gold zones never shift.
            cx1 = float(rng.uniform(0.22 * w, 0.46 * w))
            cy1 = float(rng.uniform(0.28 * l, 0.72 * l))
            d1 = float(rng.uniform(min(15.0, 0.20 * max_d), min(28.0, 0.35 * max_d)))
            rx1 = float(rng.uniform(34.0, 46.0))
            ry1 = float(rng.uniform(28.0, 40.0))
            rz1 = float(rng.uniform(12.0, 17.0))
            peak1 = float(rng.uniform(3.5, 4.5))

            cx2 = float(rng.uniform(0.56 * w, 0.78 * w))
            cy2 = float(rng.uniform(0.25 * l, 0.75 * l))
            d2 = float(rng.uniform(min(25.0, 0.30 * max_d), min(45.0, 0.55 * max_d)))
            rx2 = float(rng.uniform(26.0, 36.0))
            ry2 = float(rng.uniform(24.0, 34.0))
            rz2 = float(rng.uniform(10.0, 15.0))
            peak2 = float(rng.uniform(2.0, 3.0))

            zones = [
                OreZone("Main zone", cx1, cy1, d1, rx1, ry1, rz1, peak1, element="Au"),
                OreZone("East zone", cx2, cy2, d2, rx2, ry2, rz2, peak2, element="Au"),
            ]
            if self.deposit == "gold_copper":
                # Porphyry Cu core slightly deeper under each Au zone
                zones.append(OreZone("Main Cu core", cx1 + 8.0, cy1 - 5.0, min(d1 + 10.0, 0.7 * max_d), rx1 * 1.15, ry1 * 1.1, rz1 * 1.2, 1.45, element="Cu"))
                zones.append(OreZone("East Cu core", cx2 - 6.0, cy2 + 6.0, min(d2 + 8.0, 0.75 * max_d), rx2 * 1.15, ry2 * 1.1, rz2 * 1.2, 1.05, element="Cu"))
            return tuple(zones)

        if self.deposit == "copper":
            cx1 = float(rng.uniform(0.22 * w, 0.46 * w))
            cy1 = float(rng.uniform(0.28 * l, 0.72 * l))
            d1 = float(rng.uniform(min(18.0, 0.25 * max_d), min(34.0, 0.42 * max_d)))
            rx1 = float(rng.uniform(40.0, 55.0))
            ry1 = float(rng.uniform(34.0, 48.0))
            rz1 = float(rng.uniform(14.0, 20.0))
            peak1 = float(rng.uniform(1.4, 2.2))

            cx2 = float(rng.uniform(0.56 * w, 0.78 * w))
            cy2 = float(rng.uniform(0.25 * l, 0.75 * l))
            d2 = float(rng.uniform(min(26.0, 0.32 * max_d), min(46.0, 0.56 * max_d)))
            rx2 = float(rng.uniform(32.0, 44.0))
            ry2 = float(rng.uniform(28.0, 40.0))
            rz2 = float(rng.uniform(12.0, 18.0))
            peak2 = float(rng.uniform(0.9, 1.5))
            return (
                OreZone("Main Cu porphyry", cx1, cy1, d1, rx1, ry1, rz1, peak1, element="Cu"),
                OreZone("East Cu zone", cx2, cy2, d2, rx2, ry2, rz2, peak2, element="Cu"),
            )

        # Iron ore: broad, shallow hematitic bedded lenses (58-66% Fe)
        cx1 = float(rng.uniform(0.24 * w, 0.48 * w))
        cy1 = float(rng.uniform(0.28 * l, 0.72 * l))
        d1 = float(rng.uniform(min(10.0, 0.14 * max_d), min(20.0, 0.26 * max_d)))
        rx1 = float(rng.uniform(50.0, 68.0))
        ry1 = float(rng.uniform(42.0, 58.0))
        rz1 = float(rng.uniform(12.0, 18.0))
        peak1 = float(rng.uniform(58.0, 66.0))

        cx2 = float(rng.uniform(0.56 * w, 0.78 * w))
        cy2 = float(rng.uniform(0.25 * l, 0.75 * l))
        d2 = float(rng.uniform(min(14.0, 0.18 * max_d), min(26.0, 0.34 * max_d)))
        rx2 = float(rng.uniform(38.0, 52.0))
        ry2 = float(rng.uniform(34.0, 46.0))
        rz2 = float(rng.uniform(10.0, 16.0))
        peak2 = float(rng.uniform(52.0, 60.0))
        return (
            OreZone("Main Fe lens", cx1, cy1, d1, rx1, ry1, rz1, peak1, element="Fe"),
            OreZone("East Fe lens", cx2, cy2, d2, rx2, ry2, rz2, peak2, element="Fe"),
        )

    def _build_grade_grids(self, rng: np.random.Generator) -> dict[str, np.ndarray]:
        xs = (np.arange(self.nx, dtype=np.float64) + 0.5) * self.block_xy
        ys = (np.arange(self.ny, dtype=np.float64) + 0.5) * self.block_xy
        ds = (np.arange(self.nz, dtype=np.float64) + 0.5) * self.block_z
        zz, yy, xx = np.meshgrid(ds, ys, xs, indexing="ij")

        zeros = np.zeros_like(xx, dtype=np.float64)
        grids: dict[str, np.ndarray] = {"Au": zeros.copy(), "Cu": zeros.copy(), "Fe": zeros.copy()}

        def _fill_element(elem: str, bg: float, noise_rng: np.random.Generator, cap: float | None = None) -> np.ndarray:
            mineral = np.zeros_like(xx, dtype=np.float64)
            for z in self.zones:
                if z.element != elem:
                    continue
                r2 = (
                    ((xx - z.cx) / z.rx) ** 2
                    + ((yy - z.cy) / z.ry) ** 2
                    + ((zz - z.depth_m) / z.rz) ** 2
                )
                contrib = z.peak_grade_gt * np.exp(-0.5 * r2)
                mineral = np.maximum(mineral, contrib)
            noise = np.clip(1.0 + noise_rng.normal(0.0, 0.025, size=mineral.shape), 0.95, 1.05)
            out = np.maximum(bg, (bg + mineral) * noise)
            if cap is not None:
                out = np.minimum(out, cap)
            return out

        if self.deposit == "gold":
            grids["Au"] = _fill_element("Au", self.background_grade_gt, rng)
        elif self.deposit == "gold_copper":
            grids["Au"] = _fill_element("Au", self.background_grade_gt, rng)
            cu_rng = np.random.default_rng(self.seed + 2027)
            grids["Cu"] = _fill_element("Cu", 0.02, cu_rng, cap=10.0)
        elif self.deposit == "copper":
            grids["Cu"] = _fill_element("Cu", 0.02, rng, cap=10.0)
        elif self.deposit == "iron":
            grids["Fe"] = _fill_element("Fe", 12.0, rng, cap=69.5)

        return grids

    def _build_domains(self, rng: np.random.Generator) -> np.ndarray:
        xs = (np.arange(self.nx, dtype=np.float64) + 0.5) * self.block_xy
        ys = (np.arange(self.ny, dtype=np.float64) + 0.5) * self.block_xy
        ds = (np.arange(self.nz, dtype=np.float64) + 0.5) * self.block_z
        yy, xx = np.meshgrid(ys, xs, indexing="ij")

        # Gentle undulating weathering contact (±1.5 m) so domain depths vary naturally across the map.
        phase_x = float(rng.uniform(0.0, 2.0 * math.pi))
        phase_y = float(rng.uniform(0.0, 2.0 * math.pi))
        und = 1.5 * np.sin(xx / 75.0 + phase_x) * np.cos(yy / 70.0 + phase_y)

        ob_lim = np.maximum(0.0, self.overburden_depth_m + 0.4 * und)
        ox_lim = np.maximum(ob_lim + 1.0, self.oxide_depth_m + und)
        tr_lim = np.maximum(ox_lim + 1.0, self.transition_depth_m + und)

        zz = ds[:, None, None]
        dom = np.full((self.nz, self.ny, self.nx), DOMAIN_SULFIDE, dtype=np.uint8)
        dom[zz < tr_lim[None, :, :]] = DOMAIN_TRANSITION
        dom[zz < ox_lim[None, :, :]] = DOMAIN_OXIDE
        dom[zz < ob_lim[None, :, :]] = DOMAIN_OVERBURDEN
        return dom

    def _apply_barren_overburden_cap(self) -> None:
        """Apply realistic surficial weathering/leaching to shallow overburden (0-4 m) so most of
        Bench 1 is barren waste while preserving a narrow supergene gossan cap over rich cores."""
        ob_mask = self.domains == DOMAIN_OVERBURDEN
        if not np.any(ob_mask):
            return
        au = self.grades["Au"]
        bg_au = self.background_grade_gt
        au[ob_mask] = np.maximum(bg_au, bg_au + 0.58 * np.maximum(0.0, au[ob_mask] - bg_au))
        cu = self.grades["Cu"]
        if np.any(cu > 0.0):
            cu[ob_mask] = np.maximum(0.02, 0.02 + 0.45 * np.maximum(0.0, cu[ob_mask] - 0.02))
        fe = self.grades["Fe"]
        if np.any(fe > 0.0):
            fe[ob_mask] = np.maximum(12.0, 12.0 + 0.72 * np.maximum(0.0, fe[ob_mask] - 12.0))

    def _indices_at(self, x: float, y: float, z: float) -> tuple[int, int, int] | None:
        xf, yf, zf = float(x), float(y), float(z)
        depth = self.ground_elevation_m - zf
        if (
            xf < -EPS
            or xf > self.width_m + EPS
            or yf < -EPS
            or yf > self.length_m + EPS
            or depth < -EPS
            or depth > self.max_depth_m + EPS
        ):
            return None
        ix = min(max(int(xf / self.block_xy), 0), self.nx - 1)
        jy = min(max(int(yf / self.block_xy), 0), self.ny - 1)
        kz = min(max(int(depth / self.block_z), 0), self.nz - 1)
        return kz, jy, ix

    def grade_at(self, x: float, y: float, z: float, element: str | None = None) -> float:
        """Grade at world coordinates (x, y, z) for ``element`` (default primary element)."""
        loc = self._indices_at(x, y, z)
        if loc is None:
            return 0.0
        kz, jy, ix = loc
        arr = self.grades_gt if element is None else self.grades[element]
        return float(arr[kz, jy, ix])

    def cell_geology_at(self, x: float, y: float, z: float) -> tuple[float, float, float, str, bool]:
        """Single-index lookup returning (Au_gt, Cu_pct, Fe_pct, domain_name, is_paf)."""
        loc = self._indices_at(x, y, z)
        if loc is None:
            return 0.0, 0.0, 0.0, "overburden", False
        kz, jy, ix = loc
        dom_idx = int(self.domains[kz, jy, ix])
        return (
            float(self.grades["Au"][kz, jy, ix]),
            float(self.grades["Cu"][kz, jy, ix]),
            float(self.grades["Fe"][kz, jy, ix]),
            DOMAIN_NAMES[dom_idx],
            bool(self.paf_sulfide and dom_idx == DOMAIN_SULFIDE),
        )

    def element_grades_at(self, x: float, y: float, z: float) -> dict[str, float]:
        """Return ``{'Au': g/t, 'Cu': %, 'Fe': %}`` at (x, y, z)."""
        loc = self._indices_at(x, y, z)
        if loc is None:
            return {"Au": 0.0, "Cu": 0.0, "Fe": 0.0}
        kz, jy, ix = loc
        return {
            "Au": float(self.grades["Au"][kz, jy, ix]),
            "Cu": float(self.grades["Cu"][kz, jy, ix]),
            "Fe": float(self.grades["Fe"][kz, jy, ix]),
        }

    def domain_at(self, x: float, y: float, z: float) -> str:
        """Lithology/weathering domain name at (x, y, z)."""
        loc = self._indices_at(x, y, z)
        if loc is None:
            return "overburden"
        kz, jy, ix = loc
        return DOMAIN_NAMES[int(self.domains[kz, jy, ix])]

    def is_paf_at(self, x: float, y: float, z: float) -> bool:
        """True if rock at (x, y, z) is Potentially Acid Forming (sulfide in Au/Cu deposits)."""
        if not self.paf_sulfide:
            return False
        loc = self._indices_at(x, y, z)
        if loc is None:
            return False
        kz, jy, ix = loc
        return int(self.domains[kz, jy, ix]) == DOMAIN_SULFIDE

    def sample_drillhole(
        self,
        x: float,
        y: float,
        depth_m: float,
        interval_m: float | None = None,
        collar_z: float | None = None,
    ) -> list[dict]:
        """Sample vertical downhole assay & domain intervals from collar ``collar_z`` down to ``depth_m``."""
        xf, yf, df = float(x), float(y), float(depth_m)
        step = self.block_z if interval_m is None else float(interval_m)
        cz = self.ground_elevation_m if collar_z is None else float(collar_z)
        if not (0.0 <= xf <= self.width_m and 0.0 <= yf <= self.length_m):
            raise ValueError(f"Drill collar ({xf:g}, {yf:g}) is outside the map")
        if df <= 0.0 or df > self.max_depth_m + EPS:
            raise ValueError(f"Drill depth must be between 0 and {self.max_depth_m:g} m")
        if step <= 0.0:
            raise ValueError("interval_m must be positive")

        intervals: list[dict] = []
        d0 = 0.0
        default_co = float(self.preset["default_cutoff"])
        while d0 < df - EPS:
            d1 = min(d0 + step, df)
            d_mid = 0.5 * (d0 + d1)
            z_mid = cz - d_mid
            el = self.element_grades_at(xf, yf, z_mid)
            primary_val = el[self.primary_element]
            dom = self.domain_at(xf, yf, z_mid)
            paf = self.is_paf_at(xf, yf, z_mid)
            strata = describe_strata_interval(
                self.deposit, dom, primary_val, default_co, paf, d_mid
            )
            intervals.append(
                {
                    "from_m": round(d0, 2),
                    "to_m": round(d1, 2),
                    "z_mid": round(z_mid, 2),
                    "grade_gt": round(primary_val, 3),
                    "au_gt": round(el["Au"], 3),
                    "cu_pct": round(el["Cu"], 3),
                    "fe_pct": round(el["Fe"], 2),
                    "domain": dom,
                    "paf": paf,
                    **strata,
                }
            )
            d0 = d1
        return intervals

    def true_summary(self, cutoff_grade_gt: float | None = None) -> dict:
        """Internal/test summary of the hidden block model (never sent to browser/agent)."""
        co = float(self.preset["default_cutoff"]) if cutoff_grade_gt is None else float(cutoff_grade_gt)
        ore_mask = self.grades_gt >= co
        return {
            "deposit": self.deposit,
            "primary_element": self.primary_element,
            "seed": self.seed,
            "shape": (self.nz, self.ny, self.nx),
            "max_grade_gt": float(self.grades_gt.max()),
            "ore_fraction": float(ore_mask.mean()),
            "zones": [
                {
                    "name": z.name,
                    "element": z.element,
                    "cx": round(z.cx, 1),
                    "cy": round(z.cy, 1),
                    "depth_m": round(z.depth_m, 1),
                    "peak_grade_gt": round(z.peak_grade_gt, 2),
                }
                for z in self.zones
            ],
        }
