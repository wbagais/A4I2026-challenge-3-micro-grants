from google.adk.agents import LlmAgent, SequentialAgent

from .prompts import ANALYST, MEMO_WRITER, STRATEGIST
from .tools import business_context, find_candidates, score_and_recommend, trace_cascade

MODEL = "gemini-2.5-flash"

graph_analyst = LlmAgent(
    name="graph_analyst",
    model=MODEL,
    description="Finds candidates and traces their supply cascades on LocalEconomy.",
    instruction=ANALYST,
    tools=[find_candidates, trace_cascade, business_context],
    output_key="cascade_analysis",
)

allocation_strategist = LlmAgent(
    name="allocation_strategist",
    model=MODEL,
    description="Scores applicants and recommends one grant, or refuses.",
    instruction=STRATEGIST,
    tools=[score_and_recommend],
    output_key="allocation_strategy",
)

grant_memo_writer = LlmAgent(
    name="grant_memo_writer",
    model=MODEL,
    description="Writes the grant memo from the analysis and the recommendation.",
    instruction=MEMO_WRITER,
    output_key="grant_memo",
)

root_agent = SequentialAgent(
    name="micro_grant_pipeline",
    description="Trace cascades, score applicants, write the grant memo.",
    sub_agents=[graph_analyst, allocation_strategist, grant_memo_writer],
)
