-- SBA write-off model and the funding risk view
-- Needs: sba_raw (loaded from the notebook), 09

CREATE OR REPLACE MODEL a4i_econ.sba_repayment_model
OPTIONS (model_type = 'LOGISTIC_REG', input_label_cols = ['is_write_off']) AS
SELECT
  SUBSTR(CAST(NaicsCode AS STRING), 1, 4) AS naics4,
  SAFE_CAST(GrossApproval AS FLOAT64) AS gross_approval,
  SAFE_CAST(TermInMonths AS INT64) AS term_months,
  SAFE_CAST(JobsSupported AS INT64) AS jobs_supported,
  SAFE_CAST(InitialInterestRate AS FLOAT64) AS interest_rate,
  COALESCE(BusinessType, 'UNKNOWN') AS business_type,
  (TRIM(LoanStatus) = 'CHGOFF') AS is_write_off
FROM a4i_econ.sba_raw
WHERE TRIM(LoanStatus) IN ('P I F', 'CHGOFF')
  AND SAFE_CAST(GrossApproval AS FLOAT64) > 0;

-- Check this before using the scores: roc_auc near 0.5 means no better than chance.
SELECT * FROM ML.EVALUATE(MODEL a4i_econ.sba_repayment_model);

-- Every business gets the same loan scenario, so only industry changes the score.
CREATE OR REPLACE VIEW a4i_econ.business_funding_risk AS
WITH typical AS (
  SELECT
    APPROX_QUANTILES(SAFE_CAST(TermInMonths AS INT64), 2)[OFFSET(1)] AS term_months,
    APPROX_QUANTILES(SAFE_CAST(JobsSupported AS INT64), 2)[OFFSET(1)] AS jobs_supported,
    APPROX_QUANTILES(SAFE_CAST(InitialInterestRate AS FLOAT64), 2)[OFFSET(1)] AS interest_rate
  FROM a4i_econ.sba_raw
  WHERE TRIM(LoanStatus) IN ('P I F', 'CHGOFF'))
SELECT business_id, name, naics4,
  ROUND(100 * p.prob, 1) AS risk_pct,
  reach_2hop, rank_score, same_industry_alternatives, poverty_rate
FROM ML.PREDICT(MODEL a4i_econ.sba_repayment_model,
  (SELECT s.*, t.*, 15000.0 AS gross_approval, 'CORPORATION' AS business_type
   FROM a4i_econ.business_scorecard s CROSS JOIN typical t)),
  UNNEST(predicted_is_write_off_probs) AS p
WHERE p.label = TRUE;

ALTER VIEW a4i_econ.business_funding_risk SET OPTIONS (description =
  'Industry-based SBA write-off risk per corridor business, assuming a standard $15,000 loan. Not specific to the business and not a prediction of grant outcome.');

ALTER VIEW a4i_econ.business_funding_risk ALTER COLUMN business_id SET OPTIONS (description = 'Unique business ID');
ALTER VIEW a4i_econ.business_funding_risk ALTER COLUMN name SET OPTIONS (description = 'Business name');
ALTER VIEW a4i_econ.business_funding_risk ALTER COLUMN naics4 SET OPTIONS (description = '4-digit NAICS industry code');
ALTER VIEW a4i_econ.business_funding_risk ALTER COLUMN risk_pct SET OPTIONS (description = 'Predicted write-off chance in percent (0 to 100). Higher is riskier. 10 means about 10 in 100');
ALTER VIEW a4i_econ.business_funding_risk ALTER COLUMN reach_2hop SET OPTIONS (description = 'MODELED. Businesses exposed within 2 supply hops');
ALTER VIEW a4i_econ.business_funding_risk ALTER COLUMN rank_score SET OPTIONS (description = 'PageRank; about 0.003 is average. Higher means more depends on it');
ALTER VIEW a4i_econ.business_funding_risk ALTER COLUMN same_industry_alternatives SET OPTIONS (description = 'Other corridor businesses in the same 4-digit industry');
ALTER VIEW a4i_econ.business_funding_risk ALTER COLUMN poverty_rate SET OPTIONS (description = 'Census tract poverty rate (0 to 1)');
