-- Check loan outcomes, then build sba_training
-- Needs: sba_raw (loaded from the notebook)

SELECT LoanStatus, COUNT(*) AS n, COUNTIF(ChargeOffDate IS NOT NULL) AS has_chargeoff_date
FROM a4i_econ.sba_raw
GROUP BY LoanStatus
ORDER BY n DESC;

CREATE OR REPLACE TABLE a4i_econ.sba_training AS
SELECT
  SUBSTR(NaicsCode, 1, 2) AS sector,
  IF(TRIM(LoanStatus) = 'CHGOFF', 1, 0) AS charged_off
FROM a4i_econ.sba_raw
WHERE TRIM(UPPER(BorrState)) = 'CA'
  AND TRIM(LoanStatus) IN ('P I F', 'CHGOFF')
  AND NaicsCode IS NOT NULL;
