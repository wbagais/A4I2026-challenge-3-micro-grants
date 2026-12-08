"""Turn cascade paths into a ranked grant recommendation. Pure Python, no I/O."""

import math
from dataclasses import dataclass

FRAGILE_MULTIPLIER = 2.0
UPSTREAM_WEIGHT = 0.5
DISTRESS_BONUS = 0.5
MIN_MARGIN = 0.10
BASE_GRANT = 10_000
PER_EXPOSED = 5_000
MAX_GRANT = 25_000

ASSUMPTIONS = [
    "Supplies edges are modeled from BEA rates, not observed trade",
    f"Fragile businesses (charged-off loan) count {FRAGILE_MULTIPLIER:g}x",
    f"Losing a buyer hurts a supplier {UPSTREAM_WEIGHT:g}x as much as losing a supplier hurts a buyer",
    f"An applicant with a charged-off loan scores {1 + DISTRESS_BONUS:g}x",
    f"Grant size: ${BASE_GRANT:,} base + ${PER_EXPOSED:,} per exposed business, max ${MAX_GRANT:,}",
    f"Refuse when the top two scores are within {MIN_MARGIN:.0%}",
    "Footfall is context only: it does not spread between businesses",
]

_COMPARED = {
    "downstream": "downstream reach",
    "upstream": "upstream reach",
    "strongest_link": "strongest link",
    "fragile_exposed": "fragile businesses exposed",
    "need": "tract poverty",
}


@dataclass(frozen=True)
class Path:
    direction: str  # "downstream" or "upstream"
    target_id: str
    intensities: tuple[float, ...]

    @property
    def weight(self) -> float:
        return math.prod(self.intensities)


@dataclass(frozen=True)
class Applicant:
    business_id: str
    name: str
    paths: tuple[Path, ...]
    fragile_ids: frozenset[str] = frozenset()
    charged_off: bool | None = None  # None: no SBA record
    poverty_rate: float | None = None  # None: no tract data
    footfall: float | None = None


def score(a: Applicant) -> dict:
    """Score one applicant by what its failure would expose."""
    strongest: dict[tuple[str, str], float] = {}
    for p in a.paths:
        key = (p.direction, p.target_id)
        strongest[key] = max(strongest.get(key, 0.0), p.weight)

    reach = {"downstream": 0.0, "upstream": 0.0}
    for (direction, target), weight in strongest.items():
        reach[direction] += weight * (FRAGILE_MULTIPLIER if target in a.fragile_ids else 1)

    exposed = {target for _, target in strongest}
    total = reach["downstream"] + UPSTREAM_WEIGHT * reach["upstream"]
    distress = 1 + DISTRESS_BONUS if a.charged_off else 1
    return {
        "business_id": a.business_id,
        "name": a.name,
        "score": round(total * (1 + (a.poverty_rate or 0)) * distress, 4),
        "reach": round(total, 4),
        "downstream": round(reach["downstream"], 4),
        "upstream": round(reach["upstream"], 4),
        "strongest_link": round(max(strongest.values(), default=0.0), 4),
        "exposed": len(exposed),
        "fragile_exposed": len(exposed & a.fragile_ids),
        "need": a.poverty_rate,
        "distress": a.charged_off,
        "footfall": a.footfall,
    }


def recommend(applicants: list[Applicant], budget_usd: float) -> dict:
    """Rank applicants, pick one grant with an amount, or refuse with a reason."""
    ranking = sorted((score(a) for a in applicants), key=lambda s: s["score"], reverse=True)
    best = ranking[0]
    runner = ranking[1] if len(ranking) > 1 else None
    reason = _refusal(best, runner)
    return {
        "ranking": ranking,
        "recommended": None if reason else _pick(best, grant_amount(best["exposed"], budget_usd)),
        "runner_up": runner and {**_pick(runner), "why_not": why_not(best, runner)},
        "assumptions": ASSUMPTIONS + _data_gaps(applicants),
        "refuse": reason is not None,
        "reason": reason,
    }


def grant_amount(exposed: int, budget_usd: float) -> float:
    return min(budget_usd, BASE_GRANT + PER_EXPOSED * exposed, MAX_GRANT)


def why_not(best: dict, runner: dict) -> str:
    """The score parts where the runner-up is behind, as 'runner-up vs winner'."""
    gaps = [
        f"{label} {runner[key] or 0:.3g} vs {best[key] or 0:.3g}"
        for key, label in _COMPARED.items()
        if (best[key] or 0) > (runner[key] or 0)
    ]
    return "; ".join(gaps) or "lower overall score"


def _refusal(best: dict, runner: dict | None) -> str | None:
    if best["reach"] == 0:
        return "No applicant exposes anyone else: a grant protects no one downstream or upstream."
    if runner and (best["score"] - runner["score"]) / best["score"] < MIN_MARGIN:
        return (
            f"{best['name']} and {runner['name']} are within {MIN_MARGIN:.0%}: the data cannot separate them."
        )
    return None


def _pick(s: dict, amount_usd: float | None = None) -> dict:
    pick = {"business_id": s["business_id"], "name": s["name"]}
    return pick if amount_usd is None else {**pick, "amount_usd": amount_usd}


def _data_gaps(applicants: list[Applicant]) -> list[str]:
    gaps = []
    for a in applicants:
        if a.poverty_rate is None:
            gaps.append(f"No tract data for {a.name}: need counted as 0")
        if a.charged_off is None:
            gaps.append(f"No SBA record for {a.name}: distress unknown, not zero")
    return gaps
