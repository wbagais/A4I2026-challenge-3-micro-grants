"""The whole flow offline: a scripted model stands in for Gemini, a fake BigQuery for the database."""

import asyncio

import pytest
from test_tools import _fake_run

flow = pytest.importorskip("agent.agent")
from google.adk.models import BaseLlm, LlmResponse
from google.adk.runners import InMemoryRunner
from google.genai import types
from pydantic import Field


class Scripted(BaseLlm):
    """Returns the next scripted part on each model call: a tool call or text."""

    replies: list = Field(default_factory=list)

    async def generate_content_async(self, llm_request, stream=False):
        yield LlmResponse(content=types.Content(role="model", parts=[self.replies.pop(0)]))


def _call(name, **args):
    return types.Part(function_call=types.FunctionCall(name=name, args=args))


def _turn(runner, session_id, text):
    async def go():
        events = []
        message = types.Content(role="user", parts=[types.Part(text=text)])
        async for e in runner.run_async(user_id="u", session_id=session_id, new_message=message):
            events.append(e)
        return events

    return asyncio.run(go())


@pytest.fixture
def runner(monkeypatch):
    writes = []

    def fake_run(name, sql, **params):
        if name == "record-decision":
            writes.append(params)
        return _fake_run(name, sql, **params)

    monkeypatch.setattr("agent.tools.bq.run", fake_run)
    monkeypatch.setattr(flow.advisor, "tools", flow.advisor.tools[:4])  # no MCP connection offline
    r = InMemoryRunner(agent=flow.root_agent, app_name="agent")
    r.writes, r.monkeypatch = writes, monkeypatch
    return r


def _setup(runner, advisor_replies, memo):
    runner.monkeypatch.setattr(flow.advisor, "model", Scripted(model="scripted", replies=advisor_replies))
    runner.monkeypatch.setattr(
        flow.memo_writer, "model", Scripted(model="scripted", replies=[types.Part(text=memo)])
    )
    return asyncio.run(runner.session_service.create_session(app_name="agent", user_id="u")).id


GOOD_MEMO = "**Fund 1 business: $20,000 of $50,000**\n## Recommended grants\n- **A** (1 Main St): $20,000"


def _texts(events):
    return [p.text for e in events if e.content for p in e.content.parts if p.text]


def test_proposal_shows_checked_memo_and_charts(runner):
    sid = _setup(
        runner,
        [_call("propose_grants", budget_usd=50000), types.Part(text="Here is my proposal.")],
        GOOD_MEMO,
    )
    events = _turn(runner, sid, "We have $50k")
    assert _texts(events) == ["Here is my proposal.", GOOD_MEMO]
    # The memo and each chart arrive in separate events: adk web hides text in an artifact event.
    with_artifacts = [e for e in events if e.actions.artifact_delta]
    assert [list(e.actions.artifact_delta) for e in with_artifacts] == [
        ["allocation_v1.png"],
        ["cascade_v1.png"],
    ]
    assert not any(e.content for e in with_artifacts)
    keys = asyncio.run(
        runner.artifact_service.list_artifact_keys(app_name="agent", user_id="u", session_id=sid)
    )
    assert set(keys) == {"allocation_v1.png", "cascade_v1.png"}


def test_wrong_amount_falls_back_to_code_memo(runner):
    bad = GOOD_MEMO.replace("$20,000", "$30,000")
    sid = _setup(
        runner, [_call("propose_grants", budget_usd=50000), types.Part(text="Here is my proposal.")], bad
    )
    texts = _texts(_turn(runner, sid, "We have $50k"))
    assert texts[-1].startswith("**Proposal v1:**")  # the code memo


def test_accept_records_decision_and_archives_memo(runner):
    replies = [
        _call("propose_grants", budget_usd=50000),
        types.Part(text="Here is my proposal."),
        _call("respond_to_proposal", accept=True),
        types.Part(text="Approved."),
    ]
    sid = _setup(runner, replies, GOOD_MEMO)
    _turn(runner, sid, "We have $50k")
    _turn(runner, sid, "Accept")
    assert [w["status"] for w in runner.writes] == ["accepted"]
    session = asyncio.run(runner.session_service.get_session(app_name="agent", user_id="u", session_id=sid))
    assert [h["status"] for h in session.state["history"]] == ["proposed", "accepted"]
    keys = asyncio.run(
        runner.artifact_service.list_artifact_keys(app_name="agent", user_id="u", session_id=sid)
    )
    assert "decision_v1.md" in keys


def test_rate_limits_are_retried():
    assert 429 in flow.MODEL.retry_options.http_status_codes
    assert flow.advisor.model is flow.MODEL and flow.memo_writer.model is flow.MODEL
