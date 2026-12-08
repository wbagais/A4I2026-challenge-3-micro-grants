"""ADK function tools: check input, fetch from BigQuery (cached per session), call core, write state."""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from functools import wraps
from uuid import uuid4

from google.adk.tools import ToolContext

from .core import proposal, scoring
from .data import bq, queries

DIRECTIONS = ("downstream", "upstream")
HOPS = 2  # three hops saturates the corridor (notebook trap #6)
SHORTLIST = 5  # candidates scored when the officer names no applicants
APPLICANTS = "applicants"  # state key: raw BigQuery facts per applicant
PROPOSAL = "proposal"  # state key: the latest Proposal, as JSON
HISTORY = "history"  # state key: a snapshot of every version and decision, oldest first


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
    rows, source = _candidates(min_exposed, max_exposed)
    return {"candidates": rows, "provenance": queries.PROVENANCE, "source": source}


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
    exclude: list[str] | None = None,
    min_grant_usd: float | None = None,
    max_grant_usd: float | None = None,
    max_grants: int | None = None,
    spend_all: bool = False,
    new_round: bool = False,
) -> dict:
    """Propose grants within the budget. Without applicant_ids, uses the top candidates.

    exclude: businesses never to fund, by name or business_id as the officer said them. Excluded
    candidates are replaced by the next ones on the list.

    min_grant_usd and max_grant_usd are the officer's limits per business; any not given uses a
    placeholder, which the memo labels as such. spend_all=true only when the officer asks to spend
    the whole budget: it also funds applicants with weak or overlapping supply links, flagged weak. max_grants caps how many businesses are funded. new_round must be true to
    propose again after the officer accepted a proposal.
    """
    if budget_usd <= 0:
        raise ValueError("budget_usd must be positive")
    limits = proposal.GrantLimits.build(min_grant_usd, max_grant_usd)
    previous = tool_context.state.get(PROPOSAL)
    if previous and previous["status"] == "accepted" and not new_round:
        raise ValueError(f"v{previous['version']} was accepted; ask the officer before starting a new round")
    wanted_out = {e.strip().casefold() for e in exclude or []}
    excluded: dict[str, str] = {}  # business_id -> name, of applicants the officer excluded

    def keep(business_id: str, name: str) -> bool:
        if {business_id.casefold(), name.casefold()} & wanted_out:
            excluded[business_id] = name
            return False
        return True

    sources = []
    if not applicant_ids:
        rows, source = _candidates()
        kept = [r for r in rows if keep(r["business_id"], r.get("name") or "")]
        applicant_ids, sources = [r["business_id"] for r in kept[:SHORTLIST]], [source]
    applicants = [
        a for a in (_applicant(i, tool_context) for i in applicant_ids) if keep(a.business_id, a.name)
    ]
    if not applicants:
        raise ValueError("no applicants left to score")
    p = proposal.propose(applicants, budget_usd, limits, max_grants=max_grants, spend_all=spend_all)
    p.version = previous["version"] + 1 if previous else 1
    p.excluded = list(dict.fromkeys(excluded.values()))
    p.sources = sources + [
        s for a in applicants for s in tool_context.state[APPLICANTS][a.business_id].get("sources", [])
    ]
    matched = {k.casefold() for pair in excluded.items() for k in pair}
    p.exclude_not_found = [e for e in exclude or [] if e.strip().casefold() not in matched]
    tool_context.state[PROPOSAL] = p.model_dump()
    _remember(tool_context.state, tool_context.state[PROPOSAL])
    return _summary(p)


def _summary(p: proposal.Proposal) -> dict:
    """What the advisor needs to reply and explain the ranking. Every call resends it to Gemini, so
    the bulky parts (graph, BigQuery sources) stay in session state for the memo and charts."""
    return {
        "version": p.version,
        "budget_usd": p.budget_usd,
        "allocated_usd": p.allocated_usd,
        "limits": p.limits.model_dump(),
        "grants": [
            g.model_dump(include={"business_id", "name", "amount_usd", "protects", "weak"}) for g in p.grants
        ],
        "spend_all": p.spend_all,
        "ranking": p.ranking,  # every scoring variable, per applicant, in ranking order
        "steps": p.steps,  # the funding order: new reach per round, and why it stopped
        "how_ranked": scoring.formula(),
        "assumptions": p.assumptions,
        "sensitive_to": [s.assumption for s in p.sensitivity if s.changes_top],
        "runner_up": p.runner_up and p.runner_up.model_dump(),
        "reason": p.reason,
        "robust": p.robust,
        "excluded": p.excluded,
        "exclude_not_found": p.exclude_not_found,
    }


@_tool
def respond_to_proposal(accept: bool, tool_context: ToolContext, reason: str = "") -> dict:
    """Record the officer's decision on the latest proposal, in the session and in BigQuery."""
    session_id = getattr(getattr(tool_context, "session", None), "id", "")
    p = decide(tool_context.state, session_id, accept, reason)
    return {
        "version": p["version"],
        "status": p["status"],
        "decision_id": p["decision_id"],
        "grants": [{"name": g["name"], "amount_usd": g["amount_usd"]} for g in p["grants"]],
        "allocated_usd": p["allocated_usd"],
    }


def decide(state, session_id: str, accept: bool, reason: str = "") -> dict:
    """Record a decision on the open proposal: BigQuery first, then session state. Returns it decided.

    Shared by the advisor's tool and the Approve / Reject buttons, so there is one write path.
    """
    p = state.get(PROPOSAL)
    if not p:
        raise ValueError("there is no proposal yet")
    if p["status"] != "proposed":
        raise ValueError(f"v{p['version']} is already {p['status']}")
    if not p["grants"]:
        raise ValueError(f"v{p['version']} funds no one, so there is nothing to accept or decline")
    status, decision_id = ("accepted" if accept else "declined"), str(uuid4())
    bq.run(  # written first: if this fails, the decision is not recorded anywhere
        "record-decision",
        queries.RECORD_DECISION,
        decision_id=decision_id,
        session_id=session_id,
        version=p["version"],
        status=status,
        decline_reason="" if accept else reason,
        budget_usd=float(p["budget_usd"]),
        allocated_usd=float(p["allocated_usd"]),
        grants=json.dumps(p["grants"]),
        proposal=json.dumps(p),
        source_job_ids=[s["job_id"] for s in p.get("sources", [])],
    )
    decided = {
        **p,
        "status": status,
        "decline_reason": None if accept else reason,
        "decision_id": decision_id,
    }
    state[PROPOSAL] = decided
    _remember(state, decided)
    return decided


def _remember(state, p: dict) -> None:
    """Append a snapshot of this version to the session history."""
    snapshot = {
        "version": p["version"],
        "status": p["status"],
        "decline_reason": p.get("decline_reason"),
        "decision_id": p.get("decision_id"),
        "grants": [{"name": g["name"], "amount_usd": g["amount_usd"]} for g in p["grants"]],
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    state[HISTORY] = [*state.get(HISTORY, []), snapshot]


def _candidates(min_exposed: int = 5, max_exposed: int = 25) -> tuple[list[dict], dict]:
    return bq.run("candidates", queries.CANDIDATES, min_exposed=min_exposed, max_exposed=max_exposed)


def _applicant(business_id: str, tool_context: ToolContext) -> scoring.Applicant:
    """Build an applicant, querying BigQuery only the first time this session sees it."""
    cache = dict(tool_context.state.get(APPLICANTS, {}))
    if business_id not in cache:
        cache[business_id] = _fetch(business_id)
        tool_context.state[APPLICANTS] = cache
    c = cache[business_id]
    return _build(business_id, c["paths"], c["facts"], c["truncated"])


def _fetch(business_id: str) -> dict:
    """Paths, facts and the BigQuery jobs (sources) behind them, for one applicant."""
    paths, sources, truncated = [], [], False
    for direction in DIRECTIONS:
        rows, source = bq.run(f"cascade-{direction}", queries.cascade(direction, HOPS), id=business_id)
        sources.append(source)
        truncated |= len(rows) > queries.MAX_PATHS
        for row in rows[: queries.MAX_PATHS]:
            paths.append({**row, "direction": direction, "steps": bq.path_steps(row.pop("path"))})
    facts, fact_sources = _facts(sorted({business_id} | {p["target_id"] for p in paths}))
    if business_id not in facts:
        raise ValueError(f"unknown business_id {business_id}")
    sources = [{**s, "business_id": business_id} for s in sources + fact_sources]
    return {"paths": paths, "facts": facts, "truncated": truncated, "sources": sources}


def _facts(ids: list[str]) -> tuple[dict[str, dict], list[dict]]:
    profile, s1 = bq.run("profile", queries.PROFILE, ids=ids)
    loans, s2 = bq.run("loans", queries.LOANS, ids=ids)
    footfall, s3 = bq.run("footfall", queries.FOOTFALL_WORKERS, ids=ids)
    risk, s4 = bq.run("risk", queries.RISK, ids=ids)
    facts = {r["business_id"]: {**r, "loans": []} for r in profile}
    for r in loans:
        facts[r.pop("business_id")]["loans"].append(r)
    for r in footfall:
        facts[r["business_id"]]["workers_nearby"] = r["workers_nearby"]
    for r in risk:
        if r["business_id"] in facts:
            facts[r["business_id"]].update(risk_pct=r["risk_pct"], rank_score=r["rank_score"])
    return facts, [s1, s2, s3, s4]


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
        risk_pct=seed.get("risk_pct"),
        rank_score=seed.get("rank_score"),
        address=seed.get("address"),
        truncated=truncated,
    )


def _charged_off(fact: dict) -> bool | None:
    loans = fact.get("loans")
    return any(loan["any_charged_off"] for loan in loans) if loans else None
