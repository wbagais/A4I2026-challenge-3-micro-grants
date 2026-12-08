"""Render a Proposal as a short markdown memo for the chat. Pure Python, no I/O."""

from .proposal import Proposal


def memo(p: Proposal) -> str:
    lines = [
        f"**Proposal v{p.version}:** ${p.allocated_usd:,.0f} of ${p.budget_usd:,.0f} in {len(p.grants)} grant(s)"
    ]
    for i, g in enumerate(p.grants, 1):
        where = f" ({g.address})" if g.address else ""
        lines.append(
            f"{i}. **{g.name}**{where}: ${g.amount_usd:,.0f}. Protects {g.protects['downstream']} buyers, "
            f"{g.protects['upstream']} suppliers ({g.protects['fragile']} fragile)"
        )
    if p.reason:
        lines.append(f"- {p.reason}")
    if p.runner_up:
        close = " (close call)" if p.runner_up.close_call else ""
        lines.append(f"- Runner-up: {p.runner_up.name}{close}, behind on {p.runner_up.why_not}")
    flips = ", ".join(s.assumption for s in p.sensitivity if s.changes_top)
    lines.append(
        f"- Not robust: top pick changes with the {flips} weight"
        if flips
        else "- Robust: top pick holds when each weight is halved or doubled"
    )
    lines += [f"- Data gap: {gap}" for gap in p.data_gaps]
    lines.append("\nAccept or decline? If you decline, tell me what to change.")
    return "\n".join(lines)
