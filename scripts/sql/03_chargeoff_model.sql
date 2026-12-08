-- Logistic regression chargeoff_model
-- Needs: 02

CREATE OR REPLACE MODEL a4i_econ.chargeoff_model
OPTIONS (model_type = 'LOGISTIC_REG', input_label_cols = ['charged_off']) AS
SELECT sector, charged_off FROM a4i_econ.sba_training;
