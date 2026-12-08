-- PageRank over supply links
-- Needs: businesses, supplies

DECLARE n INT64 DEFAULT (SELECT COUNT(*) FROM a4i_econ.businesses);

CREATE OR REPLACE TABLE a4i_econ.business_rank AS
SELECT business_id, 1 / n AS score FROM a4i_econ.businesses;

FOR step IN (SELECT * FROM UNNEST(GENERATE_ARRAY(1, 30))) DO
  CREATE OR REPLACE TABLE a4i_econ.business_rank AS
  WITH links AS (
    SELECT supplier_id, buyer_id,
      intensity / SUM(intensity) OVER (PARTITION BY buyer_id) AS share
    FROM a4i_econ.supplies),
  inflow AS (
    SELECT l.supplier_id AS business_id, SUM(r.score * l.share) AS received
    FROM links l JOIN a4i_econ.business_rank r ON r.business_id = l.buyer_id
    GROUP BY 1),
  unpassed AS (
    SELECT IFNULL(SUM(score), 0) AS total FROM a4i_econ.business_rank
    WHERE business_id NOT IN (SELECT buyer_id FROM a4i_econ.supplies))
  SELECT r.business_id,
    0.15 / n + 0.85 * (IFNULL(f.received, 0) + u.total / n) AS score
  FROM a4i_econ.business_rank r
  LEFT JOIN inflow f USING (business_id)
  CROSS JOIN unpassed u;
END FOR;
