from google.adk.agents import LlmAgent
from google.adk.agents.callback_context import CallbackContext
from google.genai import types

from .core.proposal import Proposal
from .core.render import memo
from .data.mcp import bigquery_mcp
from .prompts import ADVISOR
from .tools import PROPOSAL, find_candidates, propose_grants, respond_to_proposal, trace_cascade

MODEL = "gemini-2.5-flash"
SHOWN = "shown_version"  # state key: last proposal version rendered to the officer


def show_new_proposal(callback_context: CallbackContext) -> types.Content | None:
    """After the agent replies, render the memo once for each new proposal version."""
    p = callback_context.state.get(PROPOSAL)
    if not p or p["version"] == callback_context.state.get(SHOWN):
        return None
    callback_context.state[SHOWN] = p["version"]
    return types.Content(role="model", parts=[types.Part(text=memo(Proposal(**p)))])


root_agent = LlmAgent(
    name="grant_advisor",
    model=MODEL,
    description="Proposes micro-grants from the LocalEconomy supply graph and records the officer's decision.",
    instruction=ADVISOR,
    tools=[find_candidates, trace_cascade, propose_grants, respond_to_proposal, bigquery_mcp()],
    after_agent_callback=show_new_proposal,
)
