"""Turn scored applicants into a grant proposal the officer can accept or decline. Pure Python, no I/O."""

from dataclasses import fields, replace
from typing import Literal

from pydantic import BaseModel

from .scoring import DEFAULT, MIN_PATH_WEIGHT, Applicant, Weights, score, strongest_paths

PER_EXPOSED = 5_000  # model assumption: each newly protected business adds this to a grant
# Model assumption, not from the data: a grant must add at least this much reach that earlier grants
# do not cover; about one buyer getting 5% of its purchases from the applicant. spend_all lowers it to 0.
MIN_GAIN = 0.05
MIN_MARGIN = 0.10  # runner-up within this share of the top score is a close call
BUDGET_USED = "budget used up"  # stop reason when neither money nor the grant count ran out

_COMPARED = {
    "downstream": "downstream reach",
    "upstream": "upstream reach",
    "fragile_exposed": "fragile businesses exposed",
    "need": "tract poverty",
}


# Used for any limit the officer does not give. Not from any program or from the data.
PLACEHOLDER_MIN, PLACEHOLDER_MAX = 10_000, 25_000


class GrantLimits(BaseModel):
    """The smallest and largest grant per business: fund policy, set by the officer where given."""

    min_usd: float
    max_usd: float
    min_from_officer: bool = False
    max_from_officer: bool = False

    @classmethod
    def build(cls, min_usd: float | None = None, max_usd: float | None = None) -> "GrantLimits":
        """The officer's limits; one not given is its placeholder, kept on the right side of the other."""
        lo = min_usd if min_usd is not None else min(PLACEHOLDER_MIN, max_usd or PLACEHOLDER_MIN)
        hi = max_usd if max_usd is not None else max(PLACEHOLDER_MAX, lo)
        return cls(
            min_usd=lo, max_usd=hi, min_from_officer=min_usd is not None, max_from_officer=max_usd is not None
        )

    def describe(self) -> str:
        lo, hi = f"${self.min_usd:,.0f}", f"${self.max_usd:,.0f}"
        if self.min_from_officer == self.max_from_officer:
            who = "set by the officer" if self.min_from_officer else "placeholders, not program rules"
            return f"{lo} to {hi} per business ({who})"

        def source(officer: bool) -> str:
            return "set by the officer" if officer else "placeholder, not a program rule"

        return (
            f"{lo} minimum ({source(self.min_from_officer)}) to "
            f"{hi} maximum ({source(self.max_from_officer)}) per business"
        )


PLACEHOLDER_LIMITS = GrantLimits.build()


class Grant(BaseModel):
    business_id: str
    name: str
    address: str | None
    amount_usd: float
    protects: dict[str, int]  # downstream, upstream, fragile
    new_reach: float
    weak: bool = False  # below MIN_GAIN: funded only because the officer asked to spend the whole budget
    top_path: list[str]  # business names along the strongest multi-hop path it protects
    top_path_intensities: list[float]  # Supplies intensity of each hop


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
    decision_id: str | None = None  # row in the grant_decisions table, once accepted or declined
    budget_usd: float
    allocated_usd: float
    limits: GrantLimits
    grants: list[Grant]
    reason: str | None  # why nothing, or not all of the budget, was granted
    runner_up: RunnerUp | None
    ranking: list[dict]  # every applicant's score, plus amount_usd and a note on why (not) funded
    nodes: list[Node]
    edges: list[Edge]
    sensitivity: list[Sensitivity]
    robust: bool
    assumptions: list[str]
    data_gaps: dict[str, list[str]]  # gap -> names of applicants it affects
    excluded: list[str] = []  # names the officer excluded; never funded
    exclude_not_found: list[str] = []  # exclusions that matched no candidate or applicant
    spend_all: bool = False  # the officer lowered the new-reach bar to spend the whole budget
    sources: list[dict] = []  # the database queries behind this proposal: query, job_id, location, ...
    steps: list[dict] = []  # funding order: one entry per grant, then why funding stopped


def propose(
    applicants: list[Applicant],
    budget_usd: float,
    limits: GrantLimits = PLACEHOLDER_LIMITS,
    w: Weights = DEFAULT,
    max_grants: int | None = None,
    spend_all: bool = False,
) -> Proposal:
    """Fund applicants greedily by the reach each adds beyond earlier grants, within the budget."""
    if not 0 < limits.min_usd <= limits.max_usd:
        raise ValueError("grant limits need 0 < min_usd <= max_usd")
    ranking = sorted((score(a, w) for a in applicants), key=lambda s: s["score"], reverse=True)
    grants, chosen, covered, left = [], [], frozenset(), budget_usd
    steps: list[dict] = []
    remaining = list(applicants)
    reason = None
    while remaining:
        if max_grants is not None and len(grants) >= max_grants:
            reason = f"Limited to {max_grants} grant(s) as requested."
            break
        if left < limits.min_usd:
            reason = f"${left:,.0f} left is below the ${limits.min_usd:,.0f} minimum grant." if left else None
            break
        best = max(remaining, key=lambda a: score(a, w, covered)["score"])
        s = score(best, w, covered)
        if s["reach"] <= 0 or (s["reach"] < MIN_GAIN and not spend_all):
            reason = (
                "The rest of the budget is unspent: no remaining applicant's failure would affect a "
                "business the grants do not already protect."
                if spend_all
                else "The rest of the budget is unspent: the remaining applicants would mostly hurt "
                "businesses the grants already protect, or only through weak supply links. "
                'Say "spend the whole budget" to fund them anyway.'
            )
            break
        amount = min(left, limits.min_usd + PER_EXPOSED * s["exposed"], limits.max_usd)
        grants.append(_grant(best, s, amount, covered))
        steps.append(
            {
                "business_id": best.business_id,
                "name": best.name,
                "new_reach": s["reach"],
                "funded_usd": amount,
            }
        )
        chosen.append(best)
        covered |= {t for _, t in strongest_paths(best)} | {best.business_id}
        left -= amount
        remaining.remove(best)
    if not ranking[0]["reach"]:
        reason = "No applicant's failure exposes another business: a grant protects no one."
    by_id = {a.business_id: a for a in applicants}
    funded = {g.business_id: g for g in grants}
    if max_grants is not None and len(grants) >= max_grants:
        stopped = "grant limit reached"
    elif left < limits.min_usd:
        stopped = (
            f"the money left is below the ${limits.min_usd:,.0f} minimum grant"
            if grants
            else f"the ${budget_usd:,.0f} budget is below the ${limits.min_usd:,.0f} minimum grant"
        )
    else:
        stopped = BUDGET_USED
    if remaining:
        steps.append(_stop(remaining, w, covered, stopped, spend_all))
    order = {step["business_id"]: i for i, step in enumerate(steps, 1) if step["funded_usd"]}
    for r in ranking:
        r["amount_usd"] = funded[r["business_id"]].amount_usd if r["business_id"] in funded else 0
        r["note"] = _note(r, by_id[r["business_id"]], funded, covered, w, stopped, spend_all)
        r["order"] = order.get(r["business_id"])  # 1 = funded first; None = not funded
        r["new_reach"] = next(
            (st["new_reach"] for st in steps if st["business_id"] == r["business_id"] and st["funded_usd"]),
            score(by_id[r["business_id"]], w, covered)["reach"],  # unfunded: what it adds after the grants
        )
    _flag(ranking)
    nodes, edges = _cascade(chosen)
    sens = _sensitivity(applicants, w)
    return Proposal(
        budget_usd=budget_usd,
        allocated_usd=budget_usd - left,
        limits=limits,
        grants=grants,
        reason=reason,
        runner_up=_runner_up(ranking, {g.business_id for g in grants}),
        ranking=ranking,
        nodes=nodes,
        edges=edges,
        sensitivity=sens,
        robust=not any(s.changes_top for s in sens),
        assumptions=assumptions(w, limits, spend_all),
        spend_all=spend_all,
        data_gaps=_data_gaps(applicants),
        steps=steps,
    )


def assumptions(
    w: Weights = DEFAULT, limits: GrantLimits = PLACEHOLDER_LIMITS, spend_all: bool = False
) -> list[str]:
    bar = (
        "lowered at your request: any business protecting someone new can be funded"
        if spend_all
        else f"new reach of at least {MIN_GAIN:g}, about one buyer getting 5% of its purchases from it"
    )
    return [
        f"A grant must protect businesses earlier grants do not: {bar} (model assumption)",
        "Supplies edges are modeled from BEA rates, not observed trade",
        f"Supply paths weaker than {MIN_PATH_WEIGHT:g} (product of intensities) are not exposure",
        f"Fragile businesses (charged-off loan) count {w.fragile:g}x",
        f"Losing a buyer hurts a supplier {w.upstream:g}x as much as losing a supplier hurts a buyer",
        (
            "Predicted write-off risk and PageRank are shown for comparison, not scored; "
            "the risk model may already reflect tract poverty"
        ),
        f"Grant limits: {limits.describe()}",
        f"Grant size: the minimum + ${PER_EXPOSED:,} per newly protected business (model assumption)",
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


def _note(
    row: dict,
    a: Applicant,
    funded: dict[str, Grant],
    covered: frozenset[str],
    w: Weights,
    stopped: str,
    spend_all: bool,
) -> str:
    """One phrase on why this applicant was or was not funded."""
    if a.business_id in funded:
        g = funded[a.business_id]
        pr = g.protects
        weak = " (weak supply links)" if g.weak else ""
        return (
            f"protects {pr['downstream']} buyers, {pr['upstream']} suppliers ({pr['fragile']} fragile){weak}"
        )
    bar = 0 if spend_all else MIN_GAIN
    if row["reach"] <= bar:
        return (
            "its failure would affect no other business"
            if row["reach"] <= 0
            else "its failure would barely affect other businesses (weak supply links)"
        )
    if score(a, w, covered)["reach"] <= bar:
        return "its exposure overlaps businesses the grants already protect"
    return stopped


def _stop(
    remaining: list[Applicant], w: Weights, covered: frozenset[str], stopped: str, spend_all: bool
) -> dict:
    """Why funding stopped, with the best remaining applicant and the new reach it would have added."""
    best = max(remaining, key=lambda a: score(a, w, covered)["score"])
    reach = score(best, w, covered)["reach"]
    bar = 0 if spend_all else MIN_GAIN
    if stopped == BUDGET_USED:  # money and count were left, so the loop ended on the new-reach bar
        stopped = (
            "protects no business the grants do not already protect"
            if reach <= 0
            else f"new reach {reach:.3g} is below the {bar:g} bar"
        )
    return {
        "business_id": best.business_id,
        "name": best.name,
        "new_reach": reach,
        "funded_usd": 0,
        "stopped": stopped,
    }


def _flag(ranking: list[dict]) -> None:
    """Note, per row, where the information-only columns disagree with the picks: {column: note}."""
    for r in ranking:
        r["flags"] = {}
    funded = [r for r in ranking if r["amount_usd"]]
    for key, labels in (
        (
            "risk_pct",
            ("the highest on the shortlist", "the lowest on the shortlist", "higher than every grantee"),
        ),
        ("rank_score", (None, None, "more central than every grantee")),
    ):
        rows = [r for r in ranking if r[key] is not None]
        known = [r for r in funded if r[key] is not None]
        if len({r[key] for r in rows}) < 2 or not known:
            continue
        top, bottom = max(r[key] for r in rows), min(r[key] for r in rows)
        highest, lowest, above = labels
        for r in rows:
            if r["amount_usd"]:
                if highest and r[key] == top:
                    r["flags"][key] = highest
                elif lowest and r[key] == bottom:
                    r["flags"][key] = lowest
            elif r[key] > max(g[key] for g in known):
                most = key == "rank_score" and r[key] == top
                r["flags"][key] = "the most central on the shortlist" if most else above


def _grant(a: Applicant, s: dict, amount: float, covered: frozenset[str]) -> Grant:
    new = {k: p for k, p in strongest_paths(a).items() if k[1] not in covered}
    # Prefer a multi-hop path: it shows the cascade beyond direct links.
    top = max(new.values(), key=lambda p: (len(p.intensities) > 1, p.weight), default=None)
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
        weak=s["reach"] < MIN_GAIN,
        top_path=list(top.names) if top else [],
        top_path_intensities=list(top.intensities) if top else [],
    )


def _runner_up(ranking: list[dict], funded: set[str]) -> RunnerUp | None:
    rest = [r for r in ranking if r["business_id"] not in funded]
    if not funded or not rest or not ranking[0]["score"]:  # no grant: nothing to be runner-up to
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


def _data_gaps(applicants: list[Applicant]) -> dict[str, list[str]]:
    checks = {
        "no SBA record (loan history unknown, not clean)": lambda a: a.charged_off is None,
        "no risk prediction": lambda a: a.risk_pct is None,
        "no tract data (need counted as 0)": lambda a: a.poverty_rate is None,
        "path limit hit (exposure may be understated)": lambda a: a.truncated,
    }
    gaps = {gap: [a.name for a in applicants if hit(a)] for gap, hit in checks.items()}
    return {gap: names for gap, names in gaps.items() if names}
