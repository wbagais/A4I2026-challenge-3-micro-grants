# Run the agent locally

How to run the micro-grant advisor on your own machine (macOS or Linux). For what it does and how
it is built, see [agent.md](agent.md).

## 1. Prerequisites

- Python 3.11 or newer
- The [gcloud CLI](https://cloud.google.com/sdk/docs/install)
- A Google Cloud project where the `a4i_econ` dataset and the `LocalEconomy` graph are loaded

## 2. Set up (once)

From the repo root:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -q -r requirements.txt
```

Sign in, and let local code use your credentials:

```bash
gcloud auth login
gcloud auth application-default login
```

Pick the project and turn on the APIs the agent uses:

```bash
gcloud config set project YOUR_PROJECT_ID          # list them with: gcloud projects list
gcloud services enable aiplatform.googleapis.com bigquery.googleapis.com
gcloud beta services mcp enable bigquery.googleapis.com   # the Google-managed BigQuery MCP server
```

Write the agent's settings. ADK reads `agent/.env` on every start, and git ignores it:

```bash
cat > agent/.env <<EOF
GOOGLE_GENAI_USE_VERTEXAI=TRUE
GOOGLE_CLOUD_PROJECT=$(gcloud config get-value project)
GOOGLE_CLOUD_LOCATION=us-central1
USE_LIVE_BQ=true
EOF
cat agent/.env
```

Check that `GOOGLE_CLOUD_PROJECT=` shows a real project ID, not an empty value.

## 3. Check it works

```bash
pytest -q tests                                     # offline: scoring, allocation, memo
set -a; source agent/.env; set +a
python3 -c "from agent import tools; print(tools.find_candidates())"   # live BigQuery
```

The second command should print a list of candidates. An `{"error": ...}` that names a label means
`BANK` / `LOAN` in `agent/data/queries.py` don't match the graph (BigQuery → LocalEconomy → Details).

## 4. Chat

```bash
adk web            # browser at http://127.0.0.1:8000, pick "agent", start a new session
adk run agent      # or in the terminal; type exit to quit
```

Try: *"We have $50,000, grants between $5,000 and $20,000 per business. Who should we fund?"* →
memo and two charts (you can give a minimum, a maximum, both or neither; any limit you don't
give uses a placeholder, which the memo labels as such) → *"Why not the runner-up?"* →
**Reject** (or *"Decline, exclude <name>"*) → revised memo with a new card → **Approve** → confirmation
with a decision ID. Questions work while a card is open; the card stays clickable.
In `adk web`, the **State** tab shows `proposal` and `history`, and the **Artifacts** tab the charts
and the approved memo (`decision_v<n>.md`).

In a new terminal, run `source .venv/bin/activate` again before `adk`.

## Confirm the data came from BigQuery

Every proposal lists the queries behind it in `proposal.sources` (State tab): query name, BigQuery
`job_id`, location and business. Every query the agent runs carries the label
`app=micro-grant-advisor`. List them:

```sql
SELECT creation_time, job_id, (SELECT value FROM UNNEST(labels) WHERE key = 'query') AS query_name
FROM `region-us`.INFORMATION_SCHEMA.JOBS_BY_USER
WHERE EXISTS (SELECT 1 FROM UNNEST(labels) WHERE key = 'app' AND value = 'micro-grant-advisor')
ORDER BY creation_time DESC
LIMIT 50
```

Or open one job: `bq show -j --location=US <job_id>` shows its exact query text. The BigQuery MCP
tools run their own, unlabeled jobs; see their calls in the `adk web` Events panel.

## See the recorded decisions

Every accept and decline adds a row to `a4i_econ.grant_decisions` (created on first use, never
updated):

```sql
SELECT decided_at, version, status, decline_reason, allocated_usd, decision_id
FROM a4i_econ.grant_decisions
ORDER BY decided_at DESC
```

## Update the Cloud Run deployment

The agent runs as the Cloud Run service `micro-grant-agent` (us-central1). Redeploy from the repo
root, on the `agent` branch, after `git pull`:

```bash
adk deploy cloud_run \
  --project $(gcloud config get-value project) --region us-central1 \
  --service_name micro-grant-agent --app_name agent --with_ui \
  ./agent
```

- `--app_name agent` must stay: the frontend calls `/apps/agent/...`.
- The image installs `agent/requirements.txt` and includes `agent/.env`, so check `cat agent/.env` first.
- Recording decisions writes to BigQuery. If accepting fails with `Access Denied` on the live
  service, give its service account write access:

```bash
SA=$(gcloud run services describe micro-grant-agent --region us-central1 \
     --format='value(spec.template.spec.serviceAccountName)')
SA=${SA:-$(gcloud projects describe $(gcloud config get-value project) \
     --format='value(projectNumber)')-compute@developer.gserviceaccount.com}
gcloud projects add-iam-policy-binding $(gcloud config get-value project) \
  --member="serviceAccount:$SA" --role=roles/bigquery.dataEditor
```

Check it: open the service URL, pick `agent`, and run the example conversation.

## Troubleshooting

| You see | Fix |
|---|---|
| `address already in use` | An old server is running: `lsof -i :8000`, then `kill <PID>` |
| `cannot import name 'McpToolset'` or `No module named ...` | Run `source .venv/bin/activate`, then `pip install -r requirements.txt`; check `which adk` points into `.venv` |
| `No API key was provided` | `agent/.env` is missing or lacks `GOOGLE_GENAI_USE_VERTEXAI=TRUE` |
| `Permission denied on resource project YOUR_PROJECT_ID` | The placeholder is still in `agent/.env`: put your project ID |
| `Could not resolve project using application default credentials` | `GOOGLE_CLOUD_PROJECT` is empty, or run `gcloud auth application-default login` |
| Accept fails with `Access Denied` | Your account cannot create tables in `a4i_econ`; the decision was not recorded |
| `name '…' is not defined` in `agent.py` | The file was edited by accident: `git checkout -- agent/agent.py` |

## Running in Cloud Shell instead

Same steps with two differences. Skip both `gcloud auth` commands, because Cloud Shell is already
signed in. Start the web UI on a port Web Preview can reach:

```bash
adk web --port 8080 --allow_origins "https://8080-$WEB_HOST"   # Web Preview → port 8080
```

If port 8080 is in use: `fuser -k 8080/tcp`.
