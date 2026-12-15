# shebabricks-dab-template

A small Databricks Declarative Automation Bundle (DAB) that provisions an
environment-specific Unity Catalog medallion layout, deploys a serial serverless
job, records per-run telemetry, and manages an AI/BI dashboard.

## Important feasibility notes

This repository does not hide two conflicts between the assignment and the
current platform:

1. Databricks Free Edition has no account console, no account-level APIs, and
   no SCIM ([Free Edition limitations](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations)).
   Set `DATABRICKS_SKIP_ACCOUNT_SCIM=true` so CI skips account SCIM and does not
   require an account ID. Deploy auth uses workspace service principal
   `db_deployer` via OAuth M2M (`DATABRICKS_CLIENT_ID` /
   `DATABRICKS_CLIENT_SECRET` + `DATABRICKS_HOST`). Account groups
   `data_engineers` and `data_analysts` are created manually via the workspace
   **Add group to workspace** dialog (see Free Edition fallback). Workspace-local
   groups are not used.    Catalogs are created with `src/governance/ensure_catalogs.py` (UC API first,
   SQL fallback). If SQL warehouses fail with serverless disabled, enable
   **Serverless** under workspace SQL warehouse admin settings, or create
   `sheba_sandbox_dev` / `sheba_sandbox_prod` once in Catalog Explorer with
   **Use default storage**. After adding a payment method, confirm compute is
   allowed again. **Jobs** may still need workspace **Verify identity**
   (LinkedIn). Deploy, grants, and job success are **not** claimed unless
   verified in your workspace.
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
- Workspace access plus write/manage permission on the bundle root: for `dev`
  (`mode: development`) that is the deploying identity’s
  `~/.bundle/shebabricks-dab-template/dev`; for `prod` it is
  `/Workspace/Shared/.bundle/shebabricks-dab-template/prod`.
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

### Free Edition fallback (manual account groups + skipped SCIM)

Free Edition has **no account console, no account-level APIs, and no SCIM**. Do
**not** invent `DATABRICKS_ACCOUNT_ID` from a workspace URL `o=` parameter.

**Manual steps used for this take-home**

1. `DATABRICKS_HOST` — workspace URL.
2. Dedicated deployment service principal `db_deployer` with an OAuth secret —
   the assignment’s single documented manual precondition. Store
   `DATABRICKS_CLIENT_ID` and `DATABRICKS_CLIENT_SECRET` as GitHub environment
   secrets. CI authenticates to the **workspace** with these OAuth M2M values
   (not a personal access token, not account-host auth).
3. `DATABRICKS_WAREHOUSE_ID` — the 2X-Small SQL warehouse ID.
4. `DATABRICKS_SKIP_ACCOUNT_SCIM=true` — CI skips account SCIM and does not
   require account host/id.
5. **Manual account groups (assignment fallback when SCIM is unavailable):** in
   the workspace UI, use **Add group to workspace** and create
   `data_engineers` and `data_analysts`. That dialog states it creates a new
   group **in the account** and adds it to the workspace. These are account
   groups suitable for Unity Catalog grants, not workspace-local groups.
   Confirm in the groups list that Source is **Account** (not Workspace).

**Why this matches the assignment**

The assignment allows documenting SCIM failure/unavailability and creating the
two groups manually. On Free Edition, account SCIM cannot run; the workspace
**Add group to workspace** flow is the available UI path that still creates
account-level groups. This repository does **not** create or grant to
workspace-local groups ([Groups](https://docs.databricks.com/aws/en/admin/users-groups/groups)
— workspace-local groups cannot receive UC data access).

CI therefore:

- does **not** call SCIM when `DATABRICKS_SKIP_ACCOUNT_SCIM=true`;
- does **not** create groups in CI and does **not** switch to workspace-local
  groups;
- expects the manually created account groups named `data_engineers` and
  `data_analysts` to already exist;
- applies Unity Catalog grants in the bundle to those same principal names.
  **Deploy, grants, and job runs remain unverified until observed in the
  workspace.**

## Local commands

Install Databricks CLI **0.295.0**. CLI 0.287 introduced catalog resources, but
the required `bundle.engine: direct` key was added in 0.295.

### Free Edition local auth (workspace OAuth M2M)

```bash
export DATABRICKS_HOST="https://<workspace-host>"
export DATABRICKS_CLIENT_ID="<db_deployer-client-id>"
export DATABRICKS_CLIENT_SECRET="<db_deployer-oauth-secret>"
export DATABRICKS_WAREHOUSE_ID="<warehouse-id>"
# Do not set account host/id. Do not run ensure_account_groups.py.
```

### Account SCIM local auth (non–Free Edition)

Same workspace OAuth exports as above, plus:

```bash
export DATABRICKS_ACCOUNT_HOST="https://accounts.cloud.databricks.com"
export DATABRICKS_ACCOUNT_ID="<account-id>"
python src/governance/ensure_account_groups.py
```

Then run:

```bash
databricks bundle validate -t dev --var "warehouse_id=$DATABRICKS_WAREHOUSE_ID"
databricks bundle deploy -t dev --var "warehouse_id=$DATABRICKS_WAREHOUSE_ID"
databricks bundle run medallion_job -t dev --var "warehouse_id=$DATABRICKS_WAREHOUSE_ID"
```

Treat those commands as unverified until they succeed in your workspace.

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
- Default Storage often grants `account users` **ALL PRIVILEGES on the catalog**.
  Bronze/silver then inherit that grant (`SHOW GRANTS` Object Type = `CATALOG`).
  Schema/table `REVOKE`s cannot remove it. The bundle never grants `account users`;
  `ensure_catalogs.py` and the medallion job preserve `USE CATALOG` for
  `data_engineers`, `data_analysts`, and `db_deployer`, then
  `REVOKE ALL PRIVILEGES ON CATALOG ... FROM \`account users\``. If `db_deployer`
  lacks catalog `MANAGE`/`Owner`, run `src/governance/harden_catalog_access.sql`
  once as the catalog owner (catalog-scoped only; no account-wide SP elevation).

Run `src/governance/verify_grants.sql` with `catalog_name`, `engineer_group`,
and `analyst_group`. Results 2–4 and 7 must be empty. Result 5 must show no
`account users` catalog grants. Result 6 must be empty for bronze/silver (check
`inherited_from` — `CATALOG` means fix the catalog grant first).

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

The dashboard has two attribution paths:

1. **DBU by SKU over time** — real `system.billing.usage` rows
   (`usage_unit = 'DBU'`), never fabricated billing.
2. **Tag attribution** — `sheba_sandbox_dev.gold.finops_telemetry`, which stores
   the job’s `env` / `domain` / `cost_center` and `simulated_dbu_cost` on every
   run. This is intentional: serverless job tags do **not** reliably appear in
   `system.billing.usage.custom_tags` without account-level serverless usage
   policies, which Free Edition does not expose. Charting `custom_tags` here
   collapsed to a single `untagged` bar, which misrepresents attribution. The
   telemetry table is the honest Free Edition chargeback proxy; `simulated_dbu_cost`
   is still a teaching estimate, not an invoice.

On a full account, configure a serverless usage policy with the same three tags
and you can additionally chart `custom_tags['env'|'domain'|'cost_center']` from
`system.billing.usage`.

At enterprise scale, `system.billing.usage` supports Databricks chargeback by
SKU/workload/tag. These tags can align with AWS cost-allocation dimensions, but
Databricks usage rows are not AWS CUR line items and the simulated per-run value
is not a cloud invoice.

## GitHub Actions

### Free Edition (this take-home)

Repository/environment **variables**:

- `DATABRICKS_HOST` — workspace URL
- `DATABRICKS_WAREHOUSE_ID` — SQL warehouse ID
- `DATABRICKS_SKIP_ACCOUNT_SCIM` — must be the string `true`

Environment **secrets** (`dev` / `prod`) for `db_deployer`:

- `DATABRICKS_CLIENT_ID`
- `DATABRICKS_CLIENT_SECRET`

Do **not** set `DATABRICKS_ACCOUNT_HOST` or `DATABRICKS_ACCOUNT_ID` on Free
Edition. Do **not** use a personal access token for this project. The workflow
does not require account host/id when the skip flag is `true`. Before the first
deploy, create account groups `data_engineers` and `data_analysts` with
**Add group to workspace** as documented above.

### Account with SCIM (non–Free Edition)

Leave `DATABRICKS_SKIP_ACCOUNT_SCIM` unset or not `true`. Then also provide
variables `DATABRICKS_ACCOUNT_HOST` and `DATABRICKS_ACCOUNT_ID`. CI runs
`ensure_account_groups.py` before deploy on that path only.

### Behavior

All pull requests, including forks, run Python/CSV/YAML/JSON checks and invoke
`databricks bundle validate -t dev` without credentials. The workflow accepts
only the expected “cannot configure default credentials” account boundary after
the CLI has loaded the bundle schema; any other validation failure fails CI.
No pull-request job receives deployment secrets. Pushes to `main` deploy dev and
run the job (SCIM only when not skipped). `workflow_dispatch` from `main`
deploys prod without running the job. Prod never deploys automatically.
