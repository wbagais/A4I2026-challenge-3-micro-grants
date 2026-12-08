"""The Google-managed BigQuery MCP server, for questions the custom tools do not cover."""

import os
from functools import cache

import google.auth
from google.adk.tools.mcp_tool import McpToolset, StreamableHTTPConnectionParams
from google.auth.transport.requests import Request

URL = "https://bigquery.googleapis.com/mcp"
READ_TOOLS = ["list_dataset_ids", "list_table_ids", "get_dataset_info", "get_table_info", "execute_sql"]


def bigquery_mcp() -> McpToolset:
    return McpToolset(
        connection_params=StreamableHTTPConnectionParams(url=URL),
        tool_filter=READ_TOOLS,
        header_provider=_headers,
    )


def _headers(_context) -> dict[str, str]:
    creds = _credentials()
    if not creds.valid:
        creds.refresh(Request())
    return {
        "Authorization": f"Bearer {creds.token}",
        "x-goog-user-project": os.getenv("GOOGLE_CLOUD_PROJECT", ""),
    }


@cache
def _credentials():
    return google.auth.default(scopes=["https://www.googleapis.com/auth/bigquery"])[0]
