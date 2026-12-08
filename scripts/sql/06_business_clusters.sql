-- K-means model and cluster per business
-- Needs: 05

CREATE OR REPLACE MODEL a4i_econ.business_cluster_model
OPTIONS (model_type = 'KMEANS', num_clusters = 4, standardize_features = TRUE) AS
SELECT * EXCEPT (business_id) FROM a4i_econ.graph_features;

CREATE OR REPLACE TABLE a4i_econ.business_clusters AS
SELECT business_id, CENTROID_ID AS cluster_id
FROM ML.PREDICT(MODEL a4i_econ.business_cluster_model, TABLE a4i_econ.graph_features);
