# shebabricks-dab-template

A small Databricks Declarative Automation Bundle (DAB) that provisions an
environment-specific Unity Catalog medallion layout, deploys a serial serverless
job, records per-run telemetry, and manages an AI/BI dashboard.

## Important feasibility notes

This repository does not hide two conflicts between the assignment and the
current platform:

1. Databricks Free Edition does not provide the account console, account-level
   APIs, SCIM, or service-principal OAuth M2M. Therefore the required dedicated
   deployment service principal and account-SCIM bootstrap cannot run in a
   fresh Free Edition account. The code is complete for an account that supports
   those features, but Free Edition cannot meet that requirement. Do not create
   workspace-local groups as a substitute.
2. The supplied CSV has 60 rows, two null patient IDs, and one invalid date, but
   its final two records are not byte-for-byte duplicates. `V059` and `V060`
   repeat all six non-ID fields from `V013` and `V027` respectively. Strict
   `visit_id` deduplication produces 57 rows. To satisfy the required 55-row
   acceptance count without altering the source, silver defines a duplicate by
   all source fields except `visit_id` and retains the lowest ID.

No deployment, run, dashboard import, SCIM call, or Free Edition behavior is
claimed as verified by this repository.

## Architecture

```text
bundled CSV (/Workspace/...)
  -> bronze.sample_visits          60 raw rows + audit columns
  -> silver.sample_visits_clean    55 valid, deduplicated rows
  -> gold.daily_visit_counts       analyst aggregate; counts sum to 55
  -> gold.finops_telemetry         one MERGE-upserted row per job run

system.billing.usage
  -> bundle-managed AI/BI dashboard
```

The four job tasks run strictly in sequence on serverless environment version 2.
`max_concurrent_runs: 1` prevents overlapping runs and stays below the Free
Edition limit of five concurrent job tasks. There are no classic clusters,
cluster policies, external data downloads, or job-time outbound calls.

The bundle syncs `src/data/sample_visits.csv` to
`${workspace.file_path}/src/data/sample_visits.csv`. The bronze task reads the
absolute workspace file through its `file:/Workspace/...` path; relative paths
are intentionally avoided. This path still requires an account deployment/run
to verify.

## Deployment prerequisites

### Account with SCIM and service principals

Create one dedicated deployment service principal in the Databricks account UI,
generate an OAuth secret, and assign it to the target workspace. This principal
needs:

- **Account admin** to call the account Groups SCIM API. Databricks does not
  currently expose a narrower account role for account-level group creation.
- Workspace access plus write/manage permission on
  `/Workspace/Shared/.bundle/shebabricks-dab-template`.
- `CREATE CATALOG` on the metastore (and ownership/management of the two
  bundle-created catalogs), plus permission to grant the reviewed privileges.
- Permission to create/run jobs and dashboards, and `CAN USE` on the existing
  SQL warehouse.
- Access to `system.billing.usage` if it must validate dashboard queries.

Account admin is powerful and is not least privilege in the general sense; it is
the minimum documented role for this particular account SCIM operation. See
`SECURITY.md`.

Record these **non-secret** values:

- `DATABRICKS_ACCOUNT_ID`: account console URL/account details.
- `DATABRICKS_ACCOUNT_HOST`: cloud account host, such as
  `https://accounts.cloud.databricks.com`.
- `DATABRICKS_HOST`: workspace URL, from the browser workspace address.
- `DATABRICKS_WAREHOUSE_ID`: the 2X-Small SQL warehouse ID from its URL or
  connection details.
- `DATABRICKS_CLIENT_ID`: service-principal application/client ID.

Keep `DATABRICKS_CLIENT_SECRET` only in an environment variable or GitHub
Actions secret. Never put it in a profile committed to this repository.

### Free Edition fallback

Official Free Edition limitations currently remove the account API, SCIM,
account console, and service-principal M2M needed above. If the bootstrap fails,
retain the exact HTTP error in assignment evidence and manually create
**account-level** `data_engineers` and `data_analysts` groups in the account UI
only if that UI is available. Free Edition has no supported account UI for this
fallback, and workspace-local groups are explicitly not an acceptable
replacement. Consequently a strict fresh-Free-Edition deployment is blocked,
not silently downgraded.

## Local commands

Install Databricks CLI **0.295.0**. CLI 0.287 introduced catalog resources, but
the required `bundle.engine: direct` key was added in 0.295.

Set credentials in your shell without echoing them:

```bash
export DATABRICKS_ACCOUNT_HOST="https://accounts.cloud.databricks.com"
export DATABRICKS_ACCOUNT_ID="<account-id>"
export DATABRICKS_HOST="https://<workspace-host>"
export DATABRICKS_CLIENT_ID="<service-principal-client-id>"
export DATABRICKS_CLIENT_SECRET="<secret>"
export DATABRICKS_WAREHOUSE_ID="<warehouse-id>"
```

Then run:

```bash
python src/governance/ensure_account_groups.py
databricks bundle validate -t dev --var "warehouse_id=$DATABRICKS_WAREHOUSE_ID"
databricks bundle deploy -t dev --var "warehouse_id=$DATABRICKS_WAREHOUSE_ID"
databricks bundle run medallion_job -t dev --var "warehouse_id=$DATABRICKS_WAREHOUSE_ID"
```

Production is deployment-only:

```bash
databricks bundle validate -t prod --var "warehouse_id=$DATABRICKS_WAREHOUSE_ID"
databricks bundle deploy -t prod --var "warehouse_id=$DATABRICKS_WAREHOUSE_ID"
```

Do not run the production job merely to test deployment.

## Governance model

The bundle creates `sheba_sandbox_dev` or `sheba_sandbox_prod`, each with
`bronze`, `silver`, and `gold`.

- `data_engineers` receives `USE CATALOG`, `USE SCHEMA`, and `CREATE TABLE` on
  all schemas. Table-level `SELECT` and `MODIFY` are granted by reviewed pipeline
  code after table creation. In production these write privileges exist only so
  the group can operate/recover the deployment-managed pipeline; broad catalog
  ownership and unrelated administrative privileges are not granted.
- `data_analysts` receives `USE CATALOG`, `USE SCHEMA` on gold, and `SELECT` on
  gold tables only. It receives no bronze/silver schema or table access.
- The SCIM bootstrap creates identities only. It contains no grants or
  permissions endpoint.

Run `src/governance/verify_grants.sql` in the SQL editor with parameters
`catalog_name`, `engineer_group`, and `analyst_group`. Inspect the complete
evidence result. The analyst non-gold, missing-grant, and excess-grant result
sets must all be empty. Review every broad-principal row against account group
membership, because SQL information schema cannot expand nested SCIM groups.

Catalogs, schemas, and tables receive plain Unity Catalog tags for `env`,
`domain`, `cost_center`, and `data_classification`. Runtime-created table tags
are applied with repeatable `ALTER ... SET TAGS` statements.

## Idempotency and validation

Bronze, silver, and daily gold use full Delta overwrite operations, so reruns do
not append duplicates and preserve the required counts. The ingestion timestamp
is intentionally refreshed on each real ingestion. Silver safely parses dates with
`try_to_timestamp`, removes null patient IDs, and uses a deterministic window
order for the supplied near-duplicates. Telemetry uses `MERGE` keyed by
`run_id`.

The gold task fails unless bronze has 60 rows, silver has 55, gold counts sum to
55, and gold domain/cost center values are non-null. For independent review,
run `src/medallion/validate_outputs.sql` with the `catalog_name` query parameter.

`simulated_dbu_cost` is **not actual billing or an invoice**. It is a teaching
estimate:

```text
job duration in hours * 0.5 simulated DBU/hour
```

Duration comes from Databricks' `job.start_time` dynamic value and task wall
clock; `rows_processed` is the actual silver table count.

## Dashboard and billing

Open **Dashboards** and select `Sheba FinOps - dev` or `- prod`. The bundle
source is `src/dashboard/finops.lvdash.json` and must be tested by deployment
because Databricks publishes export examples rather than a standalone JSON
Schema for every dashboard serialization version.

The dashboard queries real `system.billing.usage`; it never inserts fake billing
data. `usage_quantity` with `usage_unit = 'DBU'` is aggregated by date and SKU.
`custom_tags` is a SQL `MAP`, accessed as `custom_tags['env']`,
`custom_tags['domain']`, and `custom_tags['cost_center']`. Billing records can
arrive hours after usage.

The job resource has `env`, `domain`, and `cost_center` job tags. Classic job
tags propagate to billing records, but current serverless Databricks tagging is
controlled by serverless usage policies. Free Edition does not expose the
account-level policy setup needed to guarantee those keys in `custom_tags`, so
the dashboard labels missing keys as `untagged`. On a paid account, configure a
serverless usage policy with the same three tags and assign it to the job;
policy creation is deliberately not fabricated here as a Free Edition feature.

At enterprise scale, `system.billing.usage` supports Databricks chargeback by
SKU/workload/tag. These tags can align with AWS cost-allocation dimensions, but
Databricks usage rows are not AWS CUR line items and the simulated per-run value
is not a cloud invoice.

## GitHub Actions

Create GitHub environment secrets for both `dev` and `prod`:

- `DATABRICKS_CLIENT_ID`
- `DATABRICKS_CLIENT_SECRET`

Create repository/environment variables:

- `DATABRICKS_HOST`
- `DATABRICKS_ACCOUNT_HOST`
- `DATABRICKS_ACCOUNT_ID`
- `DATABRICKS_WAREHOUSE_ID`

All pull requests, including forks, run Python/CSV/YAML/JSON checks and invoke
`databricks bundle validate -t dev` without credentials. The workflow accepts
only the expected “cannot configure default credentials” account boundary after
the CLI has loaded the bundle schema; any other validation failure fails CI.
No pull-request job receives the deployment secret. Pushes to `main` bootstrap
groups, deploy dev, and run the job. `workflow_dispatch` from `main` bootstraps
groups and deploys prod without running the job. Prod never deploys
automatically.
