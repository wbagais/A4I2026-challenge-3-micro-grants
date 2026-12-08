# Frontend — Corridor Resilience & Micro-Grant Workbench

Zero-build single-file UI (`index.html`) using Tailwind CSS + Cytoscape.js.

## Run Locally or in Cloud Shell (2 Seconds)

```bash
cd frontend
python3 -m http.server 8080
```

Then open **Web Preview on port 8080** in Cloud Shell (or `http://localhost:8080` locally).

## Switching from Mock Mode to Your Live ADK Agent

1. Click **API: Mock Mode** in the top-right header.
2. Paste your Cloud Run endpoint (e.g. `https://your-agent.a.run.app/analyze`).
3. Click **Use Live Endpoint**.

## JSON Contract for the Agent Lane (`POST /analyze`)

Request:
```json
{
  "corridor": "Central Market",
  "budget": 50000,
  "anchor_shock": true
}
```

Response shape expected by `index.html`:
```json
{
  "corridor": "Central Market",
  "budget": 50000,
  "anchor_shock_active": true,
  "applicants": [
    {
      "id": "biz_101",
      "name": "Bayside Roasters & Supply",
      "address": "1142 Market St, San Francisco, CA",
      "naics4": "3119 (Food Mfg)",
      "distress_score": 0.62,
      "naive_rank": 4,
      "graph_rank": 1,
      "recommended_award": 30000,
      "exposed_2hop_count": 11,
      "anchor_exposed": true,
      "sba_note": "No charge-off; 1 downstream buyer has active SBA loan",
      "memo": {
        "cascade": "...",
        "runner_up": "...",
        "assumptions": "...",
        "neighborhood": "..."
      },
      "graph": {
        "nodes": [
          { "id": "emp_1", "label": "Medical/Office Block\n(1,400 workers)", "type": "employer", "detail": "..." },
          { "id": "biz_101", "label": "Bayside Roasters", "type": "seed", "detail": "..." }
        ],
        "edges": [
          { "source": "emp_1", "target": "biz_101", "label": "Footfall (420)", "kind": "footfall" }
        ]
      }
    }
  ]
}
```
