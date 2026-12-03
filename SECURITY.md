# PLEIADES Security

## REDACTED by default

In the default configuration, PLEIADES keeps columns for the prompt, response, extracted text and raw payload, but it stores, logs and displays the literal value `REDACTED`. Real content is enabled only through explicit, separate variables for storage, logging and display.

## Credentials

- `PLEIADES_ADMIN_API_KEY`: server administration.
- `PLEIADES_NODE_TOKEN`: Node registration, heartbeat and operational results.
- Application API Keys: consumption of the inference API.

Application API Keys are not stored in plain text. The database keeps an HMAC-SHA256 hash and an operational prefix. The full key appears only once, when it is created.

## Node Token vs Application API Key

The Node Token never authorizes `/chat` or `/v1/chat/completions`. Even the Node's Prompt Console uses its own Application API Key, created automatically via `POST /node/console-key`, with consumer scopes.

In v0.1/v0.2, the Prompt Console key is stored in `~/.pleiades/node-config.json` with `0600` permissions on POSIX. This is a known limitation; the roadmap plans keychain, Credential Manager and Secret Service support.

## Model governance

PLEIADES uses a local Node whitelist and a central server whitelist. A model becomes available only when it is approved centrally and shared by a Node that is active, safe and has a recent heartbeat.

## Server ↔ Node

In v0.1, the server pushes over HTTP to `POST /local/execute`. Each Node receives a `local_api_shared_secret` at registration, and the server sends `Authorization: Bearer <local_api_shared_secret>`.

This strategy assumes a network where the server can reach the workstation. WAN/NAT scenarios are left for a future `PullQueueTransport`.

## Node ↔ Ollama

The Node accepts `OLLAMA_URL` only on `127.0.0.1` or `::1`, uses `httpx` with `trust_env=False`, checks `/api/tags`, tries to validate listeners and the process via `psutil`, and blocks execution when the runtime is not safe in strict mode.

These measures reduce obvious risks and accidental exposure. They do not protect against a full compromise of the workstation.
