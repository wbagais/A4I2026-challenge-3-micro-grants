"""The agents and the root: the advisor chats, the memo writer writes, GrantFlow (flow.py) runs them."""

from google.adk.agents import LlmAgent
from google.adk.models import Gemini
from google.genai import types

from .data.mcp import bigquery_mcp
from .flow import GrantFlow
from .prompts import ADVISOR, MEMO
from .tools import find_candidates, propose_grants, respond_to_proposal, trace_cascade

# Lab projects have a low tokens-per-minute quota, and it resets each minute: on a 429, wait and
# retry for up to about a minute instead of failing the officer's turn.
MODEL = Gemini(
    model="gemini-2.5-flash",
    retry_options=types.HttpRetryOptions(
        attempts=6, initial_delay=2, max_delay=30, http_status_codes=[429, 503]
    ),
)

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


root_agent = GrantFlow(
    name="grant_flow",
    description="Micro-grant advisor: proposals, memo with charts, and recorded decisions.",
    advisor=advisor,
    memo_writer=memo_writer,
    sub_agents=[advisor, memo_writer],
)
