"""Ensure target catalogs exist for Free Edition / Default Storage workspaces.

Prefers the Unity Catalog Catalogs + Permissions APIs (no SQL warehouse).
Falls back to SQL ``CREATE CATALOG`` only when a warehouse can run.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

ALLOWED_GROUPS = frozenset({"data_engineers", "data_analysts"})
ALLOWED_CATALOGS = frozenset({"sheba_sandbox_dev", "sheba_sandbox_prod"})


class EnsureError(RuntimeError):
    """Safe-to-log failure."""


def required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise EnsureError(f"Required environment variable {name} is not set")
    return value


def workspace_host() -> str:
    host = required_env("DATABRICKS_HOST").rstrip("/")
    if not host.startswith("https://"):
        raise EnsureError("DATABRICKS_HOST must be an https workspace URL")
    return host


def oauth_token(host: str, client_id: str, secret: str) -> str:
    endpoint = f"{host}/oidc/v1/token"
    body = urllib.parse.urlencode(
        {
            "grant_type": "client_credentials",
            "scope": "all-apis",
            "client_id": client_id,
            "client_secret": secret,
        }
    ).encode()
    request = urllib.request.Request(
        endpoint,
        data=body,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            payload = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise EnsureError(
            f"Workspace OAuth returned HTTP {exc.code} ({exc.reason})"
        ) from None
    except urllib.error.URLError as exc:
        raise EnsureError(f"Workspace OAuth connection failed: {exc.reason}") from None
    token = payload.get("access_token") if isinstance(payload, dict) else None
    if not isinstance(token, str) or not token:
        raise EnsureError("Workspace OAuth response missing access_token")
    return token


def http_error_detail(exc: urllib.error.HTTPError) -> str:
    try:
        raw = exc.read().decode("utf-8", errors="replace")
    except OSError:
        return str(exc.reason)
    return raw[:500].replace("\n", " ")


def api_json(
    host: str,
    token: str,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    *,
    timeout: int = 60,
    ok_statuses: set[int] | None = None,
) -> dict[str, Any]:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        f"{host}{path}",
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            **({"Content-Type": "application/json"} if data is not None else {}),
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            payload = response.read()
            if not payload:
                return {}
            decoded = json.loads(payload)
    except urllib.error.HTTPError as exc:
        if ok_statuses and exc.code in ok_statuses:
            try:
                raw = exc.read()
                return json.loads(raw) if raw else {}
            except (OSError, json.JSONDecodeError):
                return {}
        raise EnsureError(
            f"{method} {path} returned HTTP {exc.code}: {http_error_detail(exc)}"
        ) from None
    except urllib.error.URLError as exc:
        raise EnsureError(f"{method} {path} connection failed: {exc.reason}") from None
    if not isinstance(decoded, dict):
        raise EnsureError(f"{method} {path} returned non-object JSON")
    return decoded


def catalog_exists(host: str, token: str, catalog_name: str) -> bool:
    try:
        api_json(
            host,
            token,
            "GET",
            f"/api/2.1/unity-catalog/catalogs/{urllib.parse.quote(catalog_name)}",
        )
        return True
    except EnsureError as exc:
        text = str(exc)
        if "HTTP 404" in text:
            return False
        # 403 USE CATALOG means the catalog exists but this principal lacks access.
        if "HTTP 403" in text:
            return True
        raise


def create_catalog_api(host: str, token: str, catalog_name: str, comment: str) -> None:
    if catalog_exists(host, token, catalog_name):
        print(f"Catalog {catalog_name!r} already exists")
        return
    api_json(
        host,
        token,
        "POST",
        "/api/2.1/unity-catalog/catalogs",
        {"name": catalog_name, "comment": comment},
    )
    print(f"Created catalog {catalog_name!r} via Unity Catalog API")


def grant_use_catalog_api(host: str, token: str, catalog_name: str, principal: str) -> None:
    try:
        api_json(
            host,
            token,
            "PATCH",
            f"/api/2.1/unity-catalog/permissions/catalog/{urllib.parse.quote(catalog_name)}",
            {"changes": [{"principal": principal, "add": ["USE_CATALOG"]}]},
        )
        print(f"Granted USE CATALOG on {catalog_name!r} to {principal!r}")
    except EnsureError as exc:
        text = str(exc)
        if "PRINCIPAL_DOES_NOT_EXIST" in text:
            print(
                f"WARNING: principal {principal!r} does not exist yet; "
                "create account groups via Add group to workspace, then re-run."
            )
            return
        if "PERMISSION_DENIED" in text or "does not have MANAGE" in text:
            print(
                f"WARNING: cannot grant USE CATALOG to {principal!r} "
                f"(db_deployer needs MANAGE/Owner on {catalog_name!r}): {exc}"
            )
            return
        raise


def tag_catalog_api(
    host: str,
    token: str,
    catalog_name: str,
    env: str,
    domain: str,
    cost_center: str,
) -> None:
    # Newer workspaces accept tags on update; ignore if unsupported.
    try:
        api_json(
            host,
            token,
            "PATCH",
            f"/api/2.1/unity-catalog/catalogs/{urllib.parse.quote(catalog_name)}",
            {
                "comment": f"Sheba medallion sandbox ({env})",
            },
        )
        api_json(
            host,
            token,
            "POST",
            "/api/2.1/unity-catalog/tags/assign",
            {
                "tag_assignments": [
                    {
                        "securable_type": "catalog",
                        "securable_name": catalog_name,
                        "tag_key": "env",
                        "tag_value": env,
                    },
                    {
                        "securable_type": "catalog",
                        "securable_name": catalog_name,
                        "tag_key": "domain",
                        "tag_value": domain,
                    },
                    {
                        "securable_type": "catalog",
                        "securable_name": catalog_name,
                        "tag_key": "cost_center",
                        "tag_value": cost_center,
                    },
                    {
                        "securable_type": "catalog",
                        "securable_name": catalog_name,
                        "tag_key": "data_classification",
                        "tag_value": "internal",
                    },
                ]
            },
        )
    except EnsureError as exc:
        print(f"Catalog tag assignment skipped or partial: {exc}")


def start_warehouse(host: str, token: str, warehouse_id: str) -> bool:
    """Return True if warehouse is RUNNING; False if serverless is disabled."""
    get_path = f"/api/2.0/sql/warehouses/{urllib.parse.quote(warehouse_id)}"
    start_path = f"{get_path}/start"
    info = api_json(host, token, "GET", get_path)
    if str(info.get("state", "")) == "RUNNING":
        print(f"SQL warehouse {warehouse_id} already RUNNING")
        return True

    try:
        api_json(host, token, "POST", start_path, {})
    except EnsureError as exc:
        message = str(exc)
        # UI may have started it between GET and POST; re-check.
        info = api_json(host, token, "GET", get_path)
        if str(info.get("state", "")) == "RUNNING":
            return True
        if "Serverless Compute since it is disabled" in message:
            print(
                "SQL warehouse serverless is disabled in admin settings; "
                "start the warehouse in the UI, or enable Serverless SQL warehouses."
            )
            return False
        if "CREDIT_EXHAUSTED" in message or "exhausted your available credits" in message:
            raise
        print(f"Warehouse start notice: {exc}")

    deadline = time.time() + 90
    while time.time() < deadline:
        info = api_json(host, token, "GET", get_path)
        state = str(info.get("state", ""))
        if state == "RUNNING":
            return True
        if state in {"STOPPED", "STOPPING"}:
            try:
                api_json(host, token, "POST", start_path, {})
            except EnsureError:
                return False
        time.sleep(3)
    return False


def run_sql(host: str, token: str, warehouse_id: str, statement: str) -> dict[str, Any]:
    payload = api_json(
        host,
        token,
        "POST",
        "/api/2.0/sql/statements",
        {
            "warehouse_id": warehouse_id,
            "statement": statement,
            "wait_timeout": "50s",
            "on_wait_timeout": "CANCEL",
        },
        timeout=60,
    )
    status = payload.get("status", {})
    state = status.get("state") if isinstance(status, dict) else None
    statement_id = payload.get("statement_id")
    deadline = time.time() + 90
    while state in {"PENDING", "RUNNING"} and time.time() < deadline:
        time.sleep(2)
        payload = api_json(
            host,
            token,
            "GET",
            f"/api/2.0/sql/statements/{urllib.parse.quote(str(statement_id))}",
            timeout=30,
        )
        status = payload.get("status", {}) if isinstance(payload, dict) else {}
        state = status.get("state") if isinstance(status, dict) else None

    if state != "SUCCEEDED":
        error = status.get("error") if isinstance(status, dict) else None
        message = error.get("message") if isinstance(error, dict) else state
        raise EnsureError(f"SQL failed ({state}): {message}")
    return payload


DEPLOYER_PRINCIPAL = "db_deployer"


def harden_account_users_grants(
    host: str,
    token: str,
    warehouse_id: str,
    catalog_name: str,
    engineer: str,
    analyst: str,
) -> None:
    """Preserve USE CATALOG, then revoke catalog-level ``account users`` ALL.

    Default Storage grants ``account users`` ALL PRIVILEGES on the catalog;
    bronze/silver inherit it (SHOW GRANTS Object Type = CATALOG). Schema/table
    REVOKEs cannot clear that inheritance. Does not grant the SP any
    account/workspace-wide privileges.
    """
    if not start_warehouse(host, token, warehouse_id):
        print("WARNING: warehouse unavailable; skipping account users harden")
        return

    for principal in (engineer, analyst, DEPLOYER_PRINCIPAL):
        statement = (
            f"GRANT USE CATALOG ON CATALOG `{catalog_name}` TO `{principal}`"
        )
        try:
            run_sql(host, token, warehouse_id, statement)
            print(f"Preserved: {statement}")
        except EnsureError as exc:
            print(f"WARNING: could not preserve USE CATALOG for {principal!r}: {exc}")

    catalog_revoke = (
        f"REVOKE ALL PRIVILEGES ON CATALOG `{catalog_name}` FROM `account users`"
    )
    try:
        run_sql(host, token, warehouse_id, catalog_revoke)
        print(f"Hardened: {catalog_revoke}")
    except EnsureError as exc:
        raise EnsureError(
            f"Catalog-level REVOKE of `account users` failed ({exc}). "
            "db_deployer lacks MANAGE/Owner on this catalog. As the catalog "
            "owner, run src/governance/harden_catalog_access.sql once, then "
            "re-run CI. Do not grant the SP account-wide admin."
        ) from None

    for schema in ("bronze", "silver"):
        statement = (
            f"REVOKE ALL PRIVILEGES ON SCHEMA `{catalog_name}`.`{schema}` "
            "FROM `account users`"
        )
        try:
            run_sql(host, token, warehouse_id, statement)
            print(f"Hardened: {statement}")
        except EnsureError as exc:
            print(f"WARNING: schema harden skipped ({exc})")


def ensure_catalog(
    host: str,
    token: str,
    warehouse_id: str,
    catalog_name: str,
    engineer: str,
    analyst: str,
    env: str,
    domain: str,
    cost_center: str,
) -> None:
    if catalog_name not in ALLOWED_CATALOGS:
        raise EnsureError(f"Refusing unexpected catalog {catalog_name!r}")
    if {engineer, analyst} != ALLOWED_GROUPS:
        raise EnsureError("Group names must be exactly data_engineers and data_analysts")

    comment = f"Sheba medallion sandbox ({env}), managed by shebabricks-dab-template."
    exists = catalog_exists(host, token, catalog_name)

    if exists:
        print(f"Catalog {catalog_name!r} already exists; skipping create")
        grant_use_catalog_api(host, token, catalog_name, engineer)
        grant_use_catalog_api(host, token, catalog_name, analyst)
        tag_catalog_api(host, token, catalog_name, env, domain, cost_center)
        harden_account_users_grants(
            host, token, warehouse_id, catalog_name, engineer, analyst
        )
        print(f"Ensured existing catalog {catalog_name!r}")
        return

    try:
        create_catalog_api(host, token, catalog_name, comment)
        grant_use_catalog_api(host, token, catalog_name, engineer)
        grant_use_catalog_api(host, token, catalog_name, analyst)
        tag_catalog_api(host, token, catalog_name, env, domain, cost_center)
        harden_account_users_grants(
            host, token, warehouse_id, catalog_name, engineer, analyst
        )
        print(f"Ensured catalog {catalog_name!r} via Unity Catalog APIs")
        return
    except EnsureError as api_error:
        print(f"UC API create failed ({api_error}); trying SQL warehouse fallback")

    if not start_warehouse(host, token, warehouse_id):
        raise EnsureError(
            "Could not create catalog via UC API, and SQL warehouse serverless is "
            "unavailable. Create the catalog in Catalog Explorer with "
            "'Use default storage', grant db_deployer ALL PRIVILEGES on it, then re-run CI."
        ) from None

    run_sql(host, token, warehouse_id, f"CREATE CATALOG IF NOT EXISTS `{catalog_name}`")
    run_sql(
        host,
        token,
        warehouse_id,
        f"ALTER CATALOG `{catalog_name}` SET TAGS ("
        f"'env' = '{env}', 'domain' = '{domain}', "
        f"'cost_center' = '{cost_center}', 'data_classification' = 'internal')",
    )
    for principal in (engineer, analyst):
        try:
            run_sql(
                host,
                token,
                warehouse_id,
                f"GRANT USE CATALOG ON CATALOG `{catalog_name}` TO `{principal}`",
            )
        except EnsureError as exc:
            if "PRINCIPAL_DOES_NOT_EXIST" in str(exc) or "does not exist" in str(exc).lower():
                print(f"WARNING: could not grant to {principal!r}: {exc}")
                continue
            raise
    harden_account_users_grants(
        host, token, warehouse_id, catalog_name, engineer, analyst
    )
    print(f"Ensured catalog {catalog_name!r} via SQL")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog-name", required=True)
    parser.add_argument("--engineer-group", default="data_engineers")
    parser.add_argument("--analyst-group", default="data_analysts")
    parser.add_argument("--env", required=True)
    parser.add_argument("--domain", default="clinical_operations")
    parser.add_argument("--cost-center", default="CC-PLATFORM")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    host = workspace_host()
    token = oauth_token(
        host, required_env("DATABRICKS_CLIENT_ID"), required_env("DATABRICKS_CLIENT_SECRET")
    )
    warehouse_id = required_env("DATABRICKS_WAREHOUSE_ID")
    ensure_catalog(
        host,
        token,
        warehouse_id,
        args.catalog_name,
        args.engineer_group,
        args.analyst_group,
        args.env,
        args.domain,
        args.cost_center,
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except EnsureError as error:
        print(f"Catalog ensure failed: {error}", file=sys.stderr)
        raise SystemExit(1) from None
