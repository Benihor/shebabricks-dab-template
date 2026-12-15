"""Create target catalogs via SQL when DAB catalog resources cannot use Default Storage.

Free Edition enables Default Storage but rejects Unity Catalog Catalogs API creates
without a metastore storage root. SQL ``CREATE CATALOG`` works; this script uses the
workspace SQL Statement Execution API. It performs no grant API calls beyond SQL
GRANT USE CATALOG for the two allowlisted account groups.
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
        return exc.reason
    # Keep detail short and avoid dumping large payloads.
    return raw[:500].replace("\n", " ")


def api_json(
    host: str,
    token: str,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    *,
    timeout: int = 60,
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
        raise EnsureError(
            f"{method} {path} returned HTTP {exc.code}: {http_error_detail(exc)}"
        ) from None
    except urllib.error.URLError as exc:
        raise EnsureError(f"{method} {path} connection failed: {exc.reason}") from None
    if not isinstance(decoded, dict):
        raise EnsureError(f"{method} {path} returned non-object JSON")
    return decoded


def start_warehouse(host: str, token: str, warehouse_id: str) -> None:
    path = f"/api/2.0/sql/warehouses/{urllib.parse.quote(warehouse_id)}/start"
    try:
        api_json(host, token, "POST", path, {})
    except EnsureError as exc:
        # Already running is fine; other errors must surface.
        if "already" not in str(exc).lower() and "RUNNING" not in str(exc):
            # 400 with state messages still worth retrying GET.
            pass
    deadline = time.time() + 120
    while time.time() < deadline:
        info = api_json(
            host,
            token,
            "GET",
            f"/api/2.0/sql/warehouses/{urllib.parse.quote(warehouse_id)}",
        )
        state = str(info.get("state", ""))
        if state == "RUNNING":
            return
        if state in {"STOPPED", "DELETED"}:
            api_json(host, token, "POST", path, {})
        time.sleep(3)
    raise EnsureError(f"SQL warehouse {warehouse_id} did not become RUNNING in time")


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
    if not isinstance(payload, dict):
        raise EnsureError("SQL statement API returned non-object JSON")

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

    run_sql(host, token, warehouse_id, f"CREATE CATALOG IF NOT EXISTS `{catalog_name}`")
    run_sql(
        host,
        token,
        warehouse_id,
        f"ALTER CATALOG `{catalog_name}` SET TAGS ("
        f"'env' = '{env}', 'domain' = '{domain}', "
        f"'cost_center' = '{cost_center}', 'data_classification' = 'internal')",
    )
    run_sql(
        host,
        token,
        warehouse_id,
        f"GRANT USE CATALOG ON CATALOG `{catalog_name}` TO `{engineer}`",
    )
    run_sql(
        host,
        token,
        warehouse_id,
        f"GRANT USE CATALOG ON CATALOG `{catalog_name}` TO `{analyst}`",
    )
    print(f"Ensured catalog {catalog_name!r} with USE CATALOG for allowlisted groups")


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
    start_warehouse(host, token, warehouse_id)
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
