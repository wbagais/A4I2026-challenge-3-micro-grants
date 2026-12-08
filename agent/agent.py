"""Root agent: the advisor chats; after a new proposal, charts are drawn and a checked memo is shown."""

import json
import logging
from collections.abc import AsyncGenerator

from google.adk.agents import BaseAgent, LlmAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event
from google.adk.models import Gemini
from google.genai import types

from .core import charts, render
from .core.proposal import Proposal
from .data.mcp import bigquery_mcp
from .prompts import ADVISOR, MEMO
from .tools import HISTORY, PROPOSAL, find_candidates, propose_grants, respond_to_proposal, trace_cascade

# Lab projects have a low tokens-per-minute quota, and it resets each minute: on a 429, wait and
# retry for up to about a minute instead of failing the officer's turn.
MODEL = Gemini(
    model="gemini-2.5-flash",
    retry_options=types.HttpRetryOptions(
        attempts=6, initial_delay=2, max_delay=30, http_status_codes=[429, 503]
    ),
)
MEMO_INPUT = "memo_input"  # state key: the brief the memo writer reads
SHOWN = "shown_version"  # state key: last proposal version shown as a memo
MEMO_TEXT = "memo_text"  # state key: that memo, kept for the decision record
ARCHIVED = "archived_decision"  # state key: last decision saved as an artifact

log = logging.getLogger(__name__)

advisor = LlmAgent(
    name="advisor",
    model=MODEL,
    description="Proposes micro-grants from the LocalEconomy supply graph and records the officer's decision.",
    instruction=ADVISOR,
    tools=[find_candidates, trace_cascade, propose_grants, respond_to_proposal, bigquery_mcp()],
    disallow_transfer_to_parent=True,
    disallow_transfer_to_peers=True,
)

memo_writer = LlmAgent(
    name="memo_writer",
    model=MODEL,
    description="Turns the latest proposal into a readable memo.",
    instruction=MEMO,
    include_contents="none",
    disallow_transfer_to_parent=True,
    disallow_transfer_to_peers=True,
)


class GrantFlow(BaseAgent):
    """Runs the advisor; code decides when to add charts, the memo, or the decision record."""

    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        async for event in advisor.run_async(ctx):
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
        async for event in memo_writer.run_async(ctx):  # collected, not shown: checked first
            if event.is_final_response() and event.content and event.content.parts:
                draft += "".join(part.text or "" for part in event.content.parts)
        problems = render.verify(draft, p) if draft else ["empty memo"]
        if problems:
            log.warning("memo writer output rejected (%s); showing the code memo", "; ".join(problems))
        text = render.memo(p) if problems else draft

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


def _previous(ctx: InvocationContext, version: int) -> dict | None:
    """The last recorded state of the version before this one, if any."""
    earlier = [h for h in ctx.session.state.get(HISTORY, []) if h["version"] == version - 1]
    return earlier[-1] if earlier else None


root_agent = GrantFlow(
    name="grant_flow",
    description="Micro-grant advisor: proposals, memo with charts, and recorded decisions.",
    sub_agents=[advisor, memo_writer],
)
