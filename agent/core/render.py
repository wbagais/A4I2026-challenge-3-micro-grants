"""Render a Proposal as a short markdown memo for the chat. Pure Python, no I/O."""

from .proposal import Proposal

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
