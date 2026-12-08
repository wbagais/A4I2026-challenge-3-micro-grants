# Micro-grant advisor

A chat agent for a grant officer. It proposes grants within a budget, from who a business's failure
would expose on the `LocalEconomy` supply graph (two-hop `MATCH`). It answers follow-ups and records
whether the officer accepts or declines the proposal.

```
agent/
  agent.py      root_agent: one LlmAgent + memo callback   (ADK entry point)
  prompts.py    its instruction
  tools.py      find_candidates, trace_cascade, propose_grants, respond_to_proposal
  core/         pure logic, no I/O: scoring.py, proposal.py (Proposal schema), render.py (memo)
  data/         BigQuery: queries.py (all SQL/GQL), bq.py (client), mcp.py (managed MCP server)
```
Imports point one way: `core/` and `data/` never import each other or the files above them.

The latest proposal is saved as JSON in session state under `proposal`, for a UI to draw. It holds
the grants, the ranking, the cascade nodes and edges, the sensitivity results and the status
(`proposed` / `accepted` / `declined`).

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
