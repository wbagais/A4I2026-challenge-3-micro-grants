"""ADK function tools. Each checks its input, calls bq and scoring, and returns a dict."""

from collections.abc import Callable
from functools import wraps

from . import bq, queries, scoring

MAX_HOPS = 2  # three hops saturates the corridor (notebook trap #6)
DIRECTIONS = ("downstream", "upstream")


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
    rows = bq.run(queries.CANDIDATES, min_exposed=min_exposed, max_exposed=max_exposed)
    return {"candidates": rows, "provenance": queries.PROVENANCE}


@_tool
def trace_cascade(business_id: str, hops: int = 2) -> dict:
    """Who is exposed if this business fails: buyers downstream and suppliers upstream, hop by hop."""
    paths = _paths(business_id, hops)
    exposed = sorted({p["target_id"] for p in paths})
    return {
        "business_id": business_id,
        "hops": hops,
        "paths": paths,
        "exposed": list(_facts(exposed).values()),
        "provenance": queries.PROVENANCE,
    }


@_tool
def business_context(business_ids: list[str]) -> dict:
    """Address, SBA loans, nearby workers and tract need for each business."""
    _require(business_ids)
    return {"businesses": list(_facts(business_ids).values()), "provenance": queries.PROVENANCE}


@_tool
def score_and_recommend(applicant_ids: list[str], budget_usd: float = 50_000) -> dict:
    """Rank applicants by what their failure would expose, then recommend one grant or refuse."""
    _require(applicant_ids)
    if budget_usd <= 0:
        raise ValueError("budget_usd must be positive")
    return scoring.recommend([_applicant(i) for i in applicant_ids], budget_usd)


def _paths(business_id: str, hops: int) -> list[dict]:
    if not 1 <= hops <= MAX_HOPS:
        raise ValueError(f"hops must be 1..{MAX_HOPS}")
    paths = []
    for direction in DIRECTIONS:
        for row in bq.run(queries.cascade(direction, hops), id=business_id):
            steps = bq.path_steps(row.pop("path"))
            paths.append({**row, "direction": direction, "steps": steps})
    return paths


def _facts(ids: list[str]) -> dict[str, dict]:
    if not ids:
        return {}
    facts = {r["business_id"]: {**r, "loans": []} for r in bq.run(queries.PROFILE, ids=ids)}
    for r in bq.run(queries.LOANS, ids=ids):
        facts[r.pop("business_id")]["loans"].append(r)
    for r in bq.run(queries.FOOTFALL_WORKERS, ids=ids):
        facts[r["business_id"]]["workers_nearby"] = r["workers_nearby"]
    return facts


def _charged_off(fact: dict) -> bool | None:
    loans = fact.get("loans")
    return any(loan["any_charged_off"] for loan in loans) if loans else None


def _applicant(business_id: str) -> scoring.Applicant:
    paths = _paths(business_id, MAX_HOPS)
    facts = _facts(sorted({business_id} | {p["target_id"] for p in paths}))
    if business_id not in facts:
        raise ValueError(f"unknown business_id {business_id}")
    seed = facts[business_id]
    return scoring.Applicant(
        business_id=business_id,
        name=seed["name"],
        paths=tuple(
            scoring.Path(p["direction"], p["target_id"], tuple(s["intensity"] for s in p["steps"]))
            for p in paths
        ),
        fragile_ids=frozenset(i for i, f in facts.items() if i != business_id and _charged_off(f)),
        charged_off=_charged_off(seed),
        poverty_rate=seed.get("poverty_rate"),
        footfall=seed.get("workers_nearby"),
    )


def _require(ids: list[str]) -> None:
    if not ids:
        raise ValueError("give at least one business_id")
