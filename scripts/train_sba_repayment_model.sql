-- Trains a BigQuery ML logistic regression model on historical SBA 7(a) loans
-- (Paid in Full vs. Charged Off) to predict write-off vs. repayment probability
-- for similar businesses in the corridor.

CREATE OR REPLACE MODEL `a4i_econ.sba_repayment_model`
OPTIONS(
  model_type = 'LOGISTIC_REG',
  input_label_cols = ['is_write_off'],
  auto_class_weights = TRUE
) AS
SELECT
  COALESCE(SUBSTR(CAST(NAICSCode AS STRING), 1, 4), '0000') AS naics4,
  SAFE_CAST(GrossApproval AS FLOAT64) AS gross_approval,
  COALESCE(SAFE_CAST(TermInMonths AS FLOAT64), 0.0) AS term_months,
  COALESCE(SAFE_CAST(JobsSupported AS FLOAT64), 0.0) AS jobs_supported,
  COALESCE(SAFE_CAST(InitialInterestRate AS FLOAT64), 0.0) AS interest_rate,
  COALESCE(CAST(BusinessType AS STRING), 'UNKNOWN') AS business_type,
  (REGEXP_REPLACE(LoanStatus, r'\s+', '') = 'CHGOFF') AS is_write_off
FROM `a4i_econ.sba_raw`
WHERE REGEXP_REPLACE(LoanStatus, r'\s+', '') IN ('PIF', 'CHGOFF')
  AND SAFE_CAST(GrossApproval AS FLOAT64) > 0;

-- Evaluate model performance (ROC AUC, precision, recall)
SELECT *
FROM ML.EVALUATE(MODEL `a4i_econ.sba_repayment_model`);

-- Example prediction for a $15,000 micro-loan/grant to a NAICS 7225 restaurant
SELECT
  predicted_is_write_off,
  ROUND(p.prob, 4) AS write_off_probability,
  ROUND(1 - p.prob, 4) AS paid_in_full_probability
FROM ML.PREDICT(
  MODEL `a4i_econ.sba_repayment_model`,
  (
    SELECT
      '7225' AS naics4,
      15000.0 AS gross_approval,
      36.0 AS term_months,
      8.0 AS jobs_supported,
      8.5 AS interest_rate,
      'CORPORATION' AS business_type
  )
),
UNNEST(predicted_is_write_off_probs) AS p
WHERE p.label = TRUE;
