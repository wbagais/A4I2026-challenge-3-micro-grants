from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from google.cloud import bigquery
import httpx

app = FastAPI()
PROJECT_ID = "qwiklabs-gcp-00-13605f0650cc"
DATASET = "a4i_econ"
AGENT_RUN_URL = "https://micro-grant-agent-520767609050.us-central1.run.app/run"

bq_client = bigquery.Client(project=PROJECT_ID)


class ChatReq(BaseModel):
    message: str


@app.get("/")
def serve_ui():
    return FileResponse("index.html")


@app.get("/sf-hero.jpg")
def serve_hero():
    return FileResponse("sf-hero.jpg")


@app.get("/api/candidates")
def get_candidates():
    sql = f"""
    WITH supply_cascade AS (
      SELECT
        seed_id,
        COUNT(DISTINCT exposed_id) AS exposed_2hop
      FROM GRAPH_TABLE (
        `{PROJECT_ID}.{DATASET}.LocalEconomy`
        MATCH (seed:Business)-[:Supplies]->{{1,2}}(exposed:Business)
        WHERE seed.business_id != exposed.business_id
        COLUMNS (seed.business_id AS seed_id, exposed.business_id AS exposed_id)
      )
      GROUP BY seed_id
    ),
    sba AS (
      SELECT
        business_id,
        COUNT(*) AS loan_count,
        ROUND(SUM(gross_approval), 0) AS total_sba,
        LOGICAL_OR(charged_off) AS has_charge_off
      FROM `{PROJECT_ID}.{DATASET}.borrowed_from`
      GROUP BY business_id
    ),
    footfall AS (
      SELECT
        business_id,
        ROUND(SUM(worker_share), 1) AS worker_footfall
      FROM `{PROJECT_ID}.{DATASET}.draws_footfall_from`
      GROUP BY business_id
    )
    SELECT
      b.business_id,
      b.name,
      b.legal_name,
      b.naics4,
      b.address,
      b.latitude,
      b.longitude,
      COALESCE(sc.exposed_2hop, 0) AS exposed_2hop,
      COALESCE(s.loan_count, 0) AS sba_loans,
      COALESCE(s.total_sba, 0) AS total_sba,
      COALESCE(s.has_charge_off, FALSE) AS has_charge_off,
      COALESCE(f.worker_footfall, 0) AS worker_footfall
    FROM `{PROJECT_ID}.{DATASET}.businesses` b
    LEFT JOIN supply_cascade sc ON sc.seed_id = b.business_id
    LEFT JOIN sba s ON s.business_id = b.business_id
    LEFT JOIN footfall f ON f.business_id = b.business_id
    WHERE (COALESCE(sc.exposed_2hop, 0) BETWEEN 5 AND 25
           AND b.naics4 NOT LIKE '51%' AND b.naics4 NOT LIKE '54%')
       OR COALESCE(s.loan_count, 0) > 0
    ORDER BY exposed_2hop DESC, total_sba DESC
    LIMIT 10
    """
    rows = [dict(r) for r in bq_client.query(sql).result()]
    return {"project": PROJECT_ID, "candidates": rows}


@app.get("/api/cascade/{business_id}")
def get_cascade_map(business_id: str):
    sql = f"""
    WITH downstream AS (
      SELECT DISTINCT
        s.business_id AS seed_id, s.name AS seed_name, s.latitude AS seed_lat, s.longitude AS seed_lon,
        e.business_id AS target_id, e.name AS target_name, e.address AS target_addr,
        e.latitude AS target_lat, e.longitude AS target_lon,
        'downstream' AS direction
      FROM GRAPH_TABLE (
        `{PROJECT_ID}.{DATASET}.LocalEconomy`
        MATCH (seed:Business WHERE seed.business_id = @biz_id)-[:Supplies]->{{1,2}}(exposed:Business)
        WHERE seed.business_id != exposed.business_id
        COLUMNS (seed.business_id AS s_id, exposed.business_id AS e_id)
      ) g
      JOIN `{PROJECT_ID}.{DATASET}.businesses` s ON s.business_id = g.s_id
      JOIN `{PROJECT_ID}.{DATASET}.businesses` e ON e.business_id = g.e_id
      LIMIT 15
    ),
    upstream AS (
      SELECT DISTINCT
        s.business_id AS seed_id, s.name AS seed_name, s.latitude AS seed_lat, s.longitude AS seed_lon,
        u.business_id AS target_id, u.name AS target_name, u.address AS target_addr,
        u.latitude AS target_lat, u.longitude AS target_lon,
        'upstream' AS direction
      FROM GRAPH_TABLE (
        `{PROJECT_ID}.{DATASET}.LocalEconomy`
        MATCH (sup:Business)-[:Supplies]->{{1,2}}(seed:Business WHERE seed.business_id = @biz_id)
        WHERE seed.business_id != sup.business_id
        COLUMNS (seed.business_id AS s_id, sup.business_id AS u_id)
      ) g
      JOIN `{PROJECT_ID}.{DATASET}.businesses` s ON s.business_id = g.s_id
      JOIN `{PROJECT_ID}.{DATASET}.businesses` u ON u.business_id = g.u_id
      LIMIT 15
    )
    SELECT * FROM downstream
    UNION ALL
    SELECT * FROM upstream
    """
    job_config = bigquery.QueryJobConfig(
        query_parameters=[bigquery.ScalarQueryParameter("biz_id", "STRING", business_id)]
    )
    rows = [dict(r) for r in bq_client.query(sql, job_config=job_config).result()]
    return {"business_id": business_id, "edges": rows}


@app.get("/api/cascade-by-name/{biz_name}")
def get_cascade_by_name(biz_name: str):
    sql = f"""
    WITH downstream AS (
      SELECT DISTINCT
        s.business_id AS seed_id, s.name AS seed_name, s.latitude AS seed_lat, s.longitude AS seed_lon,
        e.business_id AS target_id, e.name AS target_name, e.address AS target_addr,
        e.latitude AS target_lat, e.longitude AS target_lon,
        'downstream' AS direction
      FROM GRAPH_TABLE (
        `{PROJECT_ID}.{DATASET}.LocalEconomy`
        MATCH (seed:Business)-[:Supplies]->{{1,2}}(exposed:Business)
        WHERE (LOWER(seed.name) = LOWER(@biz_name) OR LOWER(seed.name) LIKE CONCAT('%', LOWER(@biz_name), '%'))
        AND seed.business_id != exposed.business_id
        COLUMNS (seed.business_id AS s_id, exposed.business_id AS e_id)
      ) g
      JOIN `{PROJECT_ID}.{DATASET}.businesses` s ON s.business_id = g.s_id
      JOIN `{PROJECT_ID}.{DATASET}.businesses` e ON e.business_id = g.e_id
      LIMIT 15
    ),
    upstream AS (
      SELECT DISTINCT
        s.business_id AS seed_id, s.name AS seed_name, s.latitude AS seed_lat, s.longitude AS seed_lon,
        u.business_id AS target_id, u.name AS target_name, u.address AS target_addr,
        u.latitude AS target_lat, u.longitude AS target_lon,
        'upstream' AS direction
      FROM GRAPH_TABLE (
        `{PROJECT_ID}.{DATASET}.LocalEconomy`
        MATCH (sup:Business)-[:Supplies]->{{1,2}}(seed:Business)
        WHERE (LOWER(seed.name) = LOWER(@biz_name) OR LOWER(seed.name) LIKE CONCAT('%', LOWER(@biz_name), '%'))
        AND seed.business_id != sup.business_id
        COLUMNS (seed.business_id AS s_id, sup.business_id AS u_id)
      ) g
      JOIN `{PROJECT_ID}.{DATASET}.businesses` s ON s.business_id = g.s_id
      JOIN `{PROJECT_ID}.{DATASET}.businesses` u ON u.business_id = g.u_id
      LIMIT 15
    )
    SELECT * FROM downstream
    UNION ALL
    SELECT * FROM upstream
    """
    job_config = bigquery.QueryJobConfig(
        query_parameters=[bigquery.ScalarQueryParameter("biz_name", "STRING", biz_name)]
    )
    rows = [dict(r) for r in bq_client.query(sql, job_config=job_config).result()]
    return {"business_name": biz_name, "edges": rows}


@app.post("/api/chat")
async def proxy_chat(req: ChatReq):
    base = "https://micro-grant-agent-520767609050.us-central1.run.app"
    async with httpx.AsyncClient(timeout=60.0) as client:
        # Ensure session exists (ADK requirement)
        await client.post(
            f"{base}/apps/agent/users/officer-1/sessions/session-1",
            json={},
        )
        payload = {
            "appName": "agent",
            "userId": "officer-1",
            "sessionId": "session-1",
            "newMessage": {"role": "user", "parts": [{"text": req.message}]},
        }
        r = await client.post(f"{base}/run", json=payload)
        return JSONResponse(status_code=r.status_code, content=r.json())
