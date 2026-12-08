# agent/agent.py
from google.adk.agents import LlmAgent, SequentialAgent
from .prompts import (
    ALLOCATION_STRATEGIST_INSTRUCTION,
    GRANT_MEMO_WRITER_INSTRUCTION,
    GRAPH_ANALYST_INSTRUCTION,
)
from .tools import (
    assess_grant_and_assumptions,
    inspect_fragility_and_tracts,
    run_gql_cascade,
)

MODEL_NAME = "gemini-2.5-flash"

graph_analyst = LlmAgent(
    name="graph_analyst",
    model=MODEL_NAME,
    description="Traces multi-hop GQL cascades on a4i_econ.corridor_graph and checks SBA fragility and ACS tract demographics.",
    instruction=GRAPH_ANALYST_INSTRUCTION,
    tools=[run_gql_cascade, inspect_fragility_and_tracts],
    output_key="cascade_analysis",
)

allocation_strategist = LlmAgent(
    name="allocation_strategist",
    model=MODEL_NAME,
    description="Applies anti-hub leverage judgment, compares against the runner-up, checks budget bounds, and models probability shifts.",
    instruction=ALLOCATION_STRATEGIST_INSTRUCTION,
    tools=[assess_grant_and_assumptions],
    output_key="allocation_strategy",
)

grant_memo_writer = LlmAgent(
    name="grant_memo_writer",
    model=MODEL_NAME,
    description="Synthesizes shown traversals, runner-up rationale, tract demographics, probability assumptions, and data provenance into a Grant Memo.",
    instruction=GRANT_MEMO_WRITER_INSTRUCTION,
    output_key="grant_memo",
)

root_agent = SequentialAgent(
    name="challenge3_resilience_pipeline",
    description="Sequential ADK pipeline for Challenge 3 Main Street cascade evaluation and Grant Memo generation.",
    sub_agents=[graph_analyst, allocation_strategist, grant_memo_writer],
)