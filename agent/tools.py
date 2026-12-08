import os
from typing import Any, Optional
from google.cloud import bigquery


DEFAULT_GQL_CASCADE_SQL = """
SELECT
  seed_id,
  seed_name,
  seed_address,
  seed_naics,
  hop_1_target_id,
  hop_1_target_name,
  hop_1_edge_type,
  hop_1_weight,
  hop_2_target_id,
  hop_2_target_name,
  hop_2_edge_type,
  hop_2_weight
FROM GRAPH_TABLE (
  a4i_econ.corridor_graph
  MATCH (s:Business {business_id: @seed_id})-[e1:Supplies|DrawsFootfall]->(m:Business)
  OPTIONAL MATCH (m)-[e2:Supplies|DrawsFootfall]->(t:Business)
  WHERE @max_hops >= 1
  RETURN
    s.business_id AS seed_id,
    s.name AS seed_name,
    s.address AS seed_address,
    s.naics_code AS seed_naics,
    m.business_id AS hop_1_target_id,
    m.name AS hop_1_target_name,
    LABEL(e1) AS hop_1_edge_type,
    e1.intensity AS hop_1_weight,
    t.business_id AS hop_2_target_id,
    t.name AS hop_2_target_name,
    LABEL(e2) AS hop_2_edge_type,
    e2.intensity AS hop_2_weight
)
"""


def run_gql_cascade(
    seed_business_id: str,
    corridor: str = "central-market",
    max_hops: int = 2,
) -> dict[str, Any]:
    """Runs a multi-hop GQL cascade query against BigQuery `a4i_econ.corridor_graph`."""
    project_id = os.getenv("GOOGLE_CLOUD_PROJECT")
    sql_query = os.getenv("BQ_GQL_CASCADE_QUERY", DEFAULT_GQL_CASCADE_SQL)

    if project_id and os.getenv("USE_LIVE_BQ", "false").lower() == "true":
        client = bigquery.Client(project=project_id)
        job_config = bigquery.QueryJobConfig(
            query_parameters=[
                bigquery.ScalarQueryParameter("seed_id", "STRING", seed_business_id),
                bigquery.ScalarQueryParameter("max_hops", "INT64", max_hops),
            ]
        )
        rows = [dict(row) for row in client.query(sql_query, job_config=job_config).result()]
        has_multi_hop = any(r.get("hop_2_target_id") is not None for r in rows)
        return {
            "source": "bigquery_gql",
            "corridor": corridor,
            "seed_business_id": seed_business_id,
            "max_hops": max_hops,
            "has_multi_hop_cascade": has_multi_hop,
            "edge_provenance": {
                "Supplies": "modeled (BEA direct requirements + industry match)",
                "DrawsFootfall": "modeled (Census LEHD worker allocation)",
            },
            "paths": rows,
        }

    # Local fallback sample for early pipeline testing before live BigQuery execution
    return {
        "source": "sample_corridor_fallback",
        "corridor": corridor,
        "seed_business_id": seed_business_id,
        "max_hops": max_hops,
        "has_multi_hop_cascade": True,
        "edge_provenance": {
            "Supplies": "modeled (BEA direct requirements + industry match)",
            "DrawsFootfall": "modeled (Census LEHD worker allocation)",
        },
        "paths": [
            {
                "seed_id": seed_business_id,
                "seed_name": "Kearny & Market Prep Kitchen",
                "seed_address": "890 Market St, San Francisco, CA",
                "seed_naics": "722310",
                "hop_1_target_id": "BIZ_EVT_02",
                "hop_1_target_name": "Civic Hall Events Space",
                "hop_1_edge_type": "Supplies",
                "hop_1_weight": 0.28,
                "hop_2_target_id": "BIZ_DL_07",
                "hop_2_target_name": "Seventh Street Corner Deli",
                "hop_2_edge_type": "DrawsFootfall",
                "hop_2_weight": 35.0,
            }
        ],
    }


def inspect_fragility_and_tracts(business_ids: list[str]) -> dict[str, Any]:
    """Looks up real SBA loan/charge-off records (`borrowed_from`) and ACS tract demographics."""
    project_id = os.getenv("GOOGLE_CLOUD_PROJECT")
    if project_id and os.getenv("USE_LIVE_BQ", "false").lower() == "true":
        client = bigquery.Client(project=project_id)
        sql = """
        SELECT
          b.business_id,
          b.name,
          b.address,
          b.naics_code,
          t.tract_geoid,
          t.poverty_rate,
          t.no_vehicle_rate,
          t.public_assistance_rate,
          ARRAY_AGG(STRUCT(bf.lender_name, bf.loan_status, bf.charge_off_amount) IGNORE NULLS) AS sba_loans
        FROM `a4i_econ.businesses` b
        LEFT JOIN `a4i_econ.tract_demographics` t
          ON b.tract_geoid = t.tract_geoid
        LEFT JOIN `a4i_econ.borrowed_from` bf
          ON b.business_id = bf.business_id
        WHERE b.business_id IN UNNEST(@biz_ids)
        GROUP BY
          b.business_id, b.name, b.address, b.naics_code,
          t.tract_geoid, t.poverty_rate, t.no_vehicle_rate, t.public_assistance_rate
        """
        job_config = bigquery.QueryJobConfig(
            query_parameters=[bigquery.ArrayQueryParameter("biz_ids", "STRING", business_ids)]
        )
        rows = [dict(row) for row in client.query(sql, job_config=job_config).result()]
        return {
            "source": "bigquery_a4i_econ",
            "data_provenance": {
                "businesses_and_tracts": "real (SF PDDL / Census ACS)",
                "borrowed_from": "real (SBA 7(a)/504 FOIA; sparse joins across files)",
                "unmeasured_fields": ["per-business headcount", "commercial rent arrears"],
            },
            "records": rows,
        }

    return {
        "source": "sample_corridor_fallback",
        "data_provenance": {
            "businesses_and_tracts": "real (SF PDDL / Census ACS)",
            "borrowed_from": "real (SBA 7(a)/504 FOIA; sparse joins across files)",
            "unmeasured_fields": ["per-business headcount", "commercial rent arrears"],
        },
        "records": [
            {
                "business_id": biz_id,
                "tract_geoid": "06075017601",
                "poverty_rate": 0.22,
                "no_vehicle_rate": 0.48,
                "public_assistance_rate": 0.14,
                "sba_loans": [],
            }
            for biz_id in business_ids
        ],
    }


def assess_grant_and_assumptions(
    recommended_grant_usd: float,
    budget_pool_usd: float = 50000.0,
    baseline_fail_prob: float = 0.45,
    post_grant_fail_prob: float = 0.22,
    key_assumption: str = "Grant bridges near-term operating gap enough to shift 6-month closure probability.",
) -> dict[str, Any]:
    """Enforces pool bounds and models failure probability shift without claiming certainty."""
    approved_usd = max(0.0, min(float(recommended_grant_usd), float(budget_pool_usd)))
    prob_shift_pp = round((float(baseline_fail_prob) - float(post_grant_fail_prob)) * 100, 1)
    return {
        "approved_grant_usd": approved_usd,
        "budget_pool_usd": float(budget_pool_usd),
        "remaining_pool_usd": round(float(budget_pool_usd) - approved_usd, 2),
        "within_budget_pool": recommended_grant_usd <= budget_pool_usd,
        "baseline_fail_prob": baseline_fail_prob,
        "post_grant_fail_prob": post_grant_fail_prob,
        "failure_prob_reduction_pp": prob_shift_pp,
        "key_assumption": key_assumption,
        "principle": "A grant changes a probability, not an outcome.",
    }