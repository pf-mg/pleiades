# Pleiades

Distributed governance of institutional LLM inference. Pleiades exposes an OpenAI-compatible API and runs each request on models served by workers on distributed machines.

## What Pleiades 1.0.0 includes

- **Gateway** (`gateway/`): a fork of LiteLLM v1.113.2 (MIT, without the `enterprise/` folder). It serves the OpenAI-compatible API, keys, budgets, billing and the admin panel. See [gateway/UPSTREAM.md](gateway/UPSTREAM.md) and [docs/license.md](docs/license.md).
- **Server extensions** (`server/`): authentication, the Pleiades provider, the job queue in PostgreSQL, quotas, the model catalog and allocation, the Auto model and the audit log. They plug into the gateway through its extension points.
- **Worker** (`worker/`): runs next to Ollama or vLLM on loopback. It opens one outbound WebSocket to the gateway and listens on no port.
- **Deployment** (`deploy/`): the Compose project `pleiades` with the gateway, PostgreSQL and a TLS proxy.
- **Clients**: Rocket Web and Rocket Desktop call the gateway. See [docs/rocket-api-contract.md](docs/rocket-api-contract.md) and [docs/rocket-web-setup.md](docs/rocket-web-setup.md).

## Run the stack

```sh
cp deploy/.env.example deploy/.env      # fill in the secrets, never commit this file
docker compose -f deploy/docker-compose.yml up -d --build
```

Ports, panel sign-in (SSO only) and TLS are in [deploy/README.md](deploy/README.md). Start, stop, backup, restore, update and rollback are in [docs/operations.md](docs/operations.md).

## Worker installation

A worker registers with a one-time registration code (`pld_rc_...`) created in the panel. The worker name defaults to the machine name. The worker needs a local runtime bound to `127.0.0.1` (Ollama on `11434`, vLLM on `8001`).

Windows (Ollama), from the repository root, with the repository `.venv` created by `uv sync --project worker`:

```powershell
.\worker\install\pleiades-worker-start.ps1 -Server http://<SERVER_HOST>:4001 `
  -Code pld_rc_<CODE> -Models <MODEL_NAME>
```

It creates the scheduled task `pleiades-worker`, which runs a single `pleiades-worker.exe`. Use `-Remove` to delete the task and the executable (the registration stays).

For the GPU of one person, register with a personal code (`POST /v1/pleiades/workers/registration-code` on the client port, which names that person as the owner). Add `-Sharing shared` to let every user of the cluster use the GPU while the owner's jobs go first, or leave the default `private` to serve only the owner. A code from the panel has no owner and always gives a shared worker.

Linux (systemd service `pleiades-worker`, as root):

```sh
worker/install/install.sh --server http://<SERVER_HOST>:4001 --code pld_rc_<CODE> \
  --runtime auto --models <MODEL_NAME>
```

Other commands (`status`, `pause`, `resume`, `sharing`, `allocation`, `benchmark`, `unregister`) are in `python -m cli --help`, run from `worker/`. vLLM does not run natively on Windows. To use it there, run it in WSL2 or Docker and publish it on `127.0.0.1:8001`. A Linux server with several GPUs and vLLM is covered step by step in [docs/gpu-server-vllm-runbook.md](docs/gpu-server-vllm-runbook.md).

## Tests

The tests use [uv](https://docs.astral.sh/uv/getting-started/installation/) and need no GPU, Ollama or vLLM. The integration tests use a throwaway database on the local PostgreSQL of `deploy/` and skip themselves when it is not running.

```sh
scripts/test.sh
```

PowerShell:

```powershell
uv venv --allow-existing
uv pip install -r server/requirements.txt -r worker/requirements.txt --group server/pyproject.toml:dev --group worker/pyproject.toml:dev -r scripts/requirements-tools.txt
uv run pytest -W error -v
uv run python scripts/scan-neutrality.py
uv run python scripts/scan-secrets.py
```

The server code is imported as the `server` package from the repository root and the worker code as the top-level `cli` and `runtimes` packages from `worker/`. `pytest.ini` puts both on the import path.

Dependencies are declared in `server/pyproject.toml` and `worker/pyproject.toml`. `server/requirements.txt` and `worker/requirements.txt` are compiled from them (`uv pip compile pyproject.toml -o requirements.txt --python-version 3.11`).

End-to-end checks run against the local stack with `scripts/e2e-stack.py up` and `down`. See [deploy/README.md](deploy/README.md).

## Scripts

| Script | Purpose |
|--------|---------|
| `scripts/test.sh` | Run the test suite and the neutrality scan with `uv`. |
| `scripts/e2e-stack.py` | Start and stop the local stack for the end-to-end scripts (`scripts/e2e-*.py`). |
| `scripts/update-gateway` | Import a new LiteLLM tag, remove the enterprise code, reapply the Pleiades identity and update `gateway/UPSTREAM.md`. See [docs/gateway-update.md](docs/gateway-update.md). |
| `scripts/scan-neutrality.py` | Scan tracked files for institutional terms and generic patterns. See [docs/neutrality.md](docs/neutrality.md). |
| `scripts/scan-secrets.py` | Scan tracked files for credential-like values and real addresses. |
| `scripts/scan-panel-brand.py`, `scripts/scan-panel-egress.py` | Check the panel identity and its outbound links. |
| `scripts/check-path.py` | Check which `python` the PATH resolves to and whether the user Scripts directory is on PATH. |
| `scripts/cleanup-global-deps.py` | List, and optionally uninstall, project dependencies from the global Python. Dry run by default. |

The neutrality scanner reads the local terms list from `NEUTRALITY_TERMS_FILE` (or `~/.neutrality/terms.txt`). Without a list it runs only the generic checks.

## Removed prototype

The v0 prototype (single FastAPI server with SQLite, push dispatch to workers, Streamlit Observatory, Redis, shell test scripts and the `node` aliases) is gone. [docs/removed-v0.md](docs/removed-v0.md) lists what was removed and what replaces each item.

## More documentation

- [docs/architecture.md](docs/architecture.md)
- [docs/operations.md](docs/operations.md)
- [docs/security-findings.md](docs/security-findings.md)
- [docs/decisions.md](docs/decisions.md)
- [docs/ROADMAP.md](docs/ROADMAP.md)
- [docs/TODOS.md](docs/TODOS.md)
- [docs/removed-v0.md](docs/removed-v0.md)
- [docs/rocket-api-contract.md](docs/rocket-api-contract.md)
- [docs/rocket-web-setup.md](docs/rocket-web-setup.md)
- [docs/outbound-connections.md](docs/outbound-connections.md)
- [docs/brand](docs/brand/README.md)
- [docs/neutrality.md](docs/neutrality.md)
- [SECURITY.md](SECURITY.md)
