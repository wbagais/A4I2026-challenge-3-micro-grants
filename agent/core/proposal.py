"""Turn scored applicants into a grant proposal the officer can accept or decline. Pure Python, no I/O."""

from dataclasses import fields, replace
from typing import Literal

from pydantic import BaseModel

from .scoring import DEFAULT, MIN_PATH_WEIGHT, Applicant, Weights, score, strongest_paths

BASE_GRANT = 10_000  # smallest grant worth making
PER_EXPOSED = 5_000
MAX_GRANT = 25_000
MIN_GAIN = 0.05  # a grant must add at least this much reach that earlier grants do not cover
MIN_MARGIN = 0.10  # runner-up within this share of the top score is a close call

_COMPARED = {
    "downstream": "downstream reach",
    "upstream": "upstream reach",
    "fragile_exposed": "fragile businesses exposed",
    "need": "tract poverty",
}


class Grant(BaseModel):
    business_id: str
    name: str
    address: str | None
    amount_usd: float
    protects: dict[str, int]  # downstream, upstream, fragile
    new_reach: float


class RunnerUp(BaseModel):
    business_id: str
    name: str
    why_not: str
    close_call: bool


class Node(BaseModel):
    id: str
    name: str
    role: Literal["grantee", "exposed"]
    fragile: bool


class Edge(BaseModel):
    source: str
    target: str
    intensity: float


class Sensitivity(BaseModel):
    assumption: str
    top_if_halved: str
    top_if_doubled: str
    changes_top: bool


class Proposal(BaseModel):
    version: int = 1
    status: Literal["proposed", "accepted", "declined"] = "proposed"
    decline_reason: str | None = None
    budget_usd: float
    allocated_usd: float
    grants: list[Grant]
    reason: str | None  # why nothing, or not all of the budget, was granted
    runner_up: RunnerUp | None
    ranking: list[dict]
    nodes: list[Node]
    edges: list[Edge]
    sensitivity: list[Sensitivity]
    robust: bool
    assumptions: list[str]
    data_gaps: list[str]


def propose(applicants: list[Applicant], budget_usd: float, w: Weights = DEFAULT) -> Proposal:
    """Fund applicants greedily by the reach each adds beyond earlier grants, within the budget."""
    ranking = sorted((score(a, w) for a in applicants), key=lambda s: s["score"], reverse=True)
    grants, chosen, covered, left = [], [], frozenset(), budget_usd
    remaining = list(applicants)
    reason = None
    while remaining:
        if left < BASE_GRANT:
            reason = f"${left:,.0f} left is below the ${BASE_GRANT:,} minimum grant."
            break
        best = max(remaining, key=lambda a: score(a, w, covered)["score"])
        s = score(best, w, covered)
        if s["reach"] < MIN_GAIN:
            reason = f"No remaining applicant adds at least {MIN_GAIN:g} new reach."
            break
        amount = min(left, BASE_GRANT + PER_EXPOSED * s["exposed"], MAX_GRANT)
        grants.append(_grant(best, s, amount, covered))
        chosen.append(best)
        covered |= {t for _, t in strongest_paths(best)} | {best.business_id}
        left -= amount
        remaining.remove(best)
    if not ranking[0]["reach"]:
        reason = "No applicant's failure exposes another business: a grant protects no one."
    nodes, edges = _cascade(chosen)
    sens = _sensitivity(applicants, w)
    return Proposal(
        budget_usd=budget_usd,
        allocated_usd=budget_usd - left,
        grants=grants,
        reason=reason,
        runner_up=_runner_up(ranking, {g.business_id for g in grants}),
        ranking=ranking,
        nodes=nodes,
        edges=edges,
        sensitivity=sens,
        robust=not any(s.changes_top for s in sens),
        assumptions=assumptions(w),
        data_gaps=_data_gaps(applicants),
    )


def assumptions(w: Weights = DEFAULT) -> list[str]:
    return [
        "Supplies edges are modeled from BEA rates, not observed trade",
        f"Supply paths weaker than {MIN_PATH_WEIGHT:g} (product of intensities) are not exposure",
        f"Fragile businesses (charged-off loan) count {w.fragile:g}x",
        f"Losing a buyer hurts a supplier {w.upstream:g}x as much as losing a supplier hurts a buyer",
        f"An applicant with a charged-off loan scores {1 + w.distress_bonus:g}x",
        f"Grant: ${BASE_GRANT:,} + ${PER_EXPOSED:,} per newly protected business, max ${MAX_GRANT:,}",
        "Footfall is context only: it does not spread between businesses",
    ]


def why_not(best: dict, runner: dict) -> str:
    """The score parts where the runner-up is behind, as 'runner-up vs winner'."""
    gaps = [
        f"{label} {runner[key] or 0:.3g} vs {best[key] or 0:.3g}"
        for key, label in _COMPARED.items()
        if (best[key] or 0) > (runner[key] or 0)
    ]
    return "; ".join(gaps) or "lower overall score"


def _grant(a: Applicant, s: dict, amount: float, covered: frozenset[str]) -> Grant:
    new = {k: p for k, p in strongest_paths(a).items() if k[1] not in covered}
    return Grant(
        business_id=a.business_id,
        name=a.name,
        address=a.address,
        amount_usd=amount,
        protects={
            "downstream": sum(d == "downstream" for d, _ in new),
            "upstream": sum(d == "upstream" for d, _ in new),
            "fragile": s["fragile_exposed"],
        },
        new_reach=s["reach"],
    )


def _runner_up(ranking: list[dict], funded: set[str]) -> RunnerUp | None:
    rest = [r for r in ranking if r["business_id"] not in funded]
    if not rest or not ranking[0]["score"]:
        return None
    top, runner = ranking[0], rest[0]
    return RunnerUp(
        business_id=runner["business_id"],
        name=runner["name"],
        why_not=why_not(top, runner),
        close_call=(top["score"] - runner["score"]) / top["score"] < MIN_MARGIN,
    )


def _cascade(grantees: list[Applicant]) -> tuple[list[Node], list[Edge]]:
    """Grantees and the strongest path to each business they protect, for a graph view."""
    names, edges = {}, {}
    fragile = set().union(*(a.fragile_ids for a in grantees))
    for a in grantees:
        names[a.business_id] = a.name
        for p in strongest_paths(a).values():
            names.update(zip(p.ids, p.names))
            for src, dst, intensity in zip(p.ids, p.ids[1:], p.intensities):
                edges[src, dst] = Edge(source=src, target=dst, intensity=intensity)
    grantee_ids = {a.business_id for a in grantees}
    nodes = [
        Node(id=i, name=n, role="grantee" if i in grantee_ids else "exposed", fragile=i in fragile)
        for i, n in names.items()
    ]
    return nodes, list(edges.values())


def _sensitivity(applicants: list[Applicant], w: Weights) -> list[Sensitivity]:
    """The top applicant with each weight halved and doubled, and whether that changes the pick."""

    def top(weights: Weights) -> str:
        return max(applicants, key=lambda a: score(a, weights)["score"]).name

    base, result = top(w), []
    for f in fields(Weights):
        low, high = (top(replace(w, **{f.name: getattr(w, f.name) * k})) for k in (0.5, 2))
        result.append(
            Sensitivity(
                assumption=f.name, top_if_halved=low, top_if_doubled=high, changes_top={low, high} != {base}
            )
        )
    return result


def _data_gaps(applicants: list[Applicant]) -> list[str]:
    gaps = []
    for a in applicants:
        if a.poverty_rate is None:
            gaps.append(f"No tract data for {a.name}: need counted as 0")
        if a.charged_off is None:
            gaps.append(f"No SBA record for {a.name}: distress unknown, not zero")
        if a.truncated:
            gaps.append(f"Path limit hit for {a.name}: exposure may be understated")
    return gaps
