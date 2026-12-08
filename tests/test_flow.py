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
    texts = _texts(events)
    assert texts[0] == "Here is my proposal." and len(texts) == 2
    assert texts[1].startswith(f"{GOOD_MEMO}\n\n## How the picks were scored\n")
    assert "  - Write-off risk 12%\n  - PageRank 0.005 (1.7× average)" in texts[1]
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


def _cards(events):
    calls = [p.function_call for e in events if e.content for p in e.content.parts if p.function_call]
    return [c for c in calls if c.name == "adk_request_confirmation"]


def _click(runner, session_id, version, approved):
    response = types.FunctionResponse(
        id=f"decide-v{version}", name="adk_request_confirmation", response={"confirmed": approved}
    )
    message = types.Content(role="user", parts=[types.Part(function_response=response)])

    async def go():
        return [e async for e in runner.run_async(user_id="u", session_id=session_id, new_message=message)]

    return asyncio.run(go())


PROPOSE = [_call("propose_grants", budget_usd=50000), types.Part(text="Here is my proposal.")]


def test_card_follows_memo_and_approve_records_in_code(runner):
    sid = _setup(runner, [*PROPOSE, types.Part(text="It protects 3 buyers.")], GOOD_MEMO)
    events = _turn(runner, sid, "We have $50k")
    cards = _cards(events)
    assert [(c.name, c.id) for c in cards] == [("adk_request_confirmation", "decide-v1")]
    assert cards[0].args["originalFunctionCall"]["name"] == "these grants (proposal v1)"  # "Allow …?"
    assert cards[0].args["toolConfirmation"]["hint"] == (
        "Approve to fund A ($20,000): $20,000 of your $50,000. "
        "Reject to change it. You can keep asking questions before you choose."
    )
    assert events[-1].content.parts[0].function_call  # the card comes last, after memo and charts

    # A question while the card is open is answered by the advisor, and no new card appears.
    question = _turn(runner, sid, "What does A protect?")
    assert _texts(question) == ["It protects 3 buyers."] and not _cards(question)

    texts = _texts(_click(runner, sid, 1, approved=True))  # no advisor reply is scripted: code only
    assert texts[0].startswith("Approved proposal v1: A ($20,000), $20,000 in total. Decision ID: ")
    assert [w["status"] for w in runner.writes] == ["accepted"]
    keys = asyncio.run(
        runner.artifact_service.list_artifact_keys(app_name="agent", user_id="u", session_id=sid)
    )
    assert "decision_v1.md" in keys


def test_reject_records_and_asks_what_to_change(runner):
    sid = _setup(runner, list(PROPOSE), GOOD_MEMO)
    _turn(runner, sid, "We have $50k")
    texts = _texts(_click(runner, sid, 1, approved=False))
    assert texts[0].startswith("Proposal v1 rejected and recorded. What should change?")
    assert [(w["status"], w["decline_reason"]) for w in runner.writes] == [
        ("declined", "rejected with the button")
    ]


def test_stale_card_records_nothing(runner):
    replies = [
        *PROPOSE,
        _call("respond_to_proposal", accept=False, reason="too few"),
        types.Part(text="Noted."),
    ]
    sid = _setup(runner, replies, GOOD_MEMO)
    _turn(runner, sid, "We have $50k")
    _turn(runner, sid, "Decline, too few")  # typed decision: the v1 card is no longer open
    texts = _texts(_click(runner, sid, 1, approved=True))
    assert texts == ["Proposal v1 is no longer open (v1 is declined), so nothing was recorded."]
    assert [w["status"] for w in runner.writes] == ["declined"]


def test_no_card_and_no_decision_when_nothing_is_funded(runner):
    replies = [
        _call("propose_grants", budget_usd=5000),  # below the minimum grant
        types.Part(text="Here is my proposal."),
        _call("respond_to_proposal", accept=True),
        types.Part(text="Nothing to accept."),
    ]
    sid = _setup(runner, replies, "**Fund no one**")
    events = _turn(runner, sid, "We have $5k")
    assert not _cards(events)
    assert _texts(events)[-1].endswith(
        "Nothing to approve. Tell me what to change: the budget, the grant limits, or the applicants."
    )
    _turn(runner, sid, "Accept")
    assert runner.writes == []  # decide refused: nothing recorded
