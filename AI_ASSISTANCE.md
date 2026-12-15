# AI Assistance Disclosure

## What I built myself

I owned the assignment design choices and the final repository shape: Free Edition
constraints (no account SCIM, manual account groups via Add group to workspace,
workspace OAuth M2M for `db_deployer`), the medallion acceptance counts against
the unchanged CSV, least-privilege grants for `data_engineers` /
`data_analysts`, and the FinOps split between real `system.billing.usage` and
per-run `gold.finops_telemetry`. I set up the Databricks workspace pieces
(service principal, groups, catalog privileges, warehouse) and GitHub
variables/secrets, ran the green CI deploy/job, and will submit the dashboard
and `verify_grants.sql` screenshots.

## What Genie Code generated (and what I changed after)

Cursor/Genie drafted most of the DAB tree (`databricks.yml`, resources, pipeline,
CI, dashboard JSON, bootstrap scripts, README/SECURITY). I did not accept that
output blindly. After generation I (with the assistant in the loop) changed what
actually failed in my account: skip account SCIM on Free Edition, create catalogs
outside the broken Catalogs API path, fix Lakeview `queryLines` spacing so SQL
does not concatenate into `dbu_usageFROM`, stop using development-mode schema
prefixes that broke `bronze`/`silver`/`gold`, and replace the flat
`custom_tags → untagged` chart with telemetry-based tag attribution. I also
kept secrets out of git and insisted the docs stay honest about unverified
claims.

## What was hardest to understand

The gap between “job tags” and what shows up in `system.billing.usage.custom_tags`
on serverless. I expected classic tag propagation; Free Edition needs serverless
usage policies that the account UI does not offer, so billing stayed `untagged`
even when the job definition had the right tags. Mapping that to a truthful
dashboard (SKU chart from billing + attribution from `finops_telemetry`) took
the most debugging.

## Three things I learned about Databricks

1. Declarative Automation Bundles with `bundle.engine: direct` can manage UC
   schemas/jobs/dashboards as code, but Free Edition still forces workarounds
   (Default Storage catalogs, skipped account SCIM).
2. Unity Catalog grants are principal-name sensitive: missing account groups
   fail deploy with `PRINCIPAL_DOES_NOT_EXIST`, and the deployer needs enough
   privilege to apply grants.
3. FinOps on Databricks is two layers—lagged `system.billing.usage` for real
   DBU/SKU, plus your own per-run telemetry when tag attribution cannot be read
   from billing yet.
