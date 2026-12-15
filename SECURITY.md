# Security

## Credential impact

A leaked `db_deployer` OAuth client secret is a high-severity incident. On an
account that also uses this principal for account SCIM, account-admin scope
could let an attacker create or modify account identities and use them as an
escalation path. Workspace OAuth M2M alone still permits bundle deployment,
catalog/schema changes, job execution, data modification, and dashboard changes
within the principal’s granted scope.

Revoke/rotate the OAuth secret immediately, review audit logs, inspect group
membership and workspace assignments where those APIs exist, and redeploy
known-good bundle state.

## Controls in this repository

- Secrets are read only from environment variables/GitHub encrypted secrets and
  are neither committed nor printed.
- Free Edition CI uses workspace OAuth M2M
  (`DATABRICKS_HOST` + `DATABRICKS_CLIENT_ID` + `DATABRICKS_CLIENT_SECRET`) and
  does not use a personal access token. Deploy also requires
  `DATABRICKS_WAREHOUSE_ID` as a non-secret variable.
- The bootstrap accepts only the account hosts documented by Databricks and
  fails closed unless the requested names are exactly `data_engineers` and
  `data_analysts`.
- The bootstrap only lists and creates groups. It has no catalog, schema, table,
  membership, or permissions API calls.
- Data grants remain in reviewed bundle/Python/SQL code and target the account
  groups `data_engineers` and `data_analysts`.
- The workspace grants are scoped; analysts cannot access bronze or silver.
- CI has read-only repository permissions, fork PRs receive no credentials, and
  production requires a manual workflow dispatch/environment gate.

## Free Edition identity note

When `DATABRICKS_SKIP_ACCOUNT_SCIM=true`, CI does not call account SCIM and does
not require an account ID. Groups are provisioned by the documented manual
fallback: workspace **Add group to workspace**, which creates account groups
`data_engineers` and `data_analysts` and adds them to the workspace. That is
not a SCIM success and not a workspace-local group path. Deploy and grant
outcomes remain unverified until observed.

## Considered and rejected

Using workspace-local groups was rejected because they cannot receive Unity
Catalog grants and bypass the assignment’s account-governance boundary.
Switching Free Edition CI to a personal access token was rejected: this project
standardizes on the dedicated `db_deployer` OAuth M2M credentials.

The stronger design on a full account is two principals: a short-lived account
bootstrap identity and a narrower workspace deployer. The assignment asks for
one dedicated principal; this repository documents the resulting risk rather
than claiming least privilege that account SCIM would require.
