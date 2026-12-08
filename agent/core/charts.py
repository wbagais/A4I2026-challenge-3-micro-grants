"""Draw a Proposal as PNG charts. Returns bytes; no file I/O."""

import io
from collections import defaultdict

import matplotlib

matplotlib.use("Agg")  # no display: render straight to memory
matplotlib.rcParams["text.parse_math"] = False  # "$25,000" is money, not math
import matplotlib.pyplot as plt

from .proposal import Proposal

FUNDED, UNFUNDED, FRAGILE = "#2f6f4f", "#b8c4cc", "#c0392b"
MAX_PER_COLUMN = 10  # most businesses shown in one cascade column
HEADERS = {-2: "suppliers' suppliers", -1: "suppliers", 0: "grantee", 1: "buyers", 2: "buyers' buyers"}


def allocation_png(p: Proposal) -> bytes:
    """Applicants by businesses exposed within two links; funded ones in color with their grant."""
    rows = list(reversed(p.ranking))
    fig, ax = plt.subplots(figsize=(8, 0.5 * len(rows) + 1.2))
    ax.barh(
        [r["name"][:32] for r in rows],
        [r["exposed"] for r in rows],
        color=[FUNDED if r["amount_usd"] else UNFUNDED for r in rows],
    )
    for i, r in enumerate(rows):
        label = f"${r['amount_usd']:,.0f}" if r["amount_usd"] else "not funded"
        ax.text(r["exposed"], i, f"  {label}", va="center", fontsize=9)
    ax.set_xlabel("Businesses exposed within two supply links")
    ax.set_title(f"Proposal v{p.version}: ${p.allocated_usd:,.0f} of ${p.budget_usd:,.0f}")
    ax.spines[["top", "right"]].set_visible(False)
    ax.margins(x=0.25)
    return _png(fig)


def cascade_png(p: Proposal) -> bytes:
    """One panel per grant: suppliers left, the grantee in the middle, buyers one and two hops right."""
    grantees = [n for n in p.nodes if n.role == "grantee"]
    if not grantees:
        fig, ax = plt.subplots(figsize=(6, 1.5))
        ax.text(0.5, 0.5, "No grants proposed", ha="center", va="center")
        ax.axis("off")
        return _png(fig)
    names = {n.id: n.name for n in p.nodes}
    fragile = {n.id for n in p.nodes if n.fragile}
    out, into = defaultdict(dict), defaultdict(dict)
    for e in p.edges:
        out[e.source][e.target] = e.intensity
        into[e.target][e.source] = e.intensity
    fig, axes = plt.subplots(len(grantees), 1, figsize=(11, 4 * len(grantees)), squeeze=False)
    for ax, g in zip(axes[:, 0], grantees):
        columns = {0: {g.id: 1.0}}
        for sign, adj in ((1, out), (-1, into)):
            hop1 = _top({n: w for n, w in adj[g.id].items() if n != g.id})
            hop2 = _top(
                {m: w * hop1[n] for n in hop1 for m, w in adj[n].items() if m not in hop1 and m != g.id}
            )
            columns[sign], columns[2 * sign] = hop1, hop2
        _draw(ax, columns, out, names, fragile)
        ax.set_title(
            f"Who is exposed if {g.name} fails (line width: estimated supply link; red: charged-off loan)",
            fontsize=10,
        )
    return _png(fig)


def _top(weights: dict[str, float]) -> dict[str, float]:
    return dict(sorted(weights.items(), key=lambda kv: kv[1], reverse=True)[:MAX_PER_COLUMN])


def _draw(ax, columns: dict[int, dict[str, float]], out, names: dict[str, str], fragile: set[str]) -> None:
    pos = {}
    for x, nodes in columns.items():
        for i, node in enumerate(nodes):
            pos.setdefault(node, (x, (len(nodes) - 1) / 2 - i))
    for src, targets in out.items():
        for dst, w in targets.items():
            if src in pos and dst in pos and pos[dst][0] == pos[src][0] + 1:
                (x0, y0), (x1, y1) = pos[src], pos[dst]
                ax.annotate(
                    "", (x1, y1), (x0, y0), arrowprops={"arrowstyle": "->", "lw": 0.5 + 8 * w, "alpha": 0.5}
                )
    for node, (x, y) in pos.items():
        color = FUNDED if x == 0 else FRAGILE if node in fragile else "white"
        ax.text(
            x, y, names.get(node, node)[:24], ha="center", va="center", fontsize=8,
            color="white" if x == 0 or node in fragile else "black",
            bbox={"boxstyle": "round", "fc": color, "ec": FRAGILE if node in fragile else "#555"},
        )  # fmt: skip
    half = max(len(nodes) for nodes in columns.values()) / 2
    for x, header in HEADERS.items():
        ax.text(x, half + 0.3, header, ha="center", fontsize=8, color="#555", style="italic")
    ax.set_xlim(-2.6, 2.6)
    ax.set_ylim(-half - 0.5, half + 0.5)
    ax.axis("off")


def _png(fig) -> bytes:
    buf = io.BytesIO()
    fig.tight_layout()
    fig.savefig(buf, format="png", dpi=110)
    plt.close(fig)
    return buf.getvalue()
