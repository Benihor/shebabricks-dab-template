# Security

## Credential impact

A leaked deployment service-principal secret is a high-severity incident. The
principal must be account admin for account-level group creation, so an attacker
could create or modify account identities and potentially use those identities
as an escalation path. Its workspace assignment also permits bundle deployment,
catalog/schema changes, job execution, data modification, and dashboard changes
within the granted scope. Account-admin status does not automatically grant
every workspace permission, but the credential is not harmless.

Revoke/rotate the OAuth secret immediately, review account SCIM and audit logs,
inspect group membership and workspace assignments, and redeploy known-good
bundle state.

## Controls in this repository

- Secrets are read only from environment variables/GitHub encrypted secrets and
  are neither committed nor printed.
- The bootstrap accepts only the account hosts documented by Databricks and
  fails closed unless the requested names are exactly `data_engineers` and
  `data_analysts`.
- The bootstrap only lists and creates groups. It has no catalog, schema, table,
  membership, or permissions API calls.
- Data grants remain in reviewed bundle/Python/SQL code.
- The workspace grants are scoped; analysts cannot access bronze or silver.
- CI has read-only repository permissions, fork PRs receive no credentials, and
  production requires a manual workflow dispatch/environment gate.

## Considered and rejected

Using one workspace-local group per role was rejected because it bypasses the
assignment's account-governance boundary and can create inconsistent identities
across workspaces. Storing a long-lived personal access token in the repository
was also rejected: it couples deployment to a person, is harder to scope and
rotate, and increases accidental disclosure risk.

The stronger design is two principals: a short-lived account bootstrap identity
and a narrower workspace deployer. The assignment requires one dedicated
principal, so this repository documents the resulting account-admin risk rather
than claiming least privilege that the SCIM requirement does not permit.
