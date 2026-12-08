# Micro-grant advisor

A chat agent for a grant officer. It proposes grants within a budget, from who a business's failure
would expose on the `LocalEconomy` supply graph (two-hop `MATCH`). It answers follow-ups and records
whether the officer accepts or declines the proposal.

```
agent/
  agent.py      the agents and root_agent = GrantFlow(advisor, memo_writer)   (ADK entry point)
  flow.py       GrantFlow: memo, charts, Approve / Reject card, click handling
  prompts.py    ADVISOR and MEMO instructions
  tools.py      find_candidates, trace_cascade, propose_grants, respond_to_proposal
  core/         pure logic, no I/O: scoring.py, proposal.py (Proposal schema),
                render.py (code memo, memo brief, memo check), charts.py (PNG charts)
  data/         BigQuery: queries.py (all SQL/GQL), bq.py (client), mcp.py (managed MCP server)
```
Imports point one way: `core/` and `data/` never import each other or the files above them.

How a turn runs:
1. **advisor** (LLM + tools + BigQuery MCP) answers. `propose_grants` saves the proposal as JSON in
   session state under `proposal`: grants, ranking, cascade nodes and edges, sensitivity, the
   BigQuery jobs behind it, and the status.
2. On a **new proposal**, `GrantFlow` (code) draws two charts as artifacts and asks **memo_writer**
   (LLM, no tools) to write the memo from a trimmed brief. Code checks the memo: every grant name
   and dollar amount must match, and no other dollar figures may appear; otherwise the code memo
   is shown instead. Code then adds **How the picks were scored**, a list with every number behind each
   grant and the closest alternative (score = reach × (1 + poverty), the new reach that set the
   funding order, predicted write-off risk and PageRank), and one suggested follow-up above the
   decision line ("Why not <the unfunded business exposing the most>?"). Last comes an
   **Approve / Reject** card.
3. **Deciding.** A click on the card comes back as a function response, and `GrantFlow` records
   it in code (no LLM). Typing *"accept"* or *"decline because …"* goes through the advisor's
   `respond_to_proposal`. Both call `tools.decide`, which writes a row to `a4i_econ.grant_decisions`
   first; only then does the status change. The card does not block the chat: ADK keeps open cards
   out of the model's history, so the officer can ask questions and click later. A card for a
   version that is no longer open records nothing. Every version and decision is also kept in `history`. An
   accepted proposal is locked, and its memo is saved as `decision_v<n>.md`.

**Write-off risk and PageRank** come from `a4i_econ.business_funding_risk` (`risk_pct`: predicted
chance an SBA loan is written off, from a model on SBA 7(a) history; `rank_score`: PageRank). They
are information only: the score never uses them, so the officer can compare them with the picks.
Code flags where they disagree (`ranking[*].flags`), e.g. an unfunded business more central than
every grantee. The funding order is kept in `proposal.steps`. All of it is in session state and in
the `grant_decisions.proposal` record.

## Run it

See [run-agent.md](run-agent.md): setup, checks, chat and troubleshooting, locally or in Cloud Shell.

---

## Challenge brief

### What has to be true of what you build here

- **An ADK agent**, in Python.
- **At least one tool you built yourself.** A Python function tool, or one you defined in MCP
  Toolbox—either counts. The obvious candidate wraps your cascade query. The more valuable one
  holds the logic that is not a single query: deciding what counts as exposure, weighting a path,
  turning a set of paths into a funding recommendation with an amount attached. Consuming only
  prebuilt generic tools and calling that your design does not count.
- **At least one Google-managed MCP server, consumed.** Do not author your own—use BigQuery's
  built-in server or the [MCP Toolbox for Databases](https://github.com/googleapis/mcp-toolbox).
- **Deployed to Google Cloud**—Agent Runtime or Cloud Run, your choice.
- **Your required differentiator: a BigQuery property graph, genuinely traversed.** Your agent
  must run a real multi-hop `MATCH`. A single-hop query, or a `JOIN` with the word "graph" in the
  variable name, does not count—and it is the most common way a team misses the point while
  appearing to hit it.

### The thing worth remembering while you build

**A graph makes a consequence visible. It does not make the decision.**

The most connected business in your corridor is not automatically the best investment—it may
simply be the most robust one. A business three hops downstream with a weak coefficient is barely
affected by anything. And two of your three edge types are modeled by us, which should change
how much weight a recommendation carries.

An agent that ranks by centrality and funds the top of the list has rebuilt Section 2's wrong
answer with extra steps. What you do *after* the traversal—deciding what exposure means,
what the money actually changes, and what you are assuming—is where this becomes useful instead
of merely clever.

See Section 13 of the notebook for the DDL shape and the seven traps.
