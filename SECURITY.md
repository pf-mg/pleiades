# PLEIADES Security

## No content stored by default

By default the gateway keeps no prompt or response in its spend logs. `PLEIADES_DEBUG_CONTENT_LOGGING=true` turns the storage on for debugging, and while it is on every panel page shows a fixed warning banner. Log output passes through a filter that removes keys and tokens.
## Credentials

- **Panel sign-in:** single sign-on only (OpenID Connect). The listed administrator e-mails get in. There is no user name and password.
- `PLEIADES_MASTER_KEY`: bearer key for maintenance by command line. It is not used to sign in to the panel.
- **Personal keys (`sk-...`)**: issued by Rocket Web to a signed-in user and validated by the gateway against `GET /api/v1/rocket/key-status`. They consume the inference API.
- **Service key of Rocket Web**: lets Rocket Web call the gateway on behalf of its users.
- **Worker token**: issued when a worker registers with a one-time registration code created in the panel. `pleiades-worker register` writes it to its own file, readable only by the current user, and never prints it. Rotating it means `unregister` and a new registration code.
- `PLEIADES_VLLM_API_KEY`: optional key the worker sends to its local vLLM runtime. It is never logged, reported or sent to the server.

Real values live only in the local `.env` files (`deploy/.env`), which Git ignores. `scripts/scan-secrets.py` fails on credential-like values and real addresses in tracked files.

## Worker token vs personal key

The worker token authorizes only the worker connection (registration, heartbeat, job events and results). It never authorizes an inference route. A key of one kind sent where the other is expected is rejected.
## Model governance

Administrators keep a model catalog and allocate models to workers in the panel. A model is offered to clients only when it is in the catalog and at least one active worker with a recent heartbeat serves it on a runtime reported as safe.
## Server ↔ Worker

The worker opens one outbound WebSocket to the gateway (port 4001 by default) and listens on no port, so the workstation needs no inbound firewall rule. The gateway never connects to a worker.
## Worker ↔ runtimes (Ollama and vLLM)

The Worker runs one adapter per runtime and checks each runtime separately. For both Ollama (`OLLAMA_URL`) and vLLM (`PLEIADES_VLLM_URL`, default `http://127.0.0.1:8001`), the Worker:

- accepts the URL only on `127.0.0.1` or `::1`;
- uses `httpx` with `trust_env=False`, so proxy settings are ignored;
- checks that the port listens only on loopback, using `psutil` when available;
- reports `safe_to_use` and its warnings per runtime to the server (`security.ollama`, `security.vllm`).

In strict mode the Worker blocks execution on a runtime that is not safe and announces no models for it. In warn-only mode it keeps serving and logs a warning on every heartbeat. The server dispatches only to workers whose runtime for the requested model is safe.

vLLM adds two rules. When `PLEIADES_VLLM_API_KEY` is set, the Worker sends it as a bearer token on every vLLM call, and a `401` or `403` is reported as `vllm_auth_failed`. When the key is not set, the Worker reports the warning `vllm_no_api_key`: vLLM stays usable in warn-only mode and is blocked in strict mode. If the process check cannot run, the Worker reports `process_check_unavailable` and applies the same rule as for Ollama.

On Windows, vLLM runs only through WSL2 or Docker. Keep its port bound to loopback in both cases.

These measures reduce obvious risks and accidental exposure. They do not protect against a full compromise of the workstation.
