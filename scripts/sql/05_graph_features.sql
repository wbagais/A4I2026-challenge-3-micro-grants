-- Network counts per business
-- Needs: 01, businesses, supplies, draws_footfall_from

CREATE OR REPLACE TABLE a4i_econ.graph_features AS
WITH reach AS (
  SELECT business_id, COUNT(DISTINCT reached) AS reach_2hop
  FROM GRAPH_TABLE(a4i_econ.LocalEconomy
    MATCH (s:Business)-[:Supplies]->{1,2}(t:Business)
    COLUMNS (s.business_id AS business_id, t.business_id AS reached))
  WHERE business_id != reached
  GROUP BY business_id),
buyers AS (SELECT supplier_id AS business_id, COUNT(*) AS direct_buyers FROM a4i_econ.supplies GROUP BY 1),
sellers AS (SELECT buyer_id AS business_id, COUNT(*) AS suppliers FROM a4i_econ.supplies GROUP BY 1),
foot AS (SELECT business_id, SUM(worker_share) AS footfall FROM a4i_econ.draws_footfall_from GROUP BY 1)
SELECT b.business_id,
  IFNULL(direct_buyers, 0) AS direct_buyers, IFNULL(reach_2hop, 0) AS reach_2hop,
  IFNULL(suppliers, 0) AS suppliers, IFNULL(footfall, 0) AS footfall
FROM a4i_econ.businesses b
LEFT JOIN reach USING (business_id) LEFT JOIN buyers USING (business_id)
LEFT JOIN sellers USING (business_id) LEFT JOIN foot USING (business_id);
