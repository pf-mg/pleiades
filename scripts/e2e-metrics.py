"""End-to-end check of ``/metrics`` on the local stack (Requirement 20).

The route answers an administrator on the admin port with the Prometheus text, refuses a request without a key,
and is not served on the client port. A rejected chat request is then counted by its error code.
Run it with the project virtual environment, after ``scripts/e2e-stack.py up``:

    uv run --no-project python scripts/e2e-metrics.py
"""

from __future__ import annotations

import re
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]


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


def counter(text: str, name: str, code: str) -> int:
    match = re.search(rf'^{name}{{code="{code}"}} (\d+)$', text, re.MULTILINE)
    return int(match.group(1)) if match else 0


def main() -> None:
    env = read_env()
    wait_for_stack()
    admin = f"https://localhost:{env.get('PLEIADES_ADMIN_PORT', '4443')}"
    client = f"http://localhost:{env.get('PLEIADES_PORT', '4000')}"
    headers = {"Authorization": f"Bearer {env['PLEIADES_MASTER_KEY']}"}

    anonymous = httpx.get(admin + "/metrics", verify=False, timeout=30)
    check(anonymous.status_code in (401, 403), f"/metrics needs an administrator ({anonymous.status_code})")
    check(httpx.get(client + "/metrics", headers=headers, timeout=30).status_code == 404, "the client port does not serve /metrics")

    with httpx.Client(verify=False, timeout=30, headers=headers) as http:
        first = http.get(admin + "/metrics")
        check(first.status_code == 200, f"an administrator reads /metrics ({first.status_code})")
        check(first.headers["content-type"].startswith("text/plain"), "the body is Prometheus text")
        for name in ("pleiades_queue_jobs", "pleiades_workers", "pleiades_job_wait_seconds", "pleiades_job_run_seconds"):
            check(f"# TYPE {name} " in first.text, f"{name} is published")
        check('pleiades_workers{state="online"}' in first.text, "workers are listed by state")
        bad = httpx.post(
            client + "/v1/chat/completions",
            headers={"Authorization": "Bearer sk-not-a-real-key"},
            json={"model": "x", "messages": []},
            timeout=30,
        )
        check(bad.status_code in (401, 503), f"a bad key is refused ({bad.status_code})")
        code = bad.json()["error"]["code"]
        after = counter(http.get(admin + "/metrics").text, "pleiades_http_errors_total", code)
        check(after >= 1, f"the refusal is counted by its error code ({code})")
    print("metrics end-to-end check passed")


if __name__ == "__main__":
    main()

