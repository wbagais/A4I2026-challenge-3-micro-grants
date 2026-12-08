-- Charge-off probability per business
-- Needs: 03, businesses

CREATE OR REPLACE TABLE a4i_econ.business_risk AS
SELECT business_id, name,
  (SELECT prob FROM UNNEST(predicted_charged_off_probs) WHERE label = 1) AS chargeoff_prob
FROM ML.PREDICT(MODEL a4i_econ.chargeoff_model,
  (SELECT business_id, name, SUBSTR(CAST(naics4 AS STRING), 1, 2) AS sector
   FROM a4i_econ.businesses));
