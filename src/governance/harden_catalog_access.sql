-- Run once as the catalog owner (workspace admin). Scoped to sheba_sandbox_dev only.
--
-- Evidence: SHOW GRANTS ON SCHEMA ... reports
--   account users | ALL PRIVILEGES | CATALOG | sheba_sandbox_dev
-- Schema/table REVOKEs cannot clear catalog inheritance. CI does not attempt this
-- catalog REVOKE (db_deployer lacks MANAGE).
--
-- UC grants to the deployment SP must use its Application ID (UUID), not the
-- display name `db_deployer`. Placeholder below is filled from DATABRICKS_CLIENT_ID
-- (same value as Settings → Service principals → db_deployer → Application ID).

-- Deployer Application ID (OAuth client id):
-- <<DEPLOYER_APPLICATION_ID>>

-- 1. Preserve reviewed group access before stripping Default Storage openness.
GRANT USE CATALOG ON CATALOG `sheba_sandbox_dev` TO `data_engineers`;
GRANT USE CATALOG ON CATALOG `sheba_sandbox_dev` TO `data_analysts`;

-- 2. Preserve deployment permissions for db_deployer (Application ID) on this catalog only.
GRANT USE CATALOG ON CATALOG `sheba_sandbox_dev` TO `<<DEPLOYER_APPLICATION_ID>>`;
GRANT CREATE SCHEMA ON CATALOG `sheba_sandbox_dev` TO `<<DEPLOYER_APPLICATION_ID>>`;
GRANT USE SCHEMA, CREATE TABLE ON SCHEMA `sheba_sandbox_dev`.`bronze`
  TO `<<DEPLOYER_APPLICATION_ID>>`;
GRANT USE SCHEMA, CREATE TABLE ON SCHEMA `sheba_sandbox_dev`.`silver`
  TO `<<DEPLOYER_APPLICATION_ID>>`;
GRANT USE SCHEMA, CREATE TABLE ON SCHEMA `sheba_sandbox_dev`.`gold`
  TO `<<DEPLOYER_APPLICATION_ID>>`;

-- 3. Remove the catalog grant that bronze/silver inherit.
REVOKE ALL PRIVILEGES ON CATALOG `sheba_sandbox_dev` FROM `account users`;

-- 4. Defense in depth for any direct child grants.
REVOKE ALL PRIVILEGES ON SCHEMA `sheba_sandbox_dev`.`bronze` FROM `account users`;
REVOKE ALL PRIVILEGES ON SCHEMA `sheba_sandbox_dev`.`silver` FROM `account users`;
REVOKE ALL PRIVILEGES ON TABLE `sheba_sandbox_dev`.`bronze`.`sample_visits`
  FROM `account users`;
REVOKE ALL PRIVILEGES ON TABLE `sheba_sandbox_dev`.`silver`.`sample_visits_clean`
  FROM `account users`;
