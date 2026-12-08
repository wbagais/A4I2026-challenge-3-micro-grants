-- Bank and loan tables, then the LocalEconomy property graph
-- Needs: businesses, employer_blocks, supplies, draws_footfall_from, borrowed_from
-- Same SQL as scripts/create_local_economy_graph.sql. The agent needs the Bank and BorrowedFrom labels.

-- 1. Bank nodes
CREATE OR REPLACE TABLE `a4i_econ.banks` AS
SELECT DISTINCT bank_name
FROM `a4i_econ.borrowed_from`;

-- 2. Deduplicated SBA loan edges (aggregates multiple loans from the same
--    business & bank so (business_id, bank_name) is a unique edge key).
CREATE OR REPLACE TABLE `a4i_econ.borrowed_from_agg` AS
SELECT
  business_id,
  bank_name,
  COUNT(*) AS loan_count,
  ROUND(SUM(gross_approval), 0) AS total_approved,
  LOGICAL_OR(charged_off) AS any_charged_off,
  STRING_AGG(DISTINCT loan_status, ', ') AS loan_statuses
FROM `a4i_econ.borrowed_from`
GROUP BY business_id, bank_name;

-- 3. LocalEconomy Property Graph
CREATE OR REPLACE PROPERTY GRAPH a4i_econ.LocalEconomy
  NODE TABLES (
    a4i_econ.businesses
      KEY (business_id)
      LABEL Business PROPERTIES (business_id, name, naics4, zip, latitude, longitude),
    a4i_econ.employer_blocks
      KEY (block_id)
      LABEL Employer PROPERTIES (block_id, jobs),
    a4i_econ.banks
      KEY (bank_name)
      LABEL Bank PROPERTIES (bank_name)
  )
  EDGE TABLES (
    a4i_econ.supplies
      KEY (edge_id)
      SOURCE KEY (supplier_id) REFERENCES businesses (business_id)
      DESTINATION KEY (buyer_id) REFERENCES businesses (business_id)
      LABEL Supplies PROPERTIES (intensity, metres),
    a4i_econ.draws_footfall_from
      KEY (edge_id)
      SOURCE KEY (block_id) REFERENCES employer_blocks (block_id)
      DESTINATION KEY (business_id) REFERENCES businesses (business_id)
      LABEL DrawsFootfall PROPERTIES (worker_share, metres),
    a4i_econ.borrowed_from_agg
      KEY (business_id, bank_name)
      SOURCE KEY (business_id) REFERENCES businesses (business_id)
      DESTINATION KEY (bank_name) REFERENCES banks (bank_name)
      LABEL BorrowedFrom PROPERTIES (loan_count, total_approved, any_charged_off, loan_statuses)
  );
