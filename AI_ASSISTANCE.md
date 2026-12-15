# AI Assistance Disclosure

## What I built myself

I created the Databricks workspace and the deployment service principal
(`db_deployer`), configured GitHub secrets and variables with the guidance I was
given, and ran the SQL grants plus `verify_grants.sql` checks myself. I also
created and reviewed the FinOps dashboard charts, and I triggered several CI/CD
runs to get deploy and the medallion job green. Design choices that stayed mine
include Free Edition limits (skip account SCIM, manual account groups), keeping
the CSV as-is, and least-privilege grants for `data_engineers` /
`data_analysts`.

## What Genie Code generated (and what I changed after)

I did **not** use Genie Code. I used Cursor as a coauthor while generating parts
of the bundle, pipeline, CI/CD workflow, and documentation. I relied on AI
guidance to troubleshoot deployment failures and Unity Catalog permission
issues, then applied the fixes myself (including catalog-level grants/revokes
and re-running CI). I reviewed generated code before accepting it and kept
secrets out of the repository.

## What was hardest to understand

Inherited Unity Catalog permissions. `SHOW GRANTS` on bronze/silver looked like
local `account users` ALL PRIVILEGES, but the real grant was on the catalog and
schemas/tables inherited it. Schema-level revokes could not clear that, so I
had to fix access at the catalog level and give the service principal explicit
sandbox permissions afterward.

## Three things I learned about Databricks

1. Catalog privileges can be inherited by schemas and tables, so a catalog-level
   `account users` grant can show up as broad access on bronze/silver even when
   the bundle never granted it there.
2. A deployment service principal needs explicit permissions on the sandbox
   catalog (for example `USE CATALOG`, `CREATE SCHEMA`, `APPLY TAG`); it cannot
   rely on open Default Storage `account users` access after that grant is
   revoked.
3. Simulated per-run telemetry in `gold.finops_telemetry` is not the same as
   `system.billing.usage`: billing reflects real SKU/DBU (often without useful
   custom tags on Free Edition serverless), while telemetry is what the job
   records for FinOps attribution in the dashboard.
