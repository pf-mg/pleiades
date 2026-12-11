"""End-to-end check of the audit log and the quota override routes on the local stack (Requirements 13.2 and 17).

An administrator sets, reads and removes the quota override of a person on the admin port. The script then checks
that each change is in ``pleiades.audit_log`` (who, action, target, origin, result), that the details hold no secret,
that the database refuses ``UPDATE``, ``DELETE`` and ``TRUNCATE``, and that the client port does not serve the routes.
Run it with the project virtual environment, after ``scripts/e2e-stack.py up``:

    uv run --no-project python scripts/e2e-audit.py
"""

from __future__ import annotations

import secrets
import sys
from pathlib import Path
from urllib.parse import quote

import httpx
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server.database import sqlalchemy_url  # noqa: E402


def check(condition: bool, label: str) -> None:
    print(("ok   " if condition else "FAIL ") + label)
    if not condition:
        raise SystemExit(1)


from e2e_common import wait_for_stack  # noqa: E402


def read_env() -> dict[str, str]:
    values = {}
    for line in (ROOT / "deploy" / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def main() -> None:
    env = read_env()
    wait_for_stack()
    port = env.get("PLEIADES_POSTGRES_PORT", "4002")
    engine = create_engine(sqlalchemy_url(f"postgresql://pleiades:{quote(env['PLEIADES_POSTGRES_PASSWORD'])}@localhost:{port}/pleiades"))
    admin = f"https://localhost:{env.get('PLEIADES_ADMIN_PORT', '4443')}"
    client_port = f"http://localhost:{env.get('PLEIADES_PORT', '4000')}"
    headers = {"Authorization": f"Bearer {env['PLEIADES_MASTER_KEY']}"}
    person = f"e2e-audit-{secrets.token_hex(4)}"
    path = f"/pleiades/admin/quotas/{person}"

    with httpx.Client(verify=False, timeout=30, headers=headers) as http:
        put = http.put(admin + path, json={"limits": {"5h": 1234, "month": 99999}})
        check(put.status_code == 200, f"the override is set ({put.status_code} {put.text[:100]})")
        shown = http.get(admin + path).json()
        check(shown["override"] == {"5h": 1234.0, "week": None, "month": 99999.0}, "the override is read back")
        check(http.put(admin + path, json={"limits": {"5h": -5}}).status_code == 400, "a negative limit is refused")
        check(http.delete(admin + path).status_code == 200, "the override is removed")
        check(http.delete(admin + path).status_code == 404, "removing it again answers 404")
        anonymous = httpx.get(admin + path, verify=False, timeout=30)
        check(anonymous.status_code in (401, 403), f"the route needs an administrator ({anonymous.status_code})")
    on_client_port = httpx.get(client_port + path, headers=headers, timeout=30)
    check(on_client_port.status_code == 404, "the client port does not serve the admin route")

    with engine.connect() as conn:
        rows = list(
            conn.execute(
                text(
                    'SELECT actor, action, target, origin_ip, result, details::text AS details FROM "pleiades"."audit_log" '
                    "WHERE target = :t ORDER BY id"
                ),
                {"t": person},
            )
        )
    check([r.action for r in rows] == ["quota.override_set", "quota.override_deleted"], "both changes are in the audit log")
    check(all(r.actor and r.origin_ip and r.result == "success" for r in rows), "each row has who, origin and result")
    check(env["PLEIADES_MASTER_KEY"] not in "".join(r.details for r in rows), "the details hold no secret")

    for statement in (
        "UPDATE \"pleiades\".\"audit_log\" SET result = 'failure' WHERE target = :t",
        'DELETE FROM "pleiades"."audit_log" WHERE target = :t',
        'TRUNCATE "pleiades"."audit_log"',
    ):
        try:
            with engine.begin() as conn:
                conn.execute(text(statement), {"t": person} if ":t" in statement else {})
            refused = False
        except Exception as error:  # noqa: BLE001
            refused = "append-only" in str(error)
        check(refused, f"the database refuses: {statement.split()[0]}")
    engine.dispose()
    print("audit end-to-end check passed")


if __name__ == "__main__":
    main()
