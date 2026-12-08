"""Run BigQuery queries and return plain, JSON-safe rows."""

import json
import os
from functools import cache
from typing import Any

from google.cloud import bigquery

_TYPES = {bool: "BOOL", int: "INT64", float: "FLOAT64", str: "STRING"}


def run(sql: str, **params: Any) -> list[dict]:
    """Run a query with named parameters. Lists become STRING arrays."""
    if os.getenv("USE_LIVE_BQ", "false").lower() != "true":
        raise RuntimeError("Live BigQuery is off. Set USE_LIVE_BQ=true.")
    config = bigquery.QueryJobConfig(query_parameters=[_param(k, v) for k, v in params.items()])
    rows = _client().query(sql, job_config=config).result()
    return json.loads(json.dumps([dict(r) for r in rows], default=str))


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
