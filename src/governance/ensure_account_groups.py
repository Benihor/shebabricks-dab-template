"""Create the two approved account-level groups through Databricks SCIM.

This program intentionally contains no permission/grant API calls.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

ALLOWED_GROUPS = frozenset({"data_engineers", "data_analysts"})
ALLOWED_ACCOUNT_HOSTS = frozenset(
    {
        "accounts.cloud.databricks.com",
        "accounts.azuredatabricks.net",
        "accounts.gcp.databricks.com",
    }
)
SCIM_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:Group"


class BootstrapError(RuntimeError):
    """A safe-to-log bootstrap failure."""


def required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise BootstrapError(f"Required environment variable {name} is not set")
    return value


def validate_account_host(raw_host: str) -> str:
    host = raw_host.rstrip("/")
    parsed = urllib.parse.urlparse(host)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_ACCOUNT_HOSTS:
        allowed = ", ".join(sorted(ALLOWED_ACCOUNT_HOSTS))
        raise BootstrapError(f"DATABRICKS_ACCOUNT_HOST must be HTTPS and one of: {allowed}")
    if parsed.path or parsed.params or parsed.query or parsed.fragment:
        raise BootstrapError("DATABRICKS_ACCOUNT_HOST must not contain a path or query")
    return host


def request_json(
    request: urllib.request.Request, *, expected_status: set[int]
) -> dict[str, Any]:
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            status = response.status
            payload = response.read()
    except urllib.error.HTTPError as exc:
        # Do not echo response bodies or request headers: either could contain sensitive data.
        raise BootstrapError(
            f"Databricks API returned HTTP {exc.code} ({exc.reason}) for {request.full_url}"
        ) from None
    except urllib.error.URLError as exc:
        raise BootstrapError(f"Databricks API connection failed: {exc.reason}") from None

    if status not in expected_status:
        raise BootstrapError(f"Databricks API returned unexpected HTTP {status}")
    try:
        decoded = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise BootstrapError("Databricks API returned malformed JSON") from None
    if not isinstance(decoded, dict):
        raise BootstrapError("Databricks API returned a non-object JSON response")
    return decoded


def oauth_token(account_host: str, account_id: str, client_id: str, secret: str) -> str:
    endpoint = f"{account_host}/oidc/accounts/{urllib.parse.quote(account_id)}/v1/token"
    basic = base64.b64encode(f"{client_id}:{secret}".encode()).decode()
    body = urllib.parse.urlencode(
        {"grant_type": "client_credentials", "scope": "all-apis"}
    ).encode()
    request = urllib.request.Request(
        endpoint,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    response = request_json(request, expected_status={200})
    token = response.get("access_token")
    if not isinstance(token, str) or not token:
        raise BootstrapError("OAuth response did not contain a valid access_token")
    return token


def ensure_group(base_url: str, token: str, display_name: str) -> str:
    if display_name not in ALLOWED_GROUPS:
        raise BootstrapError(
            f"Refusing non-allowlisted group {display_name!r}; allowed: "
            + ", ".join(sorted(ALLOWED_GROUPS))
        )

    query = urllib.parse.urlencode({"filter": f'displayName eq "{display_name}"'})
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/scim+json"}
    listing = request_json(
        urllib.request.Request(f"{base_url}?{query}", headers=headers),
        expected_status={200},
    )
    resources = listing.get("Resources")
    total = listing.get("totalResults")
    if not isinstance(resources, list) or not isinstance(total, int):
        raise BootstrapError(f"Malformed SCIM list response for {display_name!r}")
    exact = [
        item
        for item in resources
        if isinstance(item, dict) and item.get("displayName") == display_name
    ]
    if total != len(exact):
        raise BootstrapError(
            f"SCIM exact-name lookup for {display_name!r} was ambiguous or inconsistent"
        )
    if len(exact) > 1:
        raise BootstrapError(f"Multiple account groups named {display_name!r} exist")
    if exact:
        group_id = exact[0].get("id")
        if not isinstance(group_id, str) or not group_id:
            raise BootstrapError(f"Existing group {display_name!r} has no valid id")
        print(f"Account group {display_name!r} already exists (id={group_id})")
        return group_id

    body = json.dumps({"schemas": [SCIM_SCHEMA], "displayName": display_name}).encode()
    created = request_json(
        urllib.request.Request(
            base_url,
            data=body,
            method="POST",
            headers={**headers, "Content-Type": "application/scim+json"},
        ),
        expected_status={200, 201},
    )
    if created.get("displayName") != display_name:
        raise BootstrapError(f"SCIM create response did not match {display_name!r}")
    group_id = created.get("id")
    if not isinstance(group_id, str) or not group_id:
        raise BootstrapError(f"Created group {display_name!r} has no valid id")
    print(f"Created account group {display_name!r} (id={group_id})")
    return group_id


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engineer-group", default="data_engineers")
    parser.add_argument("--analyst-group", default="data_analysts")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    requested = {args.engineer_group, args.analyst_group}
    if requested != ALLOWED_GROUPS:
        raise BootstrapError(
            "The configured group names must be exactly data_engineers and data_analysts"
        )

    account_host = validate_account_host(required_env("DATABRICKS_ACCOUNT_HOST"))
    account_id = required_env("DATABRICKS_ACCOUNT_ID")
    client_id = required_env("DATABRICKS_CLIENT_ID")
    client_secret = required_env("DATABRICKS_CLIENT_SECRET")
    token = oauth_token(account_host, account_id, client_id, client_secret)
    base_url = (
        f"{account_host}/api/2.1/accounts/{urllib.parse.quote(account_id)}/scim/v2/Groups"
    )
    for group in (args.engineer_group, args.analyst_group):
        ensure_group(base_url, token, group)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BootstrapError as error:
        print(f"Account-group bootstrap failed: {error}", file=sys.stderr)
        raise SystemExit(1) from None
