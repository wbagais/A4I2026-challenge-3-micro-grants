-- Scorecard view and row check
-- Needs: 04, 05, 06, 07, 08, tract_demographics

CREATE OR REPLACE VIEW a4i_econ.business_scorecard (
  business_id OPTIONS (description = 'Unique business ID'),
  name OPTIONS (description = 'Business name'),
  naics4 OPTIONS (description = '4-digit NAICS industry code'),
  direct_buyers OPTIONS (description = 'MODELED. Businesses buying directly from this one'),
  reach_2hop OPTIONS (description = 'MODELED. Businesses exposed within 2 supply hops'),
  rank_score OPTIONS (description = 'PageRank; all businesses add up to 1. About 0.003 is average. Not a measure of need'),
  cluster_id OPTIONS (description = 'K-means group by network position. A label, not an order'),
  chargeoff_prob OPTIONS (description = 'Sector-level SBA charge-off probability, not specific to this business'),
  same_industry_alternatives OPTIONS (description = 'Other corridor businesses with the same 4-digit industry code'),
  poverty_rate OPTIONS (description = 'Census tract poverty rate (0 to 1)'),
  no_vehicle_rate OPTIONS (description = 'Census tract share of households without a car (0 to 1)')
)
OPTIONS (description = 'One row per corridor business. Supply links are MODELED. Not a funding decision on its own.')
AS
SELECT b.business_id, b.name, b.naics4,
  f.direct_buyers, f.reach_2hop, r.score AS rank_score, c.cluster_id,
  p.chargeoff_prob,
  COUNT(*) OVER (PARTITION BY b.naics4) - 1 AS same_industry_alternatives,
  d.poverty_rate, d.no_vehicle_rate
FROM a4i_econ.businesses b
LEFT JOIN a4i_econ.graph_features f USING (business_id)
LEFT JOIN a4i_econ.business_rank r USING (business_id)
LEFT JOIN a4i_econ.business_clusters c USING (business_id)
LEFT JOIN a4i_econ.business_risk p USING (business_id)
LEFT JOIN a4i_econ.business_tracts t USING (business_id)
LEFT JOIN a4i_econ.tract_demographics d USING (geo_id);

SELECT COUNT(*) AS total_rows, COUNT(DISTINCT business_id) AS businesses
FROM a4i_econ.business_scorecard;
