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

## Run it in Cloud Shell

```bash
git clone -b agent https://github.com/wbagais/A4I2026-challenge-3-micro-grants.git
cd A4I2026-challenge-3-micro-grants
python3 -m venv .venv && source .venv/bin/activate
pip install -q google-adk google-cloud-bigquery mcp pytest

gcloud config set project YOUR_PROJECT_ID          # find it with: gcloud projects list
gcloud services enable aiplatform.googleapis.com bigquery.googleapis.com
gcloud beta services mcp enable bigquery.googleapis.com   # the Google-managed BigQuery MCP server
export GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID GOOGLE_CLOUD_LOCATION=us-central1 \
       GOOGLE_GENAI_USE_VERTEXAI=TRUE USE_LIVE_BQ=true
```

**Test** (scoring runs offline; the tool call hits BigQuery):

```bash
pytest -q tests
python3 -c "from agent import tools; print(tools.find_candidates())"
```

A `{"error": ...}` naming a label means `BANK` / `LOAN` in `queries.py` don't match
LocalEconomy → Details.

**Chat** from the repo root:

```bash
adk run agent              # terminal
adk web --port 8080 --allow_origins "https://8080-$WEB_HOST"   # browser: Web Preview → port 8080
```

Without `--allow_origins`, Web Preview loads a blank page and the log shows `403 Forbidden`.
If you get `address already in use`, an old server is still running: `fuser -k 8080/tcp`.

Example conversation: *"We have $50,000. Who should we fund?"* → memo and accept/decline →
*"Why not the runner-up?"* → *"Decline, exclude <name>"* → revised memo → *"Accept"*.
In `adk web`, the State tab shows `proposal`. In `adk run`, type `exit` to quit. In a new shell, re-run `source
.venv/bin/activate` and the `export` line first.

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
