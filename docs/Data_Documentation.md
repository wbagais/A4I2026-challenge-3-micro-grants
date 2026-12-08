# Data pipeline and agent integration

Corridor: **Market/Castro, San Francisco**. BigQuery project `qwiklabs-gcp-00-13605f0650cc`,
dataset `a4i_econ` (US).

```
public sources -> notebook (extract, filter, load) -> base tables -> LocalEconomy graph -> agent
                                                          |
                                                          +-> models and scorecard (analysis)
```

**The agent reads the graph and base tables. It does not call the scorecard or the models.**

## 1. Extract

| Source | What we took |
|---|---|
| [SF Registered Business Locations](https://data.sf.gov/resource/g8m3-pdis.json) | Open locations in the corridor |
| [SBA 7(a) loans, FY2020 to present](https://data.sba.gov/dataset/7a-504-foia), as of 2026-06-30 | Borrower, lender, amount, industry, outcome |
| BEA direct requirements (`data/bea_direct_requirements.csv`) | How much each industry buys from another |
| [Census LEHD LODES8](https://lehd.ces.census.gov/data/), California, 2023 | Jobs per census block |
| `bigquery-public-data.census_bureau_acs.censustract_2020_5yr` | Poverty, car access, assistance |
| `bigquery-public-data.geo_census_tracts` | Tract boundaries |

## 2. Transform (`notebooks/Data_Build.ipynb`)

| Step | Rule | Result |
|---|---|---|
| Filter businesses | Keep rows with an industry code, a company suffix in the legal name, no apartment/unit/suite in the address, and NAICS 31-33, 44-45, 51, 54, 62, 71, 72 or 81 | 1,596 to 328 |
| Clean loans | Drop individual borrowers | 40,191 California loans |
| Match loans | Business name equals SBA borrower name, within San Francisco ZIPs | 4 loans, 3 businesses, 0 charged off |
| Supply links (modeled) | BEA coefficient at least 0.005, within 1,200 m, very common suppliers removed, at most 5 suppliers per buyer | 1,199 |
| Footfall links (modeled) | A block's jobs shared among consumer businesses within 500 m; block location approximated by tract | 5,121 |
| Demographics | ACS rates for the corridor's tracts | 8 tracts |

## 3. Load

| Table | Fields |
|---|---|
| `businesses` | `business_id`, `name`, `legal_name`, `address`, `zip`, `naics`, `naics4`, `corridor`, `latitude`, `longitude` |
| `employer_blocks` | `block_id`, `tract`, `jobs`, `lat`, `lon` |
| `supplies` | `edge_id`, `supplier_id`, `buyer_id`, `intensity`, `metres` |
| `draws_footfall_from` | `edge_id`, `block_id`, `business_id`, `worker_share` (workers, not a fraction), `metres` |
| `borrowed_from` | `business_id`, `bank_name`, `gross_approval`, `approval_date`, `loan_status`, `charged_off` |
| `tract_demographics` | `geo_id`, `total_pop`, `median_income`, `poverty_rate`, `no_vehicle_rate`, `assistance_rate` |
| `sba_raw` | Full SBA 7(a) file, all states, individual borrowers removed |

## 4. Graph `LocalEconomy`

Built by `scripts/sql/01_property_graph.sql`, which also creates `banks` and `borrowed_from_agg`.

| Element | From | Direction |
|---|---|---|
| `Business` node | `businesses` | |
| `Employer` node | `employer_blocks` | |
| `Bank` node | `banks` | |
| `Supplies` edge | `supplies` | supplier to buyer |
| `DrawsFootfall` edge | `draws_footfall_from` | employer block to business |
| `BorrowedFrom` edge | `borrowed_from_agg` | business to bank |

## 5. Models and derived tables (analysis)

Run the files in `scripts/sql/` in number order.

| File | Creates | What it is |
|---|---|---|
| `02` | `sba_training` | Finished California loans: `sector`, `charged_off` |
| `03` | `chargeoff_model` | Logistic regression on 2-digit industry |
| `04` | `business_risk` | `chargeoff_prob` per business |
| `05` | `graph_features` | `direct_buyers`, `reach_2hop`, `suppliers`, `footfall` |
| `06` | `business_cluster_model`, `business_clusters` | K-means, 4 groups |
| `07` | `business_rank` | PageRank over supply links, 30 rounds |
| `08` | `business_tracts` | Census tract per business |
| `09` | `business_scorecard` (view) | One row per business, combining the above |
| `10` | `sba_repayment_model`, `business_funding_risk` (view) | `risk_pct` for an assumed $15,000 loan |

`business_scorecard` columns:

| Column | Meaning |
|---|---|
| `business_id`, `name`, `naics4` | Identity and industry |
| `direct_buyers`, `reach_2hop` | Modeled exposure |
| `rank_score` | PageRank; all add up to 1, about 0.003 is average |
| `cluster_id` | K-means group, a label only |
| `chargeoff_prob` | Industry-level SBA charge-off probability (0-1) |
| `same_industry_alternatives` | Other businesses with the same `naics4` |
| `poverty_rate`, `no_vehicle_rate` | Census tract need (0-1) |

## 6. Agent integration (`agent` branch)

Described from the code on `origin/agent` at commit `0904679`. See `docs/agent.md` and
`docs/run-agent.md` on that branch.

**What it reads**

| Need | Source |
|---|---|
| Candidates and cascades | `Supplies` traversal on `LocalEconomy`, up to 2 hops, both directions |
| Loans | `BorrowedFrom` and `Bank` in the graph |
| Footfall | `DrawsFootfall` in the graph |
| Address and need | `businesses`, `tract_demographics`, public tract boundaries |
| Other questions | Google-managed BigQuery MCP server (read tools) |

It writes each accept or decline to `a4i_econ.grant_decisions`.

**Tools:** `find_candidates`, `trace_cascade`, `propose_grants`, `respond_to_proposal`, plus MCP.

**How it decides**

1. With no named applicants, it takes the top 5 businesses that expose 5 to 25 others.
2. `reach` = downstream + 0.5 x upstream, where each exposed business counts the strength of
   its strongest path (paths under 0.01 are ignored; a charged-off business counts double).
3. `score` = `reach` x (1 + tract poverty), x 1.5 if the applicant has a charged-off loan.
4. It funds in order of new reach not already covered (minimum 0.05 unless asked to spend all).
5. Grant = minimum + $5,000 per newly protected business, capped at the maximum
   (placeholders $10,000 and $25,000).

**Flow:** advisor agent proposes, code draws two charts, a memo agent writes the memo, code
checks names and amounts, and the officer clicks Approve or Reject.

**Run it** (on the `agent` branch):

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# create agent/.env as shown in docs/run-agent.md (USE_LIVE_BQ=true)
adk web
```

The team's run guide names a Cloud Run service, `micro-grant-agent` (us-central1).

## 7. Limitations

- Supply and footfall links are modeled. Businesses, loans, job counts and demographics are real.
- No corridor business has a charged-off loan, so the agent's distress and fragility weights
  never apply to this data.
- `chargeoff_prob` and `risk_pct` depend on industry, not on the individual business.
- A high rank or reach does not mean a business needs a grant.
- Nothing predicts what a grant changes.
- The supply model favors input-heavy and well-represented industries.
- The AI-written summaries in the notebook have wrong figures. Do not quote them.

## 8. Open issues

- **Two scripts create `sba_repayment_model`.** `scripts/train_sba_repayment_model.sql` uses
  `auto_class_weights = TRUE`, which inflates probabilities; `10` does not. Whichever ran last
  wins, so run `10` before quoting `risk_pct`.
- **Footfall total in the agent:** `agent/data/queries.py` sums `worker_share * jobs`, but
  `worker_share` is already a headcount. Footfall is not part of the score.
- The files in `scripts/sql/` have not been run as saved.
- `business_scorecard_view` in the project is not created by any script here.
