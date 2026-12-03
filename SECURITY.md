# PLEIADES Security

## REDACTED by default

In the default configuration, PLEIADES keeps columns for the prompt, response, extracted text and raw payload, but it stores, logs and displays the literal value `REDACTED`. Real content is enabled only through explicit, separate variables for storage, logging and display.

## Credentials

- `PLEIADES_ADMIN_API_KEY`: server administration.
- `PLEIADES_WORKER_TOKEN`: Worker registration, heartbeat and operational results. The legacy name `PLEIADES_NODE_TOKEN` is still read during the Transition_Period and logs a deprecation warning that never includes the value.
- `PLEIADES_VLLM_API_KEY`: optional key the Worker sends to its local vLLM runtime. It is never logged, reported or sent to the server.
- Application API Keys: consumption of the inference API.

Application API Keys are not stored in plain text. The database keeps an HMAC-SHA256 hash and an operational prefix. The full key appears only once, when it is created.

## Worker Token vs Application API Key

The Worker Token never authorizes `/chat` or `/v1/chat/completions`. A Worker Token (or a legacy Node Token) sent to an inference route gets `403` with `invalid_credential_type`. Even the Worker's Prompt Console uses its own Application API Key, created automatically via `POST /worker/console-key`, with consumer scopes. The legacy route `POST /node/console-key` still works during the Transition_Period.

In v0.1/v0.2, the Prompt Console key is stored in `worker-config.json` with `0600` permissions on POSIX. The file lives in `~/.pleiades/` on Linux and in `%APPDATA%\Pleiades\` on Windows. A Worker that finds only the legacy `node-config.json` reads it and writes `worker-config.json` from then on. This is a known limitation; the roadmap plans keychain, Credential Manager and Secret Service support.

## Model governance

PLEIADES uses a local Worker whitelist and a central server whitelist. Both apply equally to every runtime (Ollama and vLLM). A model becomes available only when it is approved centrally and shared by a Worker that is active, has a recent heartbeat and reports the model's runtime as safe.

## Server ↔ Worker

In v0.1, the server pushes over HTTP to `POST /local/execute`. Each Worker receives a `local_api_shared_secret` at registration, and the server sends `Authorization: Bearer <local_api_shared_secret>`.

This strategy assumes a network where the server can reach the workstation. WAN/NAT scenarios are left for a future `PullQueueTransport`.

## Worker ↔ runtimes (Ollama and vLLM)

The Worker runs one adapter per runtime and checks each runtime separately. For both Ollama (`OLLAMA_URL`) and vLLM (`PLEIADES_VLLM_URL`, default `http://127.0.0.1:8001`), the Worker:

- accepts the URL only on `127.0.0.1` or `::1`;
- uses `httpx` with `trust_env=False`, so proxy settings are ignored;
- checks that the port listens only on loopback, using `psutil` when available;
- reports `safe_to_use` and its warnings per runtime in the heartbeat (`security.ollama`, `security.vllm`; `ollama_security` is kept as a legacy field).

In strict mode the Worker blocks execution on a runtime that is not safe and announces no models for it. In warn-only mode it keeps serving and logs a warning on every heartbeat. The server dispatches only to Workers whose runtime for the requested model is safe.

vLLM adds two rules. When `PLEIADES_VLLM_API_KEY` is set, the Worker sends it as a bearer token on every vLLM call, and a `401` or `403` is reported as `vllm_auth_failed`. When the key is not set, the Worker reports the warning `vllm_no_api_key`: vLLM stays usable in warn-only mode and is blocked in strict mode. If the process check cannot run, the Worker reports `process_check_unavailable` and applies the same rule as for Ollama.

On Windows, vLLM runs only through WSL2 or Docker. Keep its port bound to loopback in both cases.

These measures reduce obvious risks and accidental exposure. They do not protect against a full compromise of the workstation.
