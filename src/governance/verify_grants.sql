-- Databricks SQL query parameters:
--   catalog_name, engineer_group (default data_engineers),
--   analyst_group (default data_analysts)
-- Run every result set. Rows in the final two result sets require investigation.

-- 1. Complete effective grant evidence for the two managed principals.
SELECT 'CATALOG' AS object_type, catalog_name AS object_name, grantee, privilege_type
FROM system.information_schema.catalog_privileges
WHERE catalog_name = :catalog_name
  AND grantee IN (:engineer_group, :analyst_group)
UNION ALL
SELECT 'SCHEMA', concat(catalog_name, '.', schema_name), grantee, privilege_type
FROM system.information_schema.schema_privileges
WHERE catalog_name = :catalog_name
  AND grantee IN (:engineer_group, :analyst_group)
UNION ALL
SELECT 'TABLE', concat(table_catalog, '.', table_schema, '.', table_name), grantee, privilege_type
FROM system.information_schema.table_privileges
WHERE table_catalog = :catalog_name
  AND grantee IN (:engineer_group, :analyst_group)
ORDER BY object_type, object_name, grantee, privilege_type;

-- 2. Must return zero rows: any analyst access to bronze or silver is a violation.
SELECT
  'ANALYST_NON_GOLD_ACCESS' AS finding,
  concat(table_catalog, '.', table_schema, '.', table_name) AS object_name,
  grantee,
  privilege_type
FROM system.information_schema.table_privileges
WHERE table_catalog = :catalog_name
  AND table_schema IN ('bronze', 'silver')
  AND grantee = :analyst_group
UNION ALL
SELECT
  'ANALYST_NON_GOLD_ACCESS',
  concat(catalog_name, '.', schema_name),
  grantee,
  privilege_type
FROM system.information_schema.schema_privileges
WHERE catalog_name = :catalog_name
  AND schema_name IN ('bronze', 'silver')
  AND grantee = :analyst_group;

-- 3. Missing expected table grants. This must return zero rows after a successful job run.
WITH expected(grantee, table_schema, table_name, privilege_type) AS (
  SELECT :engineer_group, 'bronze', 'sample_visits', 'SELECT'
  UNION ALL SELECT :engineer_group, 'bronze', 'sample_visits', 'MODIFY'
  UNION ALL SELECT :engineer_group, 'silver', 'sample_visits_clean', 'SELECT'
  UNION ALL SELECT :engineer_group, 'silver', 'sample_visits_clean', 'MODIFY'
  UNION ALL SELECT :engineer_group, 'gold', 'daily_visit_counts', 'SELECT'
  UNION ALL SELECT :engineer_group, 'gold', 'daily_visit_counts', 'MODIFY'
  UNION ALL SELECT :engineer_group, 'gold', 'finops_telemetry', 'SELECT'
  UNION ALL SELECT :engineer_group, 'gold', 'finops_telemetry', 'MODIFY'
  UNION ALL SELECT :analyst_group, 'gold', 'daily_visit_counts', 'SELECT'
  UNION ALL SELECT :analyst_group, 'gold', 'finops_telemetry', 'SELECT'
),
actual AS (
  SELECT grantee, table_schema, table_name, privilege_type
  FROM system.information_schema.table_privileges
  WHERE table_catalog = :catalog_name
)
SELECT
  'MISSING_EXPECTED_GRANT' AS finding,
  concat(:catalog_name, '.', expected.table_schema, '.', expected.table_name) AS object_name,
  expected.grantee,
  expected.privilege_type
FROM expected
LEFT ANTI JOIN actual USING (grantee, table_schema, table_name, privilege_type)
ORDER BY object_name, grantee, privilege_type;

-- 4. Unexpected table grants for either managed principal. This must return zero rows.
WITH expected(grantee, table_schema, table_name, privilege_type) AS (
  SELECT :engineer_group, 'bronze', 'sample_visits', 'SELECT'
  UNION ALL SELECT :engineer_group, 'bronze', 'sample_visits', 'MODIFY'
  UNION ALL SELECT :engineer_group, 'silver', 'sample_visits_clean', 'SELECT'
  UNION ALL SELECT :engineer_group, 'silver', 'sample_visits_clean', 'MODIFY'
  UNION ALL SELECT :engineer_group, 'gold', 'daily_visit_counts', 'SELECT'
  UNION ALL SELECT :engineer_group, 'gold', 'daily_visit_counts', 'MODIFY'
  UNION ALL SELECT :engineer_group, 'gold', 'finops_telemetry', 'SELECT'
  UNION ALL SELECT :engineer_group, 'gold', 'finops_telemetry', 'MODIFY'
  UNION ALL SELECT :analyst_group, 'gold', 'daily_visit_counts', 'SELECT'
  UNION ALL SELECT :analyst_group, 'gold', 'finops_telemetry', 'SELECT'
),
actual AS (
  SELECT grantee, table_schema, table_name, privilege_type
  FROM system.information_schema.table_privileges
  WHERE table_catalog = :catalog_name
    AND grantee IN (:engineer_group, :analyst_group)
)
SELECT
  'UNEXPECTED_TABLE_GRANT' AS finding,
  concat(:catalog_name, '.', actual.table_schema, '.', actual.table_name) AS object_name,
  actual.grantee,
  actual.privilege_type
FROM actual
LEFT ANTI JOIN expected USING (grantee, table_schema, table_name, privilege_type)
ORDER BY object_name, grantee, privilege_type;

-- 5. Broad-principal evidence. Review every row for groups inherited by analysts
-- (for example, "account users"); information_schema cannot expand nested SCIM membership.
SELECT
  'REVIEW_NON_GOLD_PRINCIPAL' AS finding,
  concat(table_catalog, '.', table_schema, '.', table_name) AS object_name,
  grantee,
  privilege_type
FROM system.information_schema.table_privileges
WHERE table_catalog = :catalog_name
  AND table_schema IN ('bronze', 'silver')
  AND grantee <> :engineer_group
UNION ALL
SELECT
  'REVIEW_NON_GOLD_PRINCIPAL',
  concat(catalog_name, '.', schema_name),
  grantee,
  privilege_type
FROM system.information_schema.schema_privileges
WHERE catalog_name = :catalog_name
  AND schema_name IN ('bronze', 'silver')
  AND grantee <> :engineer_group
ORDER BY object_name, grantee, privilege_type;
