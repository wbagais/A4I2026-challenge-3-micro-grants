# Data work: sources, transformations and tables

Corridor: **Market/Castro, San Francisco**. BigQuery project `qwiklabs-gcp-00-13605f0650cc`,
dataset `a4i_econ` (US).

- `notebooks/Data_Build.ipynb` loads the base tables and creates the graph.
- `scripts/sql/` creates the graph, model tables and scorecard. Run the files in number order.

## 1. Data sources

| Source | Used for |
|---|---|
| [SF Registered Business Locations](https://data.sf.gov/resource/g8m3-pdis.json) | `businesses` |
| [SBA 7(a) loans, FY2020 to present](https://data.sba.gov/dataset/7a-504-foia) (file as of 2026-06-30) | `borrowed_from`, `sba_raw` |
| BEA direct requirements (`data/bea_direct_requirements.csv`) | `supplies` |
| [Census LEHD LODES8](https://lehd.ces.census.gov/data/), California workplace jobs, 2023 | `employer_blocks`, `draws_footfall_from` |
| `bigquery-public-data.census_bureau_acs.censustract_2020_5yr` | `tract_demographics` |
| `bigquery-public-data.geo_census_tracts` | Corridor tracts, `business_tracts` |

## 2. Transformations

**Businesses:** 1,596 open locations in the corridor, filtered to **328**. Kept only rows with
an industry code, a company suffix in the legal name, an address without apartment, unit or
suite markers, and an industry in NAICS 31-33, 44-45, 51, 54, 62, 71, 72 or 81.

**Supply links (modeled):** industry pairs from BEA with a coefficient of at least 0.005,
within 1,200 m, excluding very common supplier industries, at most 5 suppliers per buyer.
Result: 1,199 links.

**Footfall links (modeled):** jobs in each census block shared among consumer businesses
(NAICS 44, 45, 71, 72, 81) within 500 m. Block locations are approximated by tract.
Result: 5,121 links.

**Loans:** SBA borrowers matched to corridor businesses by name: 4 loans, 3 businesses,
0 charged off.

**Graph `LocalEconomy`:** `Business` and `Employer` nodes. `Supplies` points supplier to buyer.
`DrawsFootfall` points employer block to business. `ToyBlock` is a practice graph.

**Model pipeline:**

```
sba_raw -> sba_training -> chargeoff_model -> business_risk          \
supplies, draws_footfall_from -> graph_features -> business_clusters  \
supplies -> business_rank                                              > business_scorecard
businesses -> business_tracts -> tract_demographics                   /
```

## 3. What the agent should use

1. **`business_scorecard`** (view), to find and compare businesses.
2. **The cascade query** on `LocalEconomy` (section 6), to show who is exposed.

| Column | Meaning |
|---|---|
| `business_id` | Unique business ID |
| `name` | Business name |
| `naics4` | 4-digit industry code |
| `direct_buyers` | Businesses buying directly from it (modeled) |
| `reach_2hop` | Businesses exposed within 2 supply hops (modeled) |
| `rank_score` | PageRank. All add up to 1; about 0.003 is average |
| `cluster_id` | K-means group (1-4). A label, not an order |
| `chargeoff_prob` | Industry-level SBA charge-off probability (0-1) |
| `same_industry_alternatives` | Other corridor businesses with the same `naics4` |
| `poverty_rate` | Census tract poverty rate (0-1) |
| `no_vehicle_rate` | Share of tract households without a car (0-1) |

For the address in the grant memo, join `businesses` on `business_id`.

## 4. All tables

| Table | Fields |
|---|---|
| `businesses` | `business_id`, `name`, `legal_name`, `address`, `zip`, `naics`, `naics4`, `corridor`, `latitude`, `longitude` |
| `employer_blocks` | `block_id`, `tract`, `jobs`, `lat`, `lon` |
| `supplies` | `edge_id`, `supplier_id`, `buyer_id`, `intensity`, `metres` |
| `draws_footfall_from` | `edge_id`, `block_id`, `business_id`, `worker_share` (workers, not a fraction), `metres` |
| `borrowed_from` | `business_id`, `bank_name`, `gross_approval`, `approval_date`, `loan_status`, `charged_off` |
| `tract_demographics` | `geo_id`, `total_pop`, `median_income`, `poverty_rate`, `no_vehicle_rate`, `assistance_rate` |
| `sba_raw` | Full SBA 7(a) file, all states, individual borrowers removed |
| `sba_training` | `sector` (2-digit NAICS), `charged_off` (1 or 0) |
| `business_risk` | `business_id`, `name`, `chargeoff_prob` |
| `graph_features` | `business_id`, `direct_buyers`, `reach_2hop`, `suppliers`, `footfall` |
| `business_clusters` | `business_id`, `cluster_id` |
| `business_rank` | `business_id`, `score` |
| `business_tracts` | `business_id`, `geo_id` |

## 5. Models

| Model | Type | Input | Notes |
|---|---|---|---|
| `chargeoff_model` | Logistic regression | 2-digit industry | California loans, paid in full (`P I F`) vs charged off. Used in the scorecard |
| `business_cluster_model` | K-means, 4 clusters | The four `graph_features` numbers | Used in the scorecard |
| `sba_repayment_model` | Logistic regression | Industry and loan details | Experiment, not used. We lack loan details for corridor businesses |

## 6. Cascade query

```sql
GRAPH a4i_econ.LocalEconomy
MATCH (seed:Business WHERE seed.name = 'Sonoeasy')
      ((:Business)-[e:Supplies]->(nxt:Business)){1,3}
RETURN
  ARRAY_LENGTH(e) AS hops,
  ARRAY_TO_STRING(ARRAY(SELECT x.name FROM UNNEST(nxt) AS x WITH OFFSET i ORDER BY i), ' -> ') AS chain,
  ARRAY(SELECT ROUND(x.intensity, 4) FROM UNNEST(e) AS x WITH OFFSET i ORDER BY i) AS link_strengths
ORDER BY hops DESC
LIMIT 20
```

## 7. Limitations

- Supply and footfall links are modeled, not observed. Businesses, loans, job counts and
  demographics are real.
- `chargeoff_prob` is the same for every business in a sector, and learns only from loans that
  have ended. It is not a forecast for a particular business.
- A high rank or reach does not mean a business needs or deserves a grant.
- Nothing here predicts what a grant changes. State that as an assumption.
- The supply model favors input-heavy and well-represented industries.
- The AI-written summaries inside `Data_Build.ipynb` have wrong figures and name the wrong
  corridor. Do not quote them.

## 8. To verify

- The files in `scripts/sql/` have not been run as saved. `02_sba_training.sql` reads `sba_raw`;
  the earlier version was built from the notebook.
- The project also has `business_scorecard_view`, `banks` and `borrowed_from_agg`, which are
  not created by the notebook or the script. Confirm their owner before using or deleting them.
