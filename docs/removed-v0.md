# Removed v0 prototype

Task 18 of the `pleiades-gateway` spec removed the v0 prototype (ADR 9). This page lists what left the repository and what replaces each item. Git history keeps the old files.

The prototype server that already runs in production does not depend on this repository. It was not touched.

## Folders and files

| Removed | Replacement |
|---|---|
| `server/legacy/` (the v0 FastAPI server: SQLite, application keys, admin key, rate limit, worker routes, CLI) | The gateway in `gateway/` plus the extensions in `server/` (`auth/`, `provider/`, `scheduler/`, `quotas/`, `workers/`, `governance/`, `audit/`). Keys and budgets are the gateway's; the admin panel replaces the admin routes and the CLI. |
| `server/governance/model_governance.py`, `server/governance/model_filter.py` | The model catalog and allocation in `server/governance/` (`catalog.py`, `model_catalog.py`, `allocation.py`), managed in the panel. |
| `server/scheduler/jobs.py`, `dispatcher.py`, `scheduler.py`, `worker_selector.py`, `transport/` (HTTP push to `POST /local/execute`) | The job queue in PostgreSQL (`server/scheduler/queue.py`, `preemption.py`, `retry.py`) and the worker hub (`server/workers/hub.py`). Workers open an outbound WebSocket. |
| `server/workers/worker.py` (v0 worker routes) | `server/workers/registry.py`, `hub.py` and `protocol.py` (registration code, token, WebSocket protocol). |
| `server/privacy/sanitizer.py`, `server/logging_config.py` | `server/privacy/log_filter.py` and `content_logging.py`. |
| `server/Dockerfile`, `server/.dockerignore` | `deploy/Dockerfile.gateway`, which builds the gateway image with the server extensions. |
| `docker-compose.yml` (root) | `deploy/docker-compose.yml` (project `pleiades`: gateway, PostgreSQL, TLS proxy). |
| `pleiades-observatory/` (Streamlit dashboard) | The panel of the gateway, with the Pleiades screens. |
| `data/` (SQLite volume of the v0 server) | PostgreSQL in the `pleiades` compose project. The folder held only `.gitkeep`; no local data file existed. |
| `.env.example`, `.env.pilot.example` | `deploy/.env.example`. |
| `worker/cli/headless.py`, `local_api.py`, `desktop_ui.py`, `prompt_console.py`, `main.py` | `worker/cli/commands.py` and `agent.py` (`pleiades-worker run`). The worker listens on no port. |
| `worker/cli/config.py`, `executor.py`, `heartbeat.py`, `hardware.py`, `server_model_policy.py`, `sharing_policy.py`, `logging_config.py`, `sanitizer.py` | `worker/cli/agent.py`, `state.py`, `system_info.py`, `allocation.py` and `benchmark.py`. Sharing and allocation are set from the panel and `pleiades-worker sharing`. |
| `-Legacy` mode of `worker/install/pleiades-worker-start.ps1` | The single mode of the script: registration code, scheduled task `pleiades-worker`. |
| `scripts/start-node.sh`, `start-server.sh`, `start-worker.sh`, `stop.sh` | `docker compose -f deploy/docker-compose.yml up -d` and `down`; `pleiades-worker-start.ps1` and `worker/install/install.sh`. |
| `scripts/test-api-keys.sh`, `test-chat.sh`, `test-health.sh`, `test-model-governance.sh`, `test-models.sh`, `test-node-console.sh`, `test-ollama-security.sh`, `test-redaction.sh`, `test-worker-console.sh` | `scripts/e2e-*.py` (run between `scripts/e2e-stack.py up` and `down`) and the pytest suite. |
| `scripts/rotate-credentials.py`, `docs/credential-rotation.md` | Keys are issued and revoked in the panel. A worker is replaced with `pleiades-worker unregister` and a new registration code. Secrets of the stack live in `deploy/.env`. |
| `docs/manual-test-windows.md` | `docs/rocket-web-setup.md`, `deploy/README.md` and the worker section of the README. |
| v0 tests (`tests/server/test_api_keys.py`, `test_auth.py`, `test_env_fallback.py`, `test_legacy_*.py`, `test_migration.py`, `test_model_governance.py`, `test_rate_limit.py`, `test_runtime_tags.py`, `test_sanitizer.py`, `tests/integration/test_dispatch.py`, `tests/worker/test_executor_registry.py`, `test_heartbeat_executor.py`, `test_runtime_interface.py`, `test_worker_config.py`) | Tests of the new modules in `tests/unit/`, `tests/integration/`, `tests/property/` and `tests/worker/`, and `tests/unit/test_repository_structure.py`. |

## Redis

Redis was in the old compose file but no code used it. The `redis`, `rq` and `fakeredis` dependencies are gone from `server/pyproject.toml` and `server/requirements.txt`. Other packages used only by the prototype (`structlog`, `typer`, `pypdf`, `python-docx`, `pydantic-settings`, and `nicegui` and the local API stack in the worker) were removed from the two dependency files as well. The job queue is in PostgreSQL.

## Names and settings

| Removed | Replacement |
|---|---|
| The "node" aliases: `PLEIADES_NODE_TOKEN`, `NODE_NAME`, `PLEIADES_NODE_*`, `node-config.json`, `GET /admin/nodes`, `/node/*`, `node_id`, `node_name`, the `node_console` application type | "Worker" only: `worker-config.json` is replaced by the worker state in `PLEIADES_WORKER_HOME`; the panel lists workers. |
| `PLEIADES_ADMIN_API_KEY` | Panel sign-in by SSO. `PLEIADES_MASTER_KEY` stays for maintenance by command line. |
| `PLEIADES_WORKER_TOKEN` (shared token in the environment) | A per-worker token written by `pleiades-worker register`. |
| `PLEIADES_LOCAL_API_*`, `PLEIADES_ALLOWED_MODELS`, `PLEIADES_SHARE_ALL_MODELS` | `PLEIADES_WORKER_MODELS` and the allocation set in the panel. |
| Demo values: `PLEIADES_CREATE_DEMO_*`, `PLEIADES_DEMO_*`, the three placeholder credentials with the `demo-` prefix | None. No demo application or model is created. `scripts/scan-secrets.py` fails on these strings, and its allowlist of demo files is gone. |
| Legacy environment fallback (`~/.neutrality/legacy-env.json`) | None. Use the current variable names. |

## Not removed

The worker runtimes (`worker/runtimes/`), the runtime security checks (`worker/cli/security.py`) and the Dockerfile of the worker stay. The Dockerfile now starts `python -m cli run`.
