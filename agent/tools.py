"""ADK function tools: check input, fetch from BigQuery (cached per session), call core, write state."""

from collections.abc import Callable
from functools import wraps

from google.adk.tools import ToolContext

from .core import proposal, scoring
from .data import bq, queries

DIRECTIONS = ("downstream", "upstream")
HOPS = 2  # three hops saturates the corridor (notebook trap #6)
SHORTLIST = 5  # candidates scored when the officer names no applicants
APPLICANTS = "applicants"  # state key: raw BigQuery facts per applicant
PROPOSAL = "proposal"  # state key: the latest Proposal, as JSON


def _tool(fn: Callable[..., dict]) -> Callable[..., dict]:
    """Return errors to the LLM as {"error": ...} instead of raising."""

    @wraps(fn)
    def wrapper(*args, **kwargs) -> dict:
        try:
            return fn(*args, **kwargs)
        except Exception as e:  # noqa: BLE001 - the LLM must see every failure
            return {"error": f"{type(e).__name__}: {e}"}

    return wrapper


@_tool
def find_candidates(min_exposed: int = 5, max_exposed: int = 25) -> dict:
    """Businesses whose failure exposes between min and max others within two supply links."""
    return {"candidates": _candidates(min_exposed, max_exposed), "provenance": queries.PROVENANCE}


@_tool
def trace_cascade(business_id: str, tool_context: ToolContext) -> dict:
    """Who is exposed if this business fails: counts and the ten strongest supply paths."""
    a = _applicant(business_id, tool_context)
    paths = sorted(scoring.strongest_paths(a).values(), key=lambda p: p.weight, reverse=True)
    return {
        "business": a.name,
        **{d: sum(p.direction == d for p in paths) for d in DIRECTIONS},
        "top_paths": [
            {"direction": p.direction, "chain": " -> ".join(p.names), "weight": round(p.weight, 4)}
            for p in paths[:10]
        ],
        "truncated": a.truncated,
        "provenance": queries.PROVENANCE,
    }


@_tool
def propose_grants(
    budget_usd: float,
    tool_context: ToolContext,
    applicant_ids: list[str] | None = None,
    exclude_ids: list[str] | None = None,
) -> dict:
    """Propose grants within the budget. Without applicant_ids, uses the top candidates."""
    if budget_usd <= 0:
        raise ValueError("budget_usd must be positive")
    ids = applicant_ids or [c["business_id"] for c in _candidates()[:SHORTLIST]]
    ids = [i for i in ids if i not in set(exclude_ids or [])]
    if not ids:
        raise ValueError("no applicants left to score")
    p = proposal.propose([_applicant(i, tool_context) for i in ids], budget_usd)
    previous = tool_context.state.get(PROPOSAL)
    p.version = previous["version"] + 1 if previous else 1
    tool_context.state[PROPOSAL] = p.model_dump()
    return p.model_dump(exclude={"nodes", "edges"})


@_tool
def respond_to_proposal(accept: bool, tool_context: ToolContext, reason: str = "") -> dict:
    """Record the officer's decision on the latest proposal."""
    p = tool_context.state.get(PROPOSAL)
    if not p:
        raise ValueError("there is no proposal yet")
    status = "accepted" if accept else "declined"
    tool_context.state[PROPOSAL] = {**p, "status": status, "decline_reason": None if accept else reason}
    return {"version": p["version"], "status": status}


def _candidates(min_exposed: int = 5, max_exposed: int = 25) -> list[dict]:
    return bq.run(queries.CANDIDATES, min_exposed=min_exposed, max_exposed=max_exposed)


def _applicant(business_id: str, tool_context: ToolContext) -> scoring.Applicant:
    """Build an applicant, querying BigQuery only the first time this session sees it."""
    cache = dict(tool_context.state.get(APPLICANTS, {}))
    if business_id not in cache:
        cache[business_id] = _fetch(business_id)
        tool_context.state[APPLICANTS] = cache
    return _build(business_id, **cache[business_id])


def _fetch(business_id: str) -> dict:
    paths, truncated = [], False
    for direction in DIRECTIONS:
        rows = bq.run(queries.cascade(direction, HOPS), id=business_id)
        truncated |= len(rows) > queries.MAX_PATHS
        for row in rows[: queries.MAX_PATHS]:
            paths.append({**row, "direction": direction, "steps": bq.path_steps(row.pop("path"))})
    facts = _facts(sorted({business_id} | {p["target_id"] for p in paths}))
    if business_id not in facts:
        raise ValueError(f"unknown business_id {business_id}")
    return {"paths": paths, "facts": facts, "truncated": truncated}


def _facts(ids: list[str]) -> dict[str, dict]:
    facts = {r["business_id"]: {**r, "loans": []} for r in bq.run(queries.PROFILE, ids=ids)}
    for r in bq.run(queries.LOANS, ids=ids):
        facts[r.pop("business_id")]["loans"].append(r)
    for r in bq.run(queries.FOOTFALL_WORKERS, ids=ids):
        facts[r["business_id"]]["workers_nearby"] = r["workers_nearby"]
    return facts


def _build(business_id: str, paths: list[dict], facts: dict[str, dict], truncated: bool) -> scoring.Applicant:
    seed = facts[business_id]
    return scoring.Applicant(
        business_id=business_id,
        name=seed["name"],
        paths=tuple(
            scoring.Path(
                direction=p["direction"],
                target_id=p["target_id"],
                intensities=tuple(s["intensity"] for s in p["steps"]),
                ids=tuple([p["steps"][0]["from_id"]] + [s["to_id"] for s in p["steps"]]),
                names=tuple([p["steps"][0]["from"]] + [s["to"] for s in p["steps"]]),
            )
            for p in paths
        ),
        fragile_ids=frozenset(i for i, f in facts.items() if i != business_id and _charged_off(f)),
        charged_off=_charged_off(seed),
        poverty_rate=seed.get("poverty_rate"),
        footfall=seed.get("workers_nearby"),
        address=seed.get("address"),
        truncated=truncated,
    )


def _charged_off(fact: dict) -> bool | None:
    loans = fact.get("loans")
    return any(loan["any_charged_off"] for loan in loans) if loans else None
