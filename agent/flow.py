"""GrantFlow, the root agent: code decides when to show a memo, charts and Approve / Reject buttons.

The advisor chats. After it makes a new proposal, the flow shows the checked memo, two charts and
one Approve / Reject card for that version. A click comes back as a function response, which the
flow records in code with tools.decide: no LLM reads it. The card does not block the chat: ADK
keeps open cards out of the model's history, so the officer can keep asking questions and click later.
"""

import json
import logging
import re
from collections.abc import AsyncGenerator

from google.adk.agents import BaseAgent, LlmAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event
from google.genai import types

from .core import charts, render
from .core.proposal import Proposal
from .tools import HISTORY, PROPOSAL, decide

MEMO_INPUT = "memo_input"  # state key: the brief the memo writer reads
SHOWN = "shown_version"  # state key: last proposal version shown as a memo
MEMO_TEXT = "memo_text"  # state key: that memo, kept for the decision record
ARCHIVED = "archived_decision"  # state key: last decision saved as an artifact

CONFIRM = "adk_request_confirmation"  # the call adk web draws as an Approve / Reject card
CARD_ID = "decide-v{version}"  # one card per proposal version
REJECTED_WITH_BUTTON = "rejected with the button"

log = logging.getLogger(__name__)


class GrantFlow(BaseAgent):
    """Runs the advisor, then adds what code decides: memo, charts, decision card, decision record."""

    advisor: LlmAgent
    memo_writer: LlmAgent

    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        if click := _click(ctx):
            async for event in self._on_click(ctx, *click):
                yield event
            return
        async for event in self.advisor.run_async(ctx):
            yield event
        state = ctx.session.state
        p = state.get(PROPOSAL)
        if not p:
            return
        if p["status"] == "proposed" and p["version"] != state.get(SHOWN):
            async for event in self._show(ctx, Proposal(**p)):
                yield event
        elif p["status"] == "accepted" and p.get("decision_id") != state.get(ARCHIVED):
            yield await self._archive(ctx, p)

    async def _show(self, ctx: InvocationContext, p: Proposal) -> AsyncGenerator[Event, None]:
        cb = CallbackContext(ctx)
        cb.state[MEMO_INPUT] = json.dumps(render.brief(p, _previous(ctx, p.version)), indent=1)
        yield self._event(ctx, cb)  # the memo writer reads memo_input from session state

        draft = ""
        async for event in self.memo_writer.run_async(ctx):  # collected, not shown: checked first
            if event.is_final_response() and event.content and event.content.parts:
                draft += "".join(part.text or "" for part in event.content.parts)
        problems = render.verify(draft, p) if draft else ["empty memo"]
        if problems:
            log.warning("memo writer output rejected (%s); showing the code memo", "; ".join(problems))
        text = render.finish(render.memo(p) if problems else draft, p)

        cb = CallbackContext(ctx)
        cb.state[SHOWN], cb.state[MEMO_TEXT] = p.version, text
        yield self._event(ctx, cb, text)

        # One event per chart, with no text: adk web draws an event's artifact in place of its text.
        for name, png in (("allocation", charts.allocation_png(p)), ("cascade", charts.cascade_png(p))):
            cb = CallbackContext(ctx)
            await cb.save_artifact(
                f"{name}_v{p.version}.png", types.Part.from_bytes(data=png, mime_type="image/png")
            )
            yield self._event(ctx, cb)
        if p.grants:  # nothing to approve or reject when no one is funded
            yield self._card(ctx, p)

    def _card(self, ctx: InvocationContext, p: Proposal) -> Event:
        card_id = CARD_ID.format(version=p.version)
        call = types.FunctionCall(
            id=card_id,
            name=CONFIRM,
            args={
                # adk web titles the card "Allow <name>?", so the name is written for the officer.
                "originalFunctionCall": {"id": card_id, "name": render.card_title(p), "args": {}},
                "toolConfirmation": {"hint": render.card_hint(p), "confirmed": False},
            },
        )
        return Event(
            invocation_id=ctx.invocation_id,
            author=self.name,
            branch=ctx.branch,
            content=types.Content(role="model", parts=[types.Part(function_call=call)]),
            long_running_tool_ids={card_id},
        )

    async def _on_click(
        self, ctx: InvocationContext, version: int, approved: bool
    ) -> AsyncGenerator[Event, None]:
        cb = CallbackContext(ctx)
        p = cb.state.get(PROPOSAL)
        if not p or p["version"] != version or p["status"] != "proposed":
            now = f"v{p['version']} is {p['status']}" if p else "there is no proposal"
            yield self._event(
                ctx, cb, f"Proposal v{version} is no longer open ({now}), so nothing was recorded."
            )
            return
        try:
            decided = decide(cb.state, ctx.session.id, approved, "" if approved else REJECTED_WITH_BUTTON)
        except Exception as e:
            log.exception("recording the decision failed")
            yield self._event(ctx, cb, f"The decision was not recorded: {type(e).__name__}: {e}")
            return
        yield self._event(ctx, cb, render.decided(Proposal(**decided)))
        if approved:
            yield await self._archive(ctx, decided)

    async def _archive(self, ctx: InvocationContext, p: dict) -> Event:
        cb = CallbackContext(ctx)
        record = f"# Approved: proposal v{p['version']}\n\nDecision ID: {p['decision_id']}\n\n"
        await cb.save_artifact(
            f"decision_v{p['version']}.md",
            types.Part.from_bytes(
                data=(record + ctx.session.state.get(MEMO_TEXT, "")).encode(), mime_type="text/markdown"
            ),
        )
        cb.state[ARCHIVED] = p["decision_id"]
        return self._event(ctx, cb)

    def _event(self, ctx: InvocationContext, cb: CallbackContext, text: str | None = None) -> Event:
        content = types.Content(role="model", parts=[types.Part(text=text)]) if text else None
        return Event(
            invocation_id=ctx.invocation_id,
            author=self.name,
            branch=ctx.branch,
            content=content,
            actions=cb.actions,
        )


def _click(ctx: InvocationContext) -> tuple[int, bool] | None:
    """(version, approved) if this turn is a click on a decision card, else None."""
    for part in ctx.user_content.parts if ctx.user_content and ctx.user_content.parts else []:
        r = part.function_response
        if r and r.name == CONFIRM and (m := re.fullmatch(CARD_ID.format(version=r"(\d+)"), r.id or "")):
            return int(m[1]), bool((r.response or {}).get("confirmed"))
    return None


def _previous(ctx: InvocationContext, version: int) -> dict | None:
    """The last recorded state of the version before this one, if any."""
    earlier = [h for h in ctx.session.state.get(HISTORY, []) if h["version"] == version - 1]
    return earlier[-1] if earlier else None
