"""Run BigQuery queries and return plain, JSON-safe rows plus the job that produced them."""

import json
import os
from functools import cache
from typing import Any

from google.cloud import bigquery

_TYPES = {bool: "BOOL", int: "INT64", float: "FLOAT64", str: "STRING"}
APP_LABEL = "micro-grant-advisor"  # every job carries labels app=<this>, query=<name>


def run(name: str, sql: str, **params: Any) -> tuple[list[dict], dict]:
    """Run a labeled query with named parameters (lists become STRING arrays).

    Returns the rows and the job that produced them: {"query", "job_id", "location"}.
    """
    if os.getenv("USE_LIVE_BQ", "false").lower() != "true":
        raise RuntimeError("Live BigQuery is off. Set USE_LIVE_BQ=true.")
    config = bigquery.QueryJobConfig(
        query_parameters=[_param(k, v) for k, v in params.items()],
        labels={"app": APP_LABEL, "query": name},
    )
    job = _client().query(sql, job_config=config)
    rows = json.loads(json.dumps([dict(r) for r in job.result()], default=str))
    return rows, {"query": name, "job_id": job.job_id, "location": job.location}


def path_steps(path: Any) -> list[dict]:
    """Turn a TO_JSON(p) graph path into hops: from (id, name), to (id, name), intensity."""
    elements = json.loads(path) if isinstance(path, str) else path
    nodes = [e["properties"] for e in elements if e["kind"] == "node"]
    edges = [e["properties"] for e in elements if e["kind"] == "edge"]
    return [
        {
            "from_id": a.get("business_id"),
            "from": a.get("name"),
            "to_id": b.get("business_id"),
            "to": b.get("name"),
            "intensity": e.get("intensity"),
        }
        for a, b, e in zip(nodes, nodes[1:], edges)
    ]


@cache
def _client() -> bigquery.Client:
    return bigquery.Client(project=os.getenv("GOOGLE_CLOUD_PROJECT"))


def _param(name: str, value: Any) -> bigquery.ScalarQueryParameter | bigquery.ArrayQueryParameter:
    if isinstance(value, list):
        return bigquery.ArrayQueryParameter(name, "STRING", value)
    return bigquery.ScalarQueryParameter(name, _TYPES[type(value)], value)
