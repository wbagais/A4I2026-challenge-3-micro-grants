-- Census tract per business
-- Needs: businesses

CREATE OR REPLACE TABLE a4i_econ.business_tracts AS
SELECT b.business_id, t.geo_id
FROM a4i_econ.businesses b
JOIN `bigquery-public-data.geo_census_tracts.census_tracts_california` t
  ON ST_CONTAINS(t.tract_geom, ST_GEOGPOINT(b.longitude, b.latitude));
