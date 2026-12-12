# PLEIADES v0

Functional prototype for distributed governance of institutional LLM inference, using models that run on distributed workstations.

## What Pleiades 1.0.0 includes

The backbone provides:

- a unified Pleiades Server (Registry, Scheduler and Dispatcher in one FastAPI process);
- a headless Pleiades Worker that runs next to a local runtime, Ollama or vLLM;
- SQLite storage in `data/pleiades.db`;
- three separate credentials: Admin API Key, Worker Token and Application API Keys;
- a dual model whitelist (central and per Worker);
- HTTP push dispatch from the Server to the Worker at `POST /local/execute`.

## Terminology and legacy names

The component that runs next to the local runtime is called a **Worker** (formerly "node"). The folder is `worker`, the routes are `/worker/*` and `GET /admin/workers`, and the variables use the `PLEIADES_WORKER_*` and `WORKER_NAME` names.

The old names keep working during a transition period and log a deprecation warning: the `PLEIADES_NODE_*` and `NODE_NAME` variables, the routes `/register`, `/heartbeat`, `/jobs/{job_id}/result`, `/node/*` and `GET /admin/nodes`, the `node_id` and `node_name` fields, `node-config.json`, `scripts/start-node.sh` and `scripts/test-node-console.sh`. Responses carry both the new and the old fields. Use the new names in new setups. `.env.example` lists only the new ones.

## Ports

| Port | Component | What it serves |
|------|-----------|----------------|
| 8000 | Pleiades Server | Admin routes (`/admin/*`), application routes (`/v1/chat/completions`, `/models`, `/jobs`) and Worker routes (`/worker/*`) |
| 7842 | Pleiades Worker | The Worker's local API only (for example `GET /health`, `POST /local/execute`). The Server calls it to dispatch jobs |
| 11434 | Ollama | Local runtime, loopback only |
| 8001 | vLLM | Local runtime, loopback only |

Admin and application calls go to port 8000. Calling `/admin/workers` on port 7842 returns `{"detail":"Not Found"}`.

## Run

### Server (Docker Compose)

```bash
cp .env.example .env
docker compose up --build
```

PowerShell:

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Edit `.env` and set your own `PLEIADES_ADMIN_API_KEY` and `PLEIADES_WORKER_TOKEN` before exposing the Server. Never commit `.env`.

## Worker installation by platform

The Worker is a Python process. It needs Python 3.11 or newer, the repository, and at least one local runtime. Replace the placeholders with your values. Run each runtime bound to loopback only (`127.0.0.1`). The Worker rejects a runtime URL on any other host, and `PLEIADES_WORKER_RUNTIME=auto` probes both runtimes.

| Platform | Ollama | vLLM |
|----------|--------|------|
| Windows | Supported (primary target) | Only through WSL2 or Docker, reachable on loopback |
| Debian / Ubuntu | Supported | Supported |
| RHEL | Supported | Supported |

### Windows (Ollama)

1. Install Python 3.11 or newer and [Ollama for Windows](https://ollama.com/download).
2. Start Ollama bound to loopback and pull a model:

```powershell
$env:OLLAMA_HOST = "127.0.0.1:11434"
ollama serve
# In another terminal:
ollama pull <MODEL_NAME>
```

3. Install the Worker dependencies and start it. These commands are the PowerShell equivalent of `scripts/start-worker.sh`:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r worker/requirements.txt
cd worker
$env:PLEIADES_API_URL = "http://<SERVER_HOST>:8000"
$env:PLEIADES_WORKER_TOKEN = "<WORKER_TOKEN>"
$env:WORKER_NAME = "<WORKER_NAME>"
$env:PLEIADES_WORKER_RUNTIME = "ollama"
$env:PLEIADES_ALLOWED_MODELS = "<MODEL_NAME>"
python -m cli.headless
```

The Worker keeps its local configuration in `%APPDATA%\Pleiades\worker-config.json`.

**vLLM on Windows.** vLLM does not run natively on Windows. To use it, run vLLM inside WSL2 or Docker and publish it on `127.0.0.1:8001`. Then set `PLEIADES_WORKER_RUNTIME` to `auto` or `vllm` and `PLEIADES_VLLM_URL` to that address. The Worker logs this limitation when `vllm` is selected and the endpoint is unreachable.

For a step-by-step check on a Windows machine, follow [docs/manual-test-windows.md](docs/manual-test-windows.md).

### Debian and Ubuntu

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip
python3 -m venv .venv
source .venv/bin/activate
pip install -r worker/requirements.txt
```

Install and start a runtime (one or both):

```bash
# Ollama (loopback is the default bind)
curl -fsSL https://ollama.com/install.sh | sh
OLLAMA_HOST=127.0.0.1:11434 ollama serve &
ollama pull <MODEL_NAME>

# vLLM (needs a supported GPU and driver)
pip install vllm
vllm serve <MODEL_NAME> --host 127.0.0.1 --port 8001 --api-key <VLLM_API_KEY>
```

Start the Worker:

```bash
PLEIADES_API_URL=http://<SERVER_HOST>:8000 \
PLEIADES_WORKER_TOKEN=<WORKER_TOKEN> \
WORKER_NAME=<WORKER_NAME> \
PLEIADES_WORKER_RUNTIME=auto \
PLEIADES_VLLM_API_KEY=<VLLM_API_KEY> \
PLEIADES_ALLOWED_MODELS=<MODEL_NAME> \
scripts/start-worker.sh
```

The Worker keeps its local configuration in `~/.pleiades/worker-config.json`.

### RHEL

```bash
sudo dnf install -y python3 python3-pip
python3 -m venv .venv
source .venv/bin/activate
pip install -r worker/requirements.txt
```

Install the runtimes with the same commands as on Debian and Ubuntu (Ollama install script, `pip install vllm`, `vllm serve ... --host 127.0.0.1`). Start the Worker with the same command as above.

### Runtime variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `PLEIADES_WORKER_RUNTIME` | `auto` | `auto`, `ollama` or `vllm`. Any other value stops the Worker at startup. In `auto` the Worker probes both runtimes and activates each one that answers. |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Ollama endpoint. |
| `PLEIADES_VLLM_URL` | `http://127.0.0.1:8001` | vLLM endpoint (OpenAI-compatible API). |
| `PLEIADES_VLLM_API_KEY` | unset | Sent as `Authorization: Bearer <key>` to vLLM. Never logged or sent to the Server. Without it, vLLM is flagged `vllm_no_api_key`. |
| `PLEIADES_WORKER_RUNTIME_PREFERENCE` | `ollama,vllm` | Precedence when the same model name is served by both runtimes. The name is announced once, with the runtime that comes first. |

Each announced model carries a runtime tag (`ollama` or `vllm`), visible in the administrative listings. Without any available runtime the Worker still registers, announces no models and probes again at every heartbeat. `PLEIADES_ALLOWED_MODELS` and the central whitelist apply to both runtimes in the same way.

### Worker (headless), other options

`PLEIADES_ALLOWED_MODELS` is the Worker's local whitelist, a comma-separated list. `scripts/start-worker.sh` runs `python -m cli.headless` from `worker`.

### Server in Docker, Worker on the host

When the Server runs in a container, the URL the Worker announces must be reachable from inside that container.

- `PLEIADES_LOCAL_API_BIND` sets the address where the Worker listens.
- `PLEIADES_LOCAL_API_PORT` sets the port (default `7842`).
- `PLEIADES_LOCAL_API_URL` sets the URL the Server registers and uses to call the Worker. If it is not set, the Worker announces `http://{PLEIADES_LOCAL_API_BIND}:{PLEIADES_LOCAL_API_PORT}`.

POSIX:

```bash
PLEIADES_LOCAL_API_BIND=0.0.0.0 \
PLEIADES_LOCAL_API_URL=http://host.docker.internal:7842 \
python -m cli.headless
```

PowerShell, Worker on another machine (use that machine's address):

```powershell
$env:PLEIADES_LOCAL_API_BIND = "0.0.0.0"
$env:PLEIADES_LOCAL_API_PORT = "7842"
$env:PLEIADES_LOCAL_API_URL = "http://<WORKSTATION_HOST>:7842"
python -m cli.headless
```

## Credentials

| Credential | Used for | Variable |
|------------|----------|----------|
| Admin API Key | `/admin/*` routes and the CLI | `PLEIADES_ADMIN_API_KEY` |
| Worker Token | Worker registration and heartbeat | `PLEIADES_WORKER_TOKEN` (old name: `PLEIADES_NODE_TOKEN`) |
| Application API Key | `/v1/chat/completions`, `/models`, `/jobs` | created per application |

Using a Worker Token for inference returns `invalid_credential_type`. Application keys are stored only as HMAC-SHA256 in the database.

To rotate the Worker Token and Admin API Key, see [docs/credential-rotation.md](docs/credential-rotation.md).

## API examples

All examples call the Server on port 8000 and use placeholders. Never paste real keys into shared files.

```bash
ADMIN="<ADMIN_API_KEY>"

# Registered Workers and existing applications
curl http://127.0.0.1:8000/admin/workers -H "Authorization: Bearer $ADMIN"
curl http://127.0.0.1:8000/admin/applications -H "Authorization: Bearer $ADMIN"

# Create an application. The response contains its application_id.
curl -X POST http://127.0.0.1:8000/admin/applications \
  -H "Authorization: Bearer $ADMIN" \
  -H "Content-Type: application/json" \
  -d '{"name":"demo-app","owner_id":"acme","system_id":"demo-app"}'

# Create an Application API Key. The response contains api_key in clear text, once.
APP_ID="app-xxxxxxxxxxxx"
curl -X POST "http://127.0.0.1:8000/admin/applications/$APP_ID/keys" \
  -H "Authorization: Bearer $ADMIN" \
  -H "Content-Type: application/json" \
  -d '{"scopes":"chat:write,jobs:read,models:read,files:upload"}'

# Models detected by the Workers, then approve one in the central whitelist
curl http://127.0.0.1:8000/admin/models/detected -H "Authorization: Bearer $ADMIN"
curl -X POST http://127.0.0.1:8000/admin/models/whitelist \
  -H "Authorization: Bearer $ADMIN" \
  -H "Content-Type: application/json" \
  -d '{"model_name":"qwen2.5:14b","display_name":"Qwen 2.5 14B","status":"approved","is_enabled":true}'
```

With the Application API Key:

```bash
APP_KEY="<APP_API_KEY>"

# Models available to applications
curl http://127.0.0.1:8000/models -H "Authorization: Bearer $APP_KEY"

# Chat completion
curl -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H "Authorization: Bearer $APP_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"qwen2.5:14b","messages":[{"role":"user","content":"Explain PLEIADES in one sentence."}],"session_id":"demo-session"}'

# Jobs of the application
curl http://127.0.0.1:8000/jobs -H "Authorization: Bearer $APP_KEY"
```

A demo application is created on first boot when `PLEIADES_CREATE_DEMO_APPLICATION=true`.

## Privacy by default

The columns `prompt`, `response`, `file_text`, `raw_payload`, `raw_request` and `raw_response` exist in the schema. By default they store the literal `REDACTED`. Storage, logging and display are controlled independently by the `PLEIADES_STORE_*`, `PLEIADES_LOG_*` and `PLEIADES_DISPLAY_*` variables. `.env.pilot.example` shows a pilot configuration with controlled prompt and response storage.

## Model governance

A model appears in `GET /models` only when all of these hold:

1. it is approved in the central whitelist;
2. it is in the local whitelist of at least one Worker;
3. that Worker is active;
4. the runtime that serves the model on that Worker is safe (loopback only);
5. that Worker's heartbeat is recent.

## CLI

```bash
PLEIADES_ADMIN_API_KEY=<ADMIN_API_KEY> python -m server.legacy.cli app create --owner acme --system-id demo-app demo-app
PLEIADES_ADMIN_API_KEY=<ADMIN_API_KEY> python -m server.legacy.cli key create app-id
PLEIADES_ADMIN_API_KEY=<ADMIN_API_KEY> python -m server.legacy.cli model approve qwen2.5:14b --display "Qwen 2.5 14B"
```

## Demo walkthrough

1. Start the central plane with `docker compose up --build`.
2. Start a headless Worker (see [Worker installation by platform](#worker-installation-by-platform) or `scripts/start-worker.sh`).
3. Confirm registration with `GET /admin/workers` using the Admin API Key.
4. Confirm that the application `pleiades-worker-console-{worker_name}` was created automatically in `GET /admin/applications`.
5. Confirm the detected models, with their runtime tag, in `GET /admin/models/detected`.
6. Approve models with `POST /admin/models/whitelist` or the CLI.
7. Check that `GET /models` returns only models approved centrally and shared by an active Worker with a safe runtime.
8. Send a prompt with an Application API Key to `/v1/chat/completions`.
9. Try the Worker Token on `/chat` and observe `invalid_credential_type`.
10. List jobs with `GET /jobs` and confirm that `prompt`, `response`, `file_text` and `raw_payload` are `REDACTED`.
11. Restart with `.env.pilot.example` to demonstrate controlled storage and display of prompts and responses.
12. Run `docker compose --profile observatory up` to open the basic Streamlit Observatory.

## Scripts

Run the shell scripts from the repository root.

| Script | Purpose |
|--------|---------|
| `scripts/start-server.sh` | Start the Server. |
| `scripts/start-worker.sh` | Start a headless Worker from `worker`. |
| `scripts/stop.sh` | Stop the running services. |
| `scripts/test.sh` | Run the test suite with `uv`. |
| `scripts/test-health.sh` | Check the Server health endpoint. |
| `scripts/test-models.sh` | Check the model listing. |
| `scripts/test-chat.sh` | Send a chat completion. |
| `scripts/test-api-keys.sh` | Exercise Application API Keys and credential types. |
| `scripts/test-model-governance.sh` | Exercise the dual model whitelist. |
| `scripts/test-worker-console.sh` | Exercise the Worker console application. |
| `scripts/test-ollama-security.sh` | Check Ollama exposure and Worker security. |
| `scripts/test-redaction.sh` | Confirm sensitive columns are `REDACTED`. |
| `scripts/scan-neutrality.py` | Scan tracked files for institutional terms and generic patterns. See [docs/neutrality.md](docs/neutrality.md). |
| `scripts/scan-secrets.py` | Scan the repository for credential-like values and real addresses. |
| `scripts/rotate-credentials.py` | Rotate the Worker Token and Admin API Key on the production server. |
| `scripts/check-path.py` | Check which `python` the PATH resolves to and whether the user Scripts directory is on PATH. |
| `scripts/cleanup-global-deps.py` | List, and optionally uninstall, project dependencies from the global Python. Dry run by default. |

The old script names `scripts/start-node.sh` and `scripts/test-node-console.sh` remain as wrappers that print a deprecation warning and run the new script.

## Tests

Tests use [uv](https://docs.astral.sh/uv/getting-started/installation/) and run with mocks, `ASGITransport` and simulated runtime servers. They need no real Redis, GPU, Ollama or vLLM.

POSIX:

```bash
scripts/test.sh
```

PowerShell:

```powershell
uv venv --allow-existing
uv pip install -r server/requirements.txt -r worker/requirements.txt --group server/pyproject.toml:dev --group worker/pyproject.toml:dev -r scripts/requirements-tools.txt
uv run pytest -W error -v
uv run python scripts/scan-neutrality.py
```

The Server code is imported as the `server` package from the repository root, and the Worker code as the top-level `cli` and `runtimes` packages from `worker/`. `pytest.ini` puts both on the import path, so one `pytest` run covers `tests/server`, `tests/integration` and `tests/worker`.

Dependencies are declared in `server/pyproject.toml` and `worker/pyproject.toml`. `server/requirements.txt` and `worker/requirements.txt` are compiled from them for the Docker images (`uv pip compile pyproject.toml -o requirements.txt --python-version 3.11`).

The neutrality scanner reads the local terms list from `NEUTRALITY_TERMS_FILE` (or `~/.neutrality/terms.txt`). Without a list it runs only the generic checks. See [docs/neutrality.md](docs/neutrality.md).

## Current limitations

No Alembic, no SSE, no mandatory local gateway, no corporate IAM and no sophisticated load balancing. The Prompt Console and Observatory are v0.2: integration points and a basic Streamlit dashboard exist behind the `observatory` profile.

## More documentation

- [docs/ROADMAP.md](docs/ROADMAP.md)
- [docs/architecture.md](docs/architecture.md)
- [docs/decisions.md](docs/decisions.md)
- [docs/TODOS.md](docs/TODOS.md)
- [docs/credential-rotation.md](docs/credential-rotation.md)
- [docs/manual-test-windows.md](docs/manual-test-windows.md)
- [docs/rocket-api-contract.md](docs/rocket-api-contract.md)
- [docs/outbound-connections.md](docs/outbound-connections.md)
- [docs/brand](docs/brand/README.md)
- [docs/neutrality.md](docs/neutrality.md)
- [SECURITY.md](SECURITY.md)
