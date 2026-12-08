"""Proposal -> text: the code memo (fallback), the brief the memo LLM writes from, and the memo check.

Pure Python, no I/O.
"""

import re

from .proposal import MIN_GAIN, Proposal
from .scoring import PAGERANK_AVG

_MONEY = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)")

ASK = "Use **Approve** or **Reject** below, or tell me what to change."  # last line of every memo
NOTHING_TO_DECIDE = (  # replaces ASK when the proposal funds no one: there is nothing to approve
    "Nothing to approve. Tell me what to change: the budget, the grant limits, or the applicants."
)
SCORING_TITLE = "## How the picks were scored"  # same level as the memo's sections
SCORING_INTRO = (
    "Score = reach × (1 + poverty). Write-off risk and PageRank are shown for comparison only; "
    "they are not in the score."
)
FOOTER = (
    "_A grant lowers a business's chance of failing; it does not guarantee survival. Supplies edges "
    "are modeled from BEA rates, not observed trade. Jobs saved and rent arrears are not measured._"
)


def memo(p: Proposal) -> str:
    lines = [
        f"**Proposal v{p.version}:** ${p.allocated_usd:,.0f} of ${p.budget_usd:,.0f} in {len(p.grants)} grant(s)",
        "",
    ]
    addresses = {g.business_id: g.address for g in p.grants}
    for r in p.ranking:
        if r["amount_usd"]:
            where = f" ({_md(addresses[r['business_id']])})" if addresses.get(r["business_id"]) else ""
            head = f"**{_md(r['name'])}**{where}: ${r['amount_usd']:,.0f}"
        else:
            head = f"{_md(r['name'])}: not funded"
        lines.append(f"- {head} · exposes {r['exposed']} · {r['note']}")
    lines.append("")
    for g in p.grants:
        if g.top_path:
            hops = "".join(f" → {n} ({i:g})" for n, i in zip(g.top_path[1:], g.top_path_intensities))
            lines.append(f"- Cascade via {g.name} (modeled Supplies): {g.top_path[0]}{hops}")
    if p.reason:
        lines.append(f"- {p.reason}")
    if p.runner_up:
        close = " (close call)" if p.runner_up.close_call else ""
        lines.append(f"- Runner-up: {p.runner_up.name}{close}, behind on {p.runner_up.why_not}")
    if hubs := _hubs(p):
        lines.append(f"- Broad reach, not funded: {hubs}")
    if p.excluded:
        lines.append(f"- Excluded at your request: {', '.join(p.excluded)}")
    flips = ", ".join(s.assumption for s in p.sensitivity if s.changes_top)
    if p.grants:  # with no grant there is no pick to be sure about
        lines.append(
            f"- Not robust: top pick changes with the {flips} weight"
            if flips
            else "- Robust: top pick holds when each weight is halved or doubled"
        )
    lines.append(f"- Grant limits: {p.limits.describe()}")
    if p.data_gaps:
        gaps = "; ".join(_gap(gap, names, len(p.ranking)) for gap, names in p.data_gaps.items())
        lines.append(f"- Data gaps: {gaps}")
    lines += ["", FOOTER, "", ASK]
    return "\n".join(lines)


def scoring(p: Proposal) -> str:
    """Every number behind each grant and the closest alternative, as a list (tables break in chat)."""
    shown = sorted((r for r in p.ranking if r["amount_usd"]), key=lambda r: r["order"])
    runner = p.runner_up and next(r for r in p.ranking if r["business_id"] == p.runner_up.business_id)
    lines = [SCORING_TITLE, SCORING_INTRO, ""]
    for r in shown + ([runner] if runner else []):
        if r["amount_usd"]:
            head = f"- **{_md(r['name'])}: ${r['amount_usd']:,.0f}**, funded {_ordinal(r['order'])}"
        else:
            head = f"- **{_md(r['name'])}: not funded**, closest alternative"
        lines += [
            head,
            f"  - {_score_line(r, p, shown)}",
            f"  - {_risk_line(r)}",
            f"  - {_rank_line(r)}",
        ]
    return "\n".join(lines)


def _score_line(r: dict, p: Proposal, funded: list[dict]) -> str:
    need = f"{r['need']:.3g}" if r["need"] is not None else "0 ⚠️ no tract data"
    line = f"Score {r['score']:.3g} = reach {r['reach']:.3g} × (1 + {need})"
    if r["amount_usd"]:
        earlier = [f["name"] for f in funded if f["order"] < r["order"]]
        if earlier and r["new_reach"] != r["reach"]:
            after = _md(earlier[0]) if len(earlier) == 1 else "the earlier grants"
            line += f" · new reach after {after} {r['new_reach']:.3g}"
        return line
    bar = 0 if p.spend_all else MIN_GAIN
    if r["new_reach"] <= 0 < r["reach"]:
        return line + " · everything it exposes is already protected by the grants"
    if r["new_reach"] != r["reach"]:
        line += f" · new reach after the grants {r['new_reach']:.3g}"
    if r["new_reach"] < bar:
        return line + f", below the {bar:g} bar"
    return line + f" · {r['note']}"


def _risk_line(r: dict) -> str:
    if r["risk_pct"] is None:
        return "Write-off risk ⚠️ no prediction"
    return _flagged(f"Write-off risk {r['risk_pct']:.3g}%", r, "risk_pct")


def _rank_line(r: dict) -> str:
    if r["rank_score"] is None:
        return "PageRank: not available"
    text = f"PageRank {r['rank_score']:.3g} ({r['rank_score'] / PAGERANK_AVG:.1f}× average)"
    return _flagged(text, r, "rank_score")


def _flagged(text: str, r: dict, key: str) -> str:
    note = r.get("flags", {}).get(key)
    return f"{text}, {note}" if note else text


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _md(text: str) -> str:
    """A name as literal markdown text: characters that would start emphasis, links or code are escaped."""
    return re.sub(r"([\\`*_\[\]|])", r"\\\1", text)


def _hubs(p: Proposal) -> str:
    """Unfunded applicants that expose at least as many businesses as some funded one."""
    funded = [r["exposed"] for r in p.ranking if r["amount_usd"]]
    if not funded:
        return ""
    hubs = [r for r in p.ranking if not r["amount_usd"] and r["exposed"] >= min(funded)]
    return "; ".join(f"{r['name']} reaches {r['exposed']} but {r['note']}" for r in hubs)


def _gap(gap: str, names: list[str], total: int) -> str:
    who = ", ".join(names) if len(names) <= 2 else f"{len(names)} of {total} applicants"
    return f"{gap} for {who}"


def brief(p: Proposal, previous: dict | None = None) -> dict:
    """What the memo LLM may say, already in display form: amounts as text, no scores or weights."""
    grants = {g.business_id: g for g in p.grants}
    return {
        "version": p.version,
        "budget": f"${p.budget_usd:,.0f}",
        "allocated": f"${p.allocated_usd:,.0f}",
        "unallocated": f"${p.budget_usd - p.allocated_usd:,.0f}",
        "grant_limits": {
            "min": f"${p.limits.min_usd:,.0f}",
            "max": f"${p.limits.max_usd:,.0f}",
            "who_set_them": p.limits.describe(),
        },
        "grants": [
            {
                "name": g.name,
                "address": g.address,
                "amount": f"${g.amount_usd:,.0f}",
                "buyers_protected": g.protects["downstream"],
                "suppliers_protected": g.protects["upstream"],
                "fragile_protected": g.protects["fragile"],
                "cascade_example": " → ".join(g.top_path),
                "weak": g.weak,
            }
            for g in p.grants
        ],
        "not_funded": [
            {"name": r["name"], "businesses_exposed": r["exposed"], "why": r["note"]}
            for r in p.ranking
            if r["business_id"] not in grants
        ],
        "excluded_by_officer": p.excluded,
        "spend_whole_budget": p.spend_all,
        "runner_up": p.runner_up and {"name": p.runner_up.name, "close_call": p.runner_up.close_call},
        "note": p.reason,
        "robust": p.robust,
        "sensitive_to": [s.assumption for s in p.sensitivity if s.changes_top],
        "data_gaps": p.data_gaps,
        "previous_version": previous,
    }


def verify(text: str, p: Proposal) -> list[str]:
    """Problems that make a written memo unsafe to show: missing grants or unknown dollar amounts."""
    money = (
        p.budget_usd,
        p.allocated_usd,
        p.budget_usd - p.allocated_usd,
        p.limits.min_usd,
        p.limits.max_usd,
    )
    allowed = {round(x) for x in money}
    allowed |= {round(g.amount_usd) for g in p.grants}
    problems = [f"missing grant {g.name}" for g in p.grants if g.name not in text]
    problems += [f"missing amount for {g.name}" for g in p.grants if f"${g.amount_usd:,.0f}" not in text]
    problems += [
        f"unknown amount ${m}"
        for m in _MONEY.findall(text)
        if round(float(m.replace(",", ""))) not in allowed
    ]
    return problems


def suggested_question(p: Proposal) -> str | None:
    """One follow-up worth asking: why the most surprising unfunded candidate got nothing.

    Surprising: it exposes at least as many businesses as a grantee. Otherwise the runner-up, else
    the unfunded one exposing the most. None when everyone or no one was funded.
    """
    unfunded = [r for r in p.ranking if not r["amount_usd"]]
    funded = [r["exposed"] for r in p.ranking if r["amount_usd"]]
    if not unfunded or not funded:
        return None
    surprising = [r for r in unfunded if r["exposed"] >= min(funded)]
    if surprising:
        name = max(surprising, key=lambda r: r["exposed"])["name"]
    elif p.runner_up:
        name = p.runner_up.name
    else:
        name = max(unfunded, key=lambda r: r["exposed"])["name"]
    return f'Want to know why a business wasn\'t funded? Try: *"Why not {name}?"*'


def finish(text: str, p: Proposal) -> str:
    """Add the scoring list and the suggested question above the Approve / Reject line, whoever wrote
    the memo. Each is added once.

    A proposal that funds no one has no decision to make, so its last line asks what to change.
    """
    body = text.rstrip()
    asks = body.endswith(ASK)
    body = body[: -len(ASK)].rstrip() if asks else body
    if not p.grants:
        return f"{body}\n\n{NOTHING_TO_DECIDE}"
    parts = [body]
    if SCORING_TITLE not in body:
        parts.append(scoring(p))
    question = suggested_question(p)
    if question and question not in body:
        parts.append(question)
    return "\n\n".join(parts + ([ASK] if asks else []))


def card_title(p: Proposal) -> str:
    """adk web shows the card as "Allow <this>?"."""
    return f"these grants (proposal v{p.version})"


def card_hint(p: Proposal) -> str:
    """The question on the Approve / Reject card (shown only when the proposal funds someone)."""
    funded = ", ".join(f"{g.name} ({_usd(g.amount_usd)})" for g in p.grants)
    return (
        f"Approve to fund {funded}: {_usd(p.allocated_usd)} of your {_usd(p.budget_usd)}. "
        "Reject to change it. You can keep asking questions before you choose."
    )


def _usd(x: float) -> str:
    return f"${x:,.0f}"


def decided(p: Proposal) -> str:
    """One line confirming the officer's decision on a proposal."""
    if p.status != "accepted":
        return (
            f"Proposal v{p.version} rejected and recorded. What should change? You can exclude a business, "
            "change the budget or the grant limits, name the applicants, or fund fewer grants."
        )
    funded = ", ".join(f"{g.name} (${g.amount_usd:,.0f})" for g in p.grants) or "no businesses"
    return (
        f"Approved proposal v{p.version}: {funded}, ${p.allocated_usd:,.0f} in total. "
        f"Decision ID: {p.decision_id}"
    )
