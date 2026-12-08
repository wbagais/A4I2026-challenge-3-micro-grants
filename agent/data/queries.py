"""All SQL and GQL. The only place that names tables, labels and columns."""

DATASET = "a4i_econ"
GRAPH = f"{DATASET}.LocalEconomy"
TRACTS = "bigquery-public-data.geo_census_tracts.us_census_tracts_national"

# Graph labels. BANK and LOAN are assumed: confirm in BigQuery -> LocalEconomy -> Details.
BUSINESS = "Business"
EMPLOYER = "Employer"
SUPPLIES = "Supplies"
FOOTFALL = "DrawsFootfall"
BANK = "Bank"
LOAN = "BorrowedFrom"

MAX_PATHS = 500

PROVENANCE = {
    "real": ["businesses", "employer_blocks.jobs", "borrowed_from (SBA 7(a))", "tract_demographics (ACS)"],
    "modeled": [f"{SUPPLIES} (BEA rates)", f"{FOOTFALL} (LEHD jobs)"],
    "predicted": ["risk_pct (write-off model on SBA 7(a) history)", "rank_score (PageRank)"],
}

CANDIDATES = f"""
GRAPH {GRAPH}
MATCH (seed:{BUSINESS})-[:{SUPPLIES}]->{{1,2}}(exposed:{BUSINESS})
RETURN seed.business_id AS business_id, seed.name AS name, seed.naics4 AS naics4,
       COUNT(DISTINCT exposed.business_id) AS exposed_2hop
NEXT
FILTER exposed_2hop >= @min_exposed AND exposed_2hop <= @max_exposed
RETURN business_id, name, naics4, exposed_2hop
ORDER BY exposed_2hop DESC
"""

_SEED = f"(seed:{BUSINESS} WHERE seed.business_id = @id)"


def cascade(direction: str, hops: int) -> str:
    """GQL for every supply path of 1..hops links into or out of the seed."""
    link = f"-[:{SUPPLIES}]->{{1,{hops}}}"
    target = f"(x:{BUSINESS})"
    pattern = {"downstream": _SEED + link + target, "upstream": target + link + _SEED}[direction]
    return f"""
GRAPH {GRAPH}
MATCH p = {pattern}
WHERE x.business_id != @id
RETURN x.business_id AS target_id, x.name AS target_name, TO_JSON(p) AS path
LIMIT {MAX_PATHS + 1}
"""


PROFILE = f"""
SELECT b.business_id, b.name, b.address, t.geo_id AS tract, t.poverty_rate, t.no_vehicle_rate
FROM `{DATASET}.businesses` b
LEFT JOIN `{TRACTS}` g ON ST_CONTAINS(g.tract_geom, ST_GEOGPOINT(b.longitude, b.latitude))
LEFT JOIN `{DATASET}.tract_demographics` t ON t.geo_id = g.geo_id
WHERE b.business_id IN UNNEST(@ids)
"""

LOANS = f"""
GRAPH {GRAPH}
MATCH (b:{BUSINESS})-[l:{LOAN}]->(k:{BANK})
WHERE b.business_id IN UNNEST(@ids)
RETURN b.business_id AS business_id, k.bank_name AS bank, l.loan_count AS loan_count,
       l.total_approved AS total_approved, l.any_charged_off AS any_charged_off,
       l.loan_statuses AS loan_statuses
"""

RISK_TABLE = f"{DATASET}.business_funding_risk"

# Information only: shown next to the score, never part of it.
RISK = f"""
SELECT business_id, risk_pct, rank_score
FROM `{RISK_TABLE}`
WHERE business_id IN UNNEST(@ids)
"""

FOOTFALL_WORKERS = f"""
GRAPH {GRAPH}
MATCH (e:{EMPLOYER})-[f:{FOOTFALL}]->(b:{BUSINESS})
WHERE b.business_id IN UNNEST(@ids)
RETURN b.business_id AS business_id, SUM(f.worker_share * e.jobs) AS workers_nearby
"""

DECISIONS = f"{DATASET}.grant_decisions"

# One script: create the append-only decision log on first use, then add one row.
RECORD_DECISION = f"""
CREATE TABLE IF NOT EXISTS `{DECISIONS}` (
  decision_id STRING, session_id STRING, version INT64, status STRING, decline_reason STRING,
  budget_usd FLOAT64, allocated_usd FLOAT64, grants JSON, proposal JSON,
  source_job_ids ARRAY<STRING>, decided_at TIMESTAMP
);
INSERT INTO `{DECISIONS}` VALUES (
  @decision_id, @session_id, @version, @status, NULLIF(@decline_reason, ''),
  @budget_usd, @allocated_usd, PARSE_JSON(@grants), PARSE_JSON(@proposal),
  @source_job_ids, CURRENT_TIMESTAMP()
);
"""
