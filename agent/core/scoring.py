"""Score what an applicant's failure would expose. Pure Python, no I/O."""

import math
from dataclasses import dataclass

MIN_PATH_WEIGHT = 0.01  # a weaker supply path does not count as exposure


@dataclass(frozen=True)
class Weights:
    upstream: float = 0.5  # losing a buyer hurts a supplier this much, vs a buyer losing a supplier
    fragile: float = 2.0  # multiplier for an exposed business with a charged-off loan
    distress_bonus: float = 0.5  # extra weight for an applicant with a charged-off loan


DEFAULT = Weights()


@dataclass(frozen=True)
class Path:
    direction: str  # "downstream" or "upstream"
    target_id: str
    intensities: tuple[float, ...]
    ids: tuple[str, ...] = ()  # business ids in supply order, one more than intensities
    names: tuple[str, ...] = ()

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
    address: str | None = None
    truncated: bool = False  # the path query hit its row limit


def strongest_paths(a: Applicant) -> dict[tuple[str, str], Path]:
    """The strongest path per (direction, exposed business), ignoring paths under MIN_PATH_WEIGHT."""
    best: dict[tuple[str, str], Path] = {}
    for p in a.paths:
        key = (p.direction, p.target_id)
        if p.weight >= MIN_PATH_WEIGHT and p.weight > (best[key].weight if key in best else 0):
            best[key] = p
    return best


def formula(w: Weights = DEFAULT) -> dict[str, str]:
    """What each field of score() means, in words, so an explanation can follow the real arithmetic."""
    return {
        "exposed": "businesses within two supply links that would lose a trading partner if it failed",
        "downstream": "sum, over exposed buyers, of the strength of the strongest path to each "
        "(strength = product of the estimated supply shares along the path; weak paths drop out)",
        "upstream": "the same for exposed suppliers",
        "fragile_exposed": f"exposed businesses with a charged-off SBA loan; each counts {w.fragile:g}x",
        "reach": f"downstream + {w.upstream:g} x upstream; 0.05 is about one buyer getting 5% of its "
        "purchases from the applicant",
        "new-reach bar": "a grant must add at least 0.05 reach that earlier grants do not cover, "
        "unless the officer asked to spend the whole budget (spend_all)",
        "need": "poverty rate of its census tract (null: no tract data)",
        "distress": "true if it has a charged-off SBA loan (null: no SBA record)",
        "score": f"reach x (1 + need), x {1 + w.distress_bonus:g} if distress; ranking order",
        "funding order": "after the first grant, the next is the applicant adding the most reach "
        "that earlier grants do not already cover, so overlap lowers a business's turn",
        "footfall": "worker footfall share; context only, not in the score",
    }


def score(a: Applicant, w: Weights = DEFAULT, covered: frozenset[str] = frozenset()) -> dict:
    """Score one applicant by what its failure would expose, skipping businesses already covered."""
    reach = {"downstream": 0.0, "upstream": 0.0}
    exposed = set()
    for (direction, target), p in strongest_paths(a).items():
        if target in covered:
            continue
        reach[direction] += p.weight * (w.fragile if target in a.fragile_ids else 1)
        exposed.add(target)
    total = reach["downstream"] + w.upstream * reach["upstream"]
    distress = 1 + w.distress_bonus if a.charged_off else 1
    return {
        "business_id": a.business_id,
        "name": a.name,
        "score": round(total * (1 + (a.poverty_rate or 0)) * distress, 4),
        "reach": round(total, 4),
        "downstream": round(reach["downstream"], 4),
        "upstream": round(reach["upstream"], 4),
        "exposed": len(exposed),
        "fragile_exposed": len(exposed & a.fragile_ids),
        "need": a.poverty_rate,
        "distress": a.charged_off,
        "footfall": a.footfall,
    }
