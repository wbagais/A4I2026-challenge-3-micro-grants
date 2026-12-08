"""Proposal -> text: the code memo (fallback), the brief the memo LLM writes from, and the memo check.

Pure Python, no I/O.
"""

import re

from .proposal import Proposal

_MONEY = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)")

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
    flips = ", ".join(s.assumption for s in p.sensitivity if s.changes_top)
    lines.append(
        f"- Not robust: top pick changes with the {flips} weight"
        if flips
        else "- Robust: top pick holds when each weight is halved or doubled"
    )
    who = "set by the officer" if p.limits.from_officer else "placeholders, not program rules"
    lines.append(f"- Grant limits: ${p.limits.min_usd:,.0f} to ${p.limits.max_usd:,.0f} per business ({who})")
    if p.data_gaps:
        gaps = "; ".join(_gap(gap, names, len(p.ranking)) for gap, names in p.data_gaps.items())
        lines.append(f"- Data gaps: {gaps}")
    lines += ["", FOOTER, "", "Accept or decline? If you decline, tell me what to change."]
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
            "set_by": "the officer" if p.limits.from_officer else "placeholders (not program rules)",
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
            }
            for g in p.grants
        ],
        "not_funded": [
            {"name": r["name"], "businesses_exposed": r["exposed"], "why": r["note"]}
            for r in p.ranking
            if r["business_id"] not in grants
        ],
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
