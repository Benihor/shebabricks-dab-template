-- Run once as the catalog owner (workspace admin), not as db_deployer.
--
-- Evidence: SHOW GRANTS ON SCHEMA sheba_sandbox_dev.bronze shows
--   account users | ALL PRIVILEGES | CATALOG | sheba_sandbox_dev
-- Schema/table REVOKEs cannot remove catalog-inherited privileges.
--
-- This script does NOT grant account/workspace-wide powers to the SP.
-- It only preserves USE CATALOG for required principals on this sandbox
-- catalog, then revokes the Default Storage `account users` catalog grant.
--
-- After success: re-run verify_grants.sql (Result 5 / catalog findings empty).

-- 1. Preserve required principals BEFORE stripping the open grant.
GRANT USE CATALOG ON CATALOG `sheba_sandbox_dev` TO `data_engineers`;
GRANT USE CATALOG ON CATALOG `sheba_sandbox_dev` TO `data_analysts`;
GRANT USE CATALOG ON CATALOG `sheba_sandbox_dev` TO `db_deployer`;

-- 2. Remove the inherited source of bronze/silver ALL PRIVILEGES.
REVOKE ALL PRIVILEGES ON CATALOG `sheba_sandbox_dev` FROM `account users`;

-- 3. Defense in depth if any direct child grants remain.
REVOKE ALL PRIVILEGES ON SCHEMA `sheba_sandbox_dev`.`bronze` FROM `account users`;
REVOKE ALL PRIVILEGES ON SCHEMA `sheba_sandbox_dev`.`silver` FROM `account users`;
REVOKE ALL PRIVILEGES ON TABLE `sheba_sandbox_dev`.`bronze`.`sample_visits`
  FROM `account users`;
REVOKE ALL PRIVILEGES ON TABLE `sheba_sandbox_dev`.`silver`.`sample_visits_clean`
  FROM `account users`;
