"""propose_grants against a fake BigQuery: every proposal lists the jobs its data came from."""

import json
from types import SimpleNamespace

import pytest

tools = pytest.importorskip("agent.tools")


def _path(*hops):
    """hops: (id, name), intensity, (id, name), ... -> a TO_JSON(p) string."""
    elements = []
    for h in hops:
        if isinstance(h, tuple):
            elements.append({"kind": "node", "properties": {"business_id": h[0], "name": h[1]}})
        else:
            elements.append({"kind": "edge", "properties": {"intensity": h}})
    return json.dumps(elements)


def _fake_run(name, sql, **params):
    rows = {
        "candidates": [{"business_id": "A"}],
        "cascade-downstream": [{"target_id": "cafe", "path": _path(("A", "Bakery"), 0.12, ("cafe", "Cafe"))}],
        "cascade-upstream": [{"target_id": "mill", "path": _path(("mill", "Mill"), 0.2, ("A", "Bakery"))}],
        "profile": [{"business_id": i, "name": i, "address": "1 Main St"} for i in params.get("ids", [])],
        "risk": [{"business_id": "A", "risk_pct": 12.0, "rank_score": 0.005}],
    }.get(name, [])
    return rows, {"query": name, "job_id": f"job_{name}", "location": "US"}


def test_proposal_lists_its_bigquery_jobs(monkeypatch):
    monkeypatch.setattr(tools.bq, "run", _fake_run)
    ctx = SimpleNamespace(state={})
    tools.propose_grants(50_000, tool_context=ctx)
    sources = ctx.state["proposal"]["sources"]
    assert [s["job_id"] for s in sources] == [
        "job_candidates",
        "job_cascade-downstream",
        "job_cascade-upstream",
        "job_profile",
        "job_loans",
        "job_footfall",
        "job_risk",
    ]
    assert all(s["business_id"] == "A" for s in sources[1:])
    row = ctx.state["proposal"]["ranking"][0]
    assert (row["risk_pct"], row["rank_score"]) == (12.0, 0.005)  # merged from the risk query


def test_revision_reuses_cached_jobs(monkeypatch):
    monkeypatch.setattr(tools.bq, "run", _fake_run)
    ctx = SimpleNamespace(state={})
    tools.propose_grants(50_000, tool_context=ctx, applicant_ids=["A"])
    monkeypatch.setattr(tools.bq, "run", lambda *a, **k: pytest.fail("queried BigQuery again"))
    tools.propose_grants(30_000, tool_context=ctx, applicant_ids=["A"])
    assert ctx.state["proposal"]["version"] == 2
    assert ctx.state["proposal"]["sources"][0]["job_id"] == "job_cascade-downstream"


def test_decline_is_recorded_then_accept_locks(monkeypatch):
    writes = []
    monkeypatch.setattr(
        tools.bq, "run", lambda name, sql, **p: (writes.append(p), _fake_run(name, sql, **p))[1]
    )
    ctx = SimpleNamespace(state={})
    tools.propose_grants(50_000, tool_context=ctx, applicant_ids=["A"])
    assert (
        tools.respond_to_proposal(False, tool_context=ctx, reason="too concentrated")["status"] == "declined"
    )
    tools.propose_grants(30_000, tool_context=ctx, applicant_ids=["A"], max_grants=1)
    tools.respond_to_proposal(True, tool_context=ctx)
    decisions = [w for w in writes if "decision_id" in w]
    assert [(d["version"], d["status"], d["decline_reason"]) for d in decisions] == [
        (1, "declined", "too concentrated"),
        (2, "accepted", ""),
    ]
    assert decisions[0]["source_job_ids"][0] == "job_cascade-downstream"
    assert [h["status"] for h in ctx.state["history"]] == ["proposed", "declined", "proposed", "accepted"]
    assert "error" in tools.propose_grants(50_000, tool_context=ctx, applicant_ids=["A"])
    assert tools.propose_grants(50_000, tool_context=ctx, applicant_ids=["A"], new_round=True)["version"] == 3


def test_failed_write_leaves_proposal_undecided(monkeypatch):
    def failing(name, sql, **p):
        if name == "record-decision":
            raise RuntimeError("Access Denied: create table")
        return _fake_run(name, sql, **p)

    monkeypatch.setattr(tools.bq, "run", failing)
    ctx = SimpleNamespace(state={})
    tools.propose_grants(50_000, tool_context=ctx, applicant_ids=["A"])
    assert "Access Denied" in tools.respond_to_proposal(True, tool_context=ctx)["error"]
    assert ctx.state["proposal"]["status"] == "proposed"


def test_officer_can_give_one_both_or_no_limits(monkeypatch):
    monkeypatch.setattr(tools.bq, "run", _fake_run)
    only_max = tools.propose_grants(50_000, tool_context=SimpleNamespace(state={}), max_grant_usd=12_000)
    assert only_max["limits"] == {
        "min_usd": 10_000,
        "max_usd": 12_000,
        "min_from_officer": False,
        "max_from_officer": True,
    }
    both = tools.propose_grants(
        50_000, tool_context=SimpleNamespace(state={}), min_grant_usd=5_000, max_grant_usd=8_000
    )
    assert both["grants"][0]["amount_usd"] == 8_000
    none = tools.propose_grants(50_000, tool_context=SimpleNamespace(state={}))
    assert none["limits"]["max_usd"] == 25_000 and not none["limits"]["max_from_officer"]


def _two_candidates(name, sql, **params):
    if name == "candidates":
        return [{"business_id": "A", "name": "The Castro"}, {"business_id": "B", "name": "Hedwig25"}], {
            "query": name,
            "job_id": "job_candidates",
            "location": "US",
        }
    return _fake_run(name, sql, **params)


def test_exclude_by_name_uses_the_next_candidate(monkeypatch):
    monkeypatch.setattr(tools.bq, "run", _two_candidates)
    p = tools.propose_grants(
        50_000, tool_context=SimpleNamespace(state={}), exclude=["the castro", "Nowhere Cafe"]
    )
    assert [r["business_id"] for r in p["ranking"]] == ["B"]
    assert p["excluded"] == ["The Castro"]
    assert p["exclude_not_found"] == ["Nowhere Cafe"]


def test_exclude_named_applicant_by_id(monkeypatch):
    monkeypatch.setattr(tools.bq, "run", _fake_run)
    ctx = SimpleNamespace(state={})
    assert (
        "no applicants left"
        in tools.propose_grants(50_000, tool_context=ctx, applicant_ids=["A"], exclude=["A"])["error"]
    )


def test_advisor_gets_a_short_summary_and_state_keeps_the_rest(monkeypatch):
    monkeypatch.setattr(tools.bq, "run", _fake_run)
    ctx = SimpleNamespace(state={})
    p = tools.propose_grants(50_000, tool_context=ctx)
    assert not {"sources", "nodes", "edges"} & p.keys()
    assert {"sources", "nodes", "edges"} <= ctx.state["proposal"].keys()
    # Enough to explain the ranking from the real numbers, not guess.
    assert {
        "score",
        "reach",
        "downstream",
        "upstream",
        "exposed",
        "need",
        "distress",
        "risk_pct",
        "rank_score",
        "flags",
        "order",
        "new_reach",
    } <= p["ranking"][0].keys()
    assert p["steps"][0]["name"] == "A" and "risk_pct" in p["how_ranked"]
    assert "reach" in p["how_ranked"] and p["assumptions"]


def test_spend_all_reaches_core_and_summary(monkeypatch):
    monkeypatch.setattr(tools.bq, "run", _fake_run)
    p = tools.propose_grants(50_000, tool_context=SimpleNamespace(state={}), spend_all=True)
    assert p["spend_all"] is True and "weak" in p["grants"][0]
