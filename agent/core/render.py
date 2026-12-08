"""Proposal -> text: the code memo (fallback), the brief the memo LLM writes from, and the memo check.

Pure Python, no I/O.
"""

import re

from .proposal import Proposal

_MONEY = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)")

ASK = "Use **Approve** or **Reject** below, or tell me what to change."  # last line of every memo
NOTHING_TO_DECIDE = (  # replaces ASK when the proposal funds no one: there is nothing to approve
    "Nothing to approve. Tell me what to change: the budget, the grant limits, or the applicants."
)
FOOTER = (
    "_A grant lowers a business's chance of failing; it does not guarantee survival. Supplies edges "
    "are modeled from BEA rates, not observed trade. Jobs saved and rent arrears are not measured._"
)


def memo(p: Proposal) -> str:
    lines = [
        f"**Proposal v{p.version}:** ${p.allocated_usd:,.0f} of ${p.budget_usd:,.0f} in {len(p.grants)} grant(s)",
        "",
        "| Business | Grant | Exposed (2 hops) | Why |",
        "|---|---|---|---|",
    ]
    addresses = {g.business_id: g.address for g in p.grants}
    for r in p.ranking:
        where = f", {addresses[r['business_id']]}" if addresses.get(r["business_id"]) else ""
        name = f"**{r['name']}**{where}" if r["amount_usd"] else r["name"]
        lines.append(f"| {name} | ${r['amount_usd']:,.0f} | {r['exposed']} | {r['note']} |")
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
    """Add the suggested question just above the Approve / Reject line, whoever wrote the memo.

    A proposal that funds no one has no decision to make, so its last line asks what to change.
    """
    if not p.grants:
        body = text.rstrip()
        body = body[: -len(ASK)].rstrip() if body.endswith(ASK) else body
        return f"{body}\n\n{NOTHING_TO_DECIDE}"
    question = suggested_question(p)
    if not question or question in text:
        return text
    body = text.rstrip()
    if body.endswith(ASK):
        return f"{body[: -len(ASK)].rstrip()}\n\n{question}\n\n{ASK}"
    return f"{body}\n\n{question}"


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
