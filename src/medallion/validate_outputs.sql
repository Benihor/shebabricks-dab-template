-- Set the Databricks SQL query parameter catalog_name before running.
-- Each assertion returns zero rows when the acceptance condition is satisfied.

SELECT 'bronze_count' AS failed_check, count(*) AS actual, 60 AS expected
FROM IDENTIFIER(:catalog_name || '.bronze.sample_visits')
HAVING count(*) <> 60;

SELECT 'silver_count' AS failed_check, count(*) AS actual, 55 AS expected
FROM IDENTIFIER(:catalog_name || '.silver.sample_visits_clean')
HAVING count(*) <> 55;

SELECT 'gold_visit_sum' AS failed_check, coalesce(sum(visit_count), 0) AS actual, 55 AS expected
FROM IDENTIFIER(:catalog_name || '.gold.daily_visit_counts')
HAVING coalesce(sum(visit_count), 0) <> 55;

SELECT
  'gold_null_domain_or_cost_center' AS failed_check,
  count(*) AS actual,
  0 AS expected
FROM IDENTIFIER(:catalog_name || '.gold.daily_visit_counts')
WHERE domain IS NULL OR cost_center IS NULL
HAVING count(*) <> 0;

SELECT run_id, count(*) AS telemetry_rows
FROM IDENTIFIER(:catalog_name || '.gold.finops_telemetry')
GROUP BY run_id
HAVING count(*) <> 1;
