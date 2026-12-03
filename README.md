# PLEIADES v0

Functional prototype for distributed governance of institutional LLM inference, using models that run on distributed workstations.

## What v0 includes

The v0.1 backbone provides:

- a unified Pleiades Server (Registry, Scheduler and Dispatcher in one FastAPI process);
- a headless Pleiades Node that runs next to a local Ollama;
- SQLite storage in `data/pleiades.db`;
- three separate credentials: Admin API Key, Node Token and Application API Keys;
- a dual model whitelist (central and per Node);
- HTTP push dispatch from the Server to the Node at `POST /local/execute`.

## Ports

| Port | Component | What it serves |
|------|-----------|----------------|
| 8000 | Pleiades Server | Admin routes (`/admin/*`), application routes (`/v1/chat/completions`, `/models`, `/jobs`) and Node registration |
| 7842 | Pleiades Node | The Node's local API only (for example `GET /health`, `POST /local/execute`). The Server calls it to dispatch jobs |

Admin and application calls go to port 8000. Calling `/admin/nodes` on port 7842 returns `{"detail":"Not Found"}`.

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

Edit `.env` and set your own `PLEIADES_ADMIN_API_KEY` and `PLEIADES_NODE_TOKEN` before exposing the Server. Never commit `.env`.

### Node (headless)

Run the Node on a workstation with a local Ollama. Replace the placeholders with your values.

POSIX:

```bash
cd pleiades-node
PLEIADES_API_URL=http://<SERVER_IP>:8000 \
PLEIADES_NODE_TOKEN=<NODE_TOKEN> \
PLEIADES_ALLOWED_MODELS=qwen3.5:4b,llama3.2:3b,qwen3.5:9b \
python -m app.headless
```

PowerShell:

```powershell
cd pleiades-node
$env:PLEIADES_API_URL = "http://<SERVER_IP>:8000"
$env:PLEIADES_NODE_TOKEN = "<NODE_TOKEN>"
$env:PLEIADES_ALLOWED_MODELS = "qwen3.5:4b,llama3.2:3b,qwen3.5:9b"
python -m app.headless
```

`PLEIADES_ALLOWED_MODELS` is the Node's local whitelist, a comma-separated list. `scripts/start-node.sh` runs the same command from `pleiades-node`.

### Server in Docker, Node on the host

When the Server runs in a container, the URL the Node announces must be reachable from inside that container.

- `PLEIADES_LOCAL_API_BIND` sets the address where the Node listens.
- `PLEIADES_LOCAL_API_PORT` sets the port (default `7842`).
- `PLEIADES_LOCAL_API_URL` sets the URL the Server registers and uses to call the Node. If it is not set, the Node announces `http://{PLEIADES_LOCAL_API_BIND}:{PLEIADES_LOCAL_API_PORT}`.

POSIX:

```bash
PLEIADES_LOCAL_API_BIND=0.0.0.0 \
PLEIADES_LOCAL_API_URL=http://host.docker.internal:7842 \
python -m app.headless
```

PowerShell, Node on another machine (use that machine's address):

```powershell
$env:PLEIADES_LOCAL_API_BIND = "0.0.0.0"
$env:PLEIADES_LOCAL_API_PORT = "7842"
$env:PLEIADES_LOCAL_API_URL = "http://<WORKSTATION_IP>:7842"
python -m app.headless
```

## Credentials

| Credential | Used for | Variable |
|------------|----------|----------|
| Admin API Key | `/admin/*` routes and the CLI | `PLEIADES_ADMIN_API_KEY` |
| Node Token | Node registration and heartbeat | `PLEIADES_NODE_TOKEN` |
| Application API Key | `/v1/chat/completions`, `/models`, `/jobs` | created per application |

Using a Node Token for inference returns `invalid_credential_type`. Application keys are stored only as HMAC-SHA256 in the database.

To rotate the Node Token and Admin API Key, see [docs/credential-rotation.md](docs/credential-rotation.md).

## API examples

All examples call the Server on port 8000 and use placeholders. Never paste real keys into shared files.

```bash
ADMIN="<ADMIN_API_KEY>"

# Registered Nodes and existing applications
curl http://127.0.0.1:8000/admin/nodes -H "Authorization: Bearer $ADMIN"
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

# Models detected by the Nodes, then approve one in the central whitelist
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
2. it is in the local whitelist of at least one Node;
3. that Node is active;
4. that Node is secure;
5. that Node's heartbeat is recent.

## CLI

```bash
cd pleiades-server
PLEIADES_ADMIN_API_KEY=<ADMIN_API_KEY> python -m app.cli app create --owner acme --system-id demo-app demo-app
PLEIADES_ADMIN_API_KEY=<ADMIN_API_KEY> python -m app.cli key create app-id
PLEIADES_ADMIN_API_KEY=<ADMIN_API_KEY> python -m app.cli model approve qwen2.5:14b --display "Qwen 2.5 14B"
```

## Demo walkthrough

1. Start the central plane with `docker compose up --build`.
2. Start a headless Node (see [Node](#node-headless) or `scripts/start-node.sh`).
3. Confirm registration with `GET /admin/nodes` using the Admin API Key.
4. Confirm that the application `pleiades-node-console-{node_name}` was created automatically in `GET /admin/applications`.
5. Confirm the detected models in `GET /admin/models/detected`.
6. Approve models with `POST /admin/models/whitelist` or the CLI.
7. Check that `GET /models` returns only models approved centrally and shared by an active, secure Node.
8. Send a prompt with an Application API Key to `/v1/chat/completions`.
9. Try the Node Token on `/chat` and observe `invalid_credential_type`.
10. List jobs with `GET /jobs` and confirm that `prompt`, `response`, `file_text` and `raw_payload` are `REDACTED`.
11. Restart with `.env.pilot.example` to demonstrate controlled storage and display of prompts and responses.
12. Run `docker compose --profile v0.2 up` to open the basic Streamlit Observatory.

## Scripts

Run the shell scripts from the repository root.

| Script | Purpose |
|--------|---------|
| `scripts/start-server.sh` | Start the Server. |
| `scripts/start-node.sh` | Start a headless Node from `pleiades-node`. |
| `scripts/stop.sh` | Stop the running services. |
| `scripts/test.sh` | Run the test suite with `uv`. |
| `scripts/test-health.sh` | Check the Server health endpoint. |
| `scripts/test-models.sh` | Check the model listing. |
| `scripts/test-chat.sh` | Send a chat completion. |
| `scripts/test-api-keys.sh` | Exercise Application API Keys and credential types. |
| `scripts/test-model-governance.sh` | Exercise the dual model whitelist. |
| `scripts/test-node-console.sh` | Exercise the Node console application. |
| `scripts/test-ollama-security.sh` | Check Ollama exposure and Node security. |
| `scripts/test-redaction.sh` | Confirm sensitive columns are `REDACTED`. |
| `scripts/scan-neutrality.py` | Scan tracked files for institutional terms and generic patterns. See [docs/neutrality.md](docs/neutrality.md). |
| `scripts/scan-secrets.py` | Scan the repository for credential-like values and real addresses. |
| `scripts/rotate-credentials.py` | Rotate the Node Token and Admin API Key on the production server. |
| `scripts/check-path.py` | Check which `python` the PATH resolves to and whether the user Scripts directory is on PATH. |
| `scripts/cleanup-global-deps.py` | List, and optionally uninstall, project dependencies from the global Python. Dry run by default. |

## Tests

Tests use [uv](https://docs.astral.sh/uv/getting-started/installation/) and run with mocks and `ASGITransport`. They need no real Redis or Ollama.

POSIX:

```bash
scripts/test.sh
```

PowerShell:

```powershell
uv venv --allow-existing
uv pip install -r pleiades-server/requirements-dev.txt -r pleiades-node/requirements-dev.txt
$env:PYTHONPATH = "pleiades-server;pleiades-node"
uv run pytest -v
uv run python scripts/scan-neutrality.py
```

The neutrality scanner reads the local terms list from `NEUTRALITY_TERMS_FILE` (or `~/.neutrality/terms.txt`). Without a list it runs only the generic checks. See [docs/neutrality.md](docs/neutrality.md).

## v0 limitations

No Alembic, no SSE, no mandatory local gateway, no corporate IAM and no sophisticated load balancing. The Prompt Console and Observatory are v0.2: integration points and a basic Streamlit dashboard exist behind the `v0.2` profile.

## More documentation

- [docs/ROADMAP.md](docs/ROADMAP.md)
- [docs/architecture.md](docs/architecture.md)
- [docs/decisions.md](docs/decisions.md)
- [docs/TODOS.md](docs/TODOS.md)
- [docs/credential-rotation.md](docs/credential-rotation.md)
- [docs/rocket-api-contract.md](docs/rocket-api-contract.md)
- [docs/infraestrutura.md](docs/infraestrutura.md)
- [docs/brand](docs/brand/README.md)
- [docs/neutrality.md](docs/neutrality.md)
- [SECURITY.md](SECURITY.md)
