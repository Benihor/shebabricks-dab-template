"""Fill harden_catalog_access.sql with the db_deployer Application ID.

The Application ID is DATABRICKS_CLIENT_ID (OAuth M2M client id). UC GRANT/REVOKE
principals for service principals must use that UUID, not the display name.
"""

from __future__ import annotations

import os
import pathlib
import re
import sys

PLACEHOLDER = "<<DEPLOYER_APPLICATION_ID>>"
TARGET = pathlib.Path(__file__).with_name("harden_catalog_access.sql")
UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


def main() -> int:
    app_id = os.environ.get("DATABRICKS_CLIENT_ID", "").strip()
    if not UUID_RE.match(app_id):
        print(
            "DATABRICKS_CLIENT_ID must be the db_deployer Application ID (UUID).",
            file=sys.stderr,
        )
        return 1
    text = TARGET.read_text(encoding="utf-8")
    if PLACEHOLDER not in text and app_id in text:
        print(f"{TARGET.name} already contains Application ID; OK")
        return 0
    if PLACEHOLDER not in text:
        print(f"{TARGET.name} missing placeholder {PLACEHOLDER}", file=sys.stderr)
        return 1
    TARGET.write_text(text.replace(PLACEHOLDER, app_id), encoding="utf-8")
    print(f"Wrote Application ID into {TARGET.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
