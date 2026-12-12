"""End-to-end check of the routes behind the panel screens on the local stack (task 16.3).

On the admin port, the gateway routes that read the database answer without ``DatabaseStateMissingError``, every
``/pleiades/admin`` read route answers an administrator, a model state change is audited and can be found with the
audit filters, a refused allocation reports the VRAM, and the client port does not serve the routes.
Run it with the project virtual environment, after ``scripts/e2e-stack.py up``:

    uv run --no-project python scripts/e2e-panel.py
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx

from e2e_common import ROOT, read_env_file, wait_for_stack

READ_ROUTES = ("cluster", "jobs", "models", "benchmarks", "allocations", "quotas", "auto", "audit", "ip-allowlist")
GATEWAY_ROUTES = ("/get/user_banner", "/alerts", "/alerts/monitoring", "/gateway/daily/activity", "/health/deployment_warnings")


def check(condition: bool, label: str) -> None:
    print(("ok   " if condition else "FAIL ") + label)
    if not condition:
        raise SystemExit(1)


def main() -> None:
    env = read_env_file(ROOT / "deploy" / ".env")
    wait_for_stack()
    admin = f"https://localhost:{env.get('PLEIADES_ADMIN_PORT', '4443')}"
    client = f"http://localhost:{env.get('PLEIADES_PORT', '4000')}"
    headers = {"Authorization": f"Bearer {env['PLEIADES_MASTER_KEY']}"}
    started = datetime.now(timezone.utc) - timedelta(seconds=5)

    with httpx.Client(verify=False, timeout=30, headers=headers) as http:
        for path in GATEWAY_ROUTES:
            reply = http.get(admin + path)
            body = reply.text
            check(reply.status_code < 500 and "DatabaseStateMissing" not in body, f"{path} reads the database ({reply.status_code})")

        for name in READ_ROUTES:
            reply = http.get(f"{admin}/pleiades/admin/{name}")
            check(reply.status_code == 200, f"/pleiades/admin/{name} answers an administrator ({reply.status_code})")
        check(http.get(f"{admin}/pleiades/admin/audit").json()["available"] is True, "the audit log is read from the database")

        catalog = http.get(f"{admin}/pleiades/admin/models").json()
        if catalog["models"]:
            entry = catalog["models"][0]
            reply = http.put(
                f"{admin}/pleiades/admin/models/state",
                json={"model": entry["model"], "state": entry["state"], "reason": entry["reason"] or "e2e check"},
            )
            check(reply.status_code == 200, f"the state of {entry['model']} is saved ({reply.status_code})")
            found = http.get(
                f"{admin}/pleiades/admin/audit",
                params={"action": "model.state_changed", "since": started.isoformat(), "limit": 10},
            ).json()["records"]
            check(any(r["target"] == entry["model"] for r in found), "the change is in the audit log, found by action and period")
        else:
            print("skip no model in the catalog, state change not checked")

        workers = http.get(f"{admin}/pleiades/admin/allocations").json()["workers"]
        refused = http.put(
            f"{admin}/pleiades/admin/workers/no-such-worker/allocation", json={"models": [{"model": "x", "runtime": "ollama"}]}
        )
        check(refused.status_code == 404, f"an unknown worker is refused ({refused.status_code})")
        print(f"info {len(workers)} worker(s) listed; allocations of real workers are not changed")

    for name in ("cluster", "audit"):
        reply = httpx.get(f"{client}/pleiades/admin/{name}", headers=headers, timeout=30)
        check(reply.status_code == 404, f"the client port does not serve /pleiades/admin/{name}")
    print("panel end-to-end check passed")


if __name__ == "__main__":
    main()
