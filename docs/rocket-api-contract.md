# Rocket ↔ Pleiades API contract

This document records which `pleiades-server` endpoints the Rocket client consumes, how each one behaves, and where the Rocket's expectations differ from the server's implementation.

## Sources read

| Source | Reference |
| --- | --- |
| Rocket client | `rocket/apps/app/src/app/lib/pleiades.ts` (read-only) |
| Rocket commit | `ac50eb9` (`git -C rocket rev-parse --short HEAD`) |
| Date read | 2026-12-02 |
| Server | `server/legacy/main.py`, `server/legacy/auth.py`, `server/governance/model_governance.py` (FastAPI, `version="1.0.0"`) |
| Legacy client (consulted) | `pleiades-harness/packages/core/src/server.ts` and `apps/desktop/src/main/serverConnector.ts` (the harness is being removed in task 12.2) |

The Rocket working tree was not modified. This document describes the contract as of the commit above. Re-check it when either side changes.

## Rocket client behavior

- Base URL: `apiBaseUrl` if set, otherwise `baseUrl` (same origin). It does not derive `api.<host>`.
- `http://` is accepted only for localhost, loopback, RFC 1918, link-local, `.local`/`.lan`/`.internal`-style suffixes and single-label hostnames. Everything else must be `https://`.
- Default timeout: 12 s (`AbortSignal.timeout`).
- Headers sent: `Accept: application/json`; `Authorization: Bearer <token>` when a token is set; `x-openwork-org-id` when an organization id is set; `Content-Type: application/json` when a body is sent.
- Inference goes through the OpenCode engine as an OpenAI-compatible provider (`@ai-sdk/openai-compatible`) with `baseURL = <apiBaseUrl>/v1`. The engine, not `pleiades.ts`, issues `POST /v1/chat/completions`.
- Error decoding: on a non-2xx response the client reads the JSON body's top-level `error` (string code), `message` and `details`, and throws `DenApiError(status, code, message, details)`.
- Status mapping (`getPleiadesStatus`): `401` with a code in the session-termination set (`unauthorized`, `invalid_session`, `session_expired`, `session_revoked`, `session_not_found`, `invalid_token`, `token_expired`, `token_revoked`) → `unauthorized`; `404` → `not-pleiades`; everything else (including network failure, status 0) → `unreachable`.

## Endpoints consumed

### `GET /v1/app-version` (discrimination)

| Item | Rocket expects | Server implements |
| --- | --- | --- |
| Auth | Bearer token if configured | None. The token is accepted and ignored. |
| Response | `{"server":"pleiades","version":"<non-empty>","minSupportedDesktop"?:"<string>"}` | `200 {"server":"pleiades","version":"1.0.0","minSupportedDesktop":"0.0.0"}` |

**Gateway (task 4.7):** implemented in `server/contract.py`, on the client port (4000) only. The other ports answer 404. The `x-openwork-org-id` header is accepted and ignored. The version comes from `server.contract.VERSION`, which a test keeps equal to `server/pyproject.toml` and to the compose image tag.

### `GET /health` (fallback discrimination)

| Item | Value |
| --- | --- |
| Method / path | `GET /health` |
| Auth | None |
| Parameters | None |
| Response 200 | `{"ok": true, "component": "pleiades-server", "version": "1.0.0"}` |
| Errors | None defined |

Rocket accepts it when `component` contains `pleiades` (case-insensitive), `version` is a non-empty string and `ok` is absent or `true`/`"true"`. It then synthesizes `{server:"pleiades", version}`. The server response satisfies this guard.

**Gateway (task 4.7):** `/health` answers `{"ok": true, "component": "pleiades-gateway", "version": "1.0.0"}` without authentication on all three ports (`GET` and `HEAD`), from `server/contract.py`, ahead of the gateway's own authenticated `/health`.

Flow in `checkPleiadesServer`: call `/v1/app-version`; on 404, or on a 200 that is not a Pleiades payload, call `/health`; a non-404 error from `/v1/app-version` (including 401 and network failure) propagates. With the gateway, `/v1/app-version` answers 200, so `/health` is no longer needed. The legacy server still returned 404 here.

### `GET /models` (model discovery)

| Item | Value |
| --- | --- |
| Method / path | `GET /models` |
| Auth | `Authorization: Bearer <token>`. The credential must be an Application API Key with scope `models:read`, or the Admin API Key. A Worker Token (or a legacy Node Token) is rejected. |
| Parameters | None |
| Response 200 | `{"data": [ModelEntry, ...]}` |
| Errors | `401 {"detail":{"error":"unauthorized"}}` (missing/invalid bearer); `403 {"detail":{"error":"forbidden"}}` (key lacks `models:read`); `403 {"detail":{"error":"invalid_credential_type","message":"..."}}` (Worker Token) |

`ModelEntry` fields: `model`, `model_name`, `display_name`, `status` (`approved` or `testing`), `active_safe_workers_count`, `active_safe_nodes_count` (same value, legacy name), `max_input_chars`, `max_output_chars`, `context_window_hint`, `default_timeout_seconds`. Only enabled models with at least one active, safe worker that shares them are returned, so the list can be empty.

Rocket's `normalizePleiadesModels` reads `models` or `data`, takes the id from `id`, `model` or `model_name`, and the name from `display_name` or `name`. The server shape (`data[].model`, `display_name`) is handled. Invalid payloads produce an empty list, never a throw.

### `POST /v1/chat/completions` (inference, via engine)

| Item | Value |
| --- | --- |
| Method / path | `POST /v1/chat/completions` |
| Auth | Application API Key with scope `chat:write`, or Admin API Key. A Worker Token (or a legacy Node Token) is rejected. |
| Request body | JSON. Required: `model` (string). `messages` is a list of `{role, content}`; the server flattens it into `"<role>: <content>"` lines joined by newlines. Optional: `session_id`, `stream`. Other OpenAI fields are stored as the raw payload and otherwise ignored. |
| Optional headers | `x-pleiades-async: true` (returns immediately), `x-pleiades-timeout-seconds: <int>` |
| Response 200 | OpenAI `chat.completion` object: `id` (job id), `object`, `created`, `model`, `choices[0].message.{role:"assistant",content}`, `finish_reason:"stop"`, `usage` (all zeros), plus a `pleiades` object (`job_id`, `worker_id`, `node_id`, `duration_ms`, `application_id`, `redacted`) |
| Async response | With `x-pleiades-async: true`: `{"job_id": "...", "status": "queued"}`, not a completion object |
| Streaming | With `"stream": true` the server waits for the full job, then replays it as SSE: one content chunk, one finish chunk, then `data: [DONE]`. This is not token streaming. |
| Errors | `401`/`403` as for `/models`; `504 {"detail":{"error":"job_timed_out"}}`; `422` from FastAPI if the body is not valid JSON; a missing `model` key raises `KeyError` and returns `500` |

`content` is always the answer produced for this request. The store, log and display switches govern only what the Server keeps and shows: `pleiades.redacted` is `true` when the Server did not keep a copy of the response (`PLEIADES_STORE_RESPONSES=false`, the default).

Related, not consumed by Rocket: `POST /chat` (non-OpenAI shape, rejects `stream`, returns `{job_id,status,response,worker_id,node_id,duration_ms}`). The legacy harness used this route.

## Divergences

1. **`GET /v1/app-version` is not implemented.** Rocket probes it first and falls back to `/health`, so this works but costs an extra request on every probe. Adding the route would make discrimination explicit and enable `minSupportedDesktop`.
2. **Error body shape.** The server raises `HTTPException(detail={"error": ...})`, and no exception handler is registered, so FastAPI serializes errors as `{"detail": {"error": "...", "message"?: "..."}}`. Rocket reads top-level `error`/`message`. Effects:
   - `code` is always `request_failed` and `message` is `Request failed with request_failed.` for server-originated errors.
   - A `401` never has a code in the session-termination set, so `getPleiadesStatus` returns `unreachable` instead of `unauthorized`.
   - Fix options: add a FastAPI exception handler that flattens `detail` to the top level, or make Rocket also read `payload.detail.error`. Either needs a decision from the owners.
   - Some errors are not objects at all (`404` for unknown routes returns `{"detail":"Not Found"}`; `422` returns a list in `detail`).
3. **`x-openwork-org-id` is ignored.** The server has no organization concept and does not read this header. It is harmless today (CORS allows all headers).
4. **Token type.** Rocket's single `token` field must hold an Application API Key (`models:read`, `chat:write`) or the Admin API Key. Worker Tokens (and legacy Node Tokens) are rejected with `403 invalid_credential_type`. The server's default key scopes are `chat:write,jobs:read,models:read,files:upload`.
5. **`/models` may be empty.** The server hides models without an active, safe, sharing worker. Rocket then builds a provider with no models.
6. **Streaming is simulated.** `stream: true` returns one content chunk after the job finishes. Rocket's engine will work but gets no incremental output. Token usage is always zero.
7. **Timeouts.** Rocket's 12 s default applies to `pleiades.ts` calls (`/health`, `/models`). Inference runs through the engine and is bound by the server's job timeout (504 `job_timed_out`), not by this value.
8. **Auth can be disabled.** With `PLEIADES_AUTH_ENABLED=false` every request is treated as admin and tokens are not checked.
9. **Malformed requests.** A `chat/completions` body without `model` yields a 500 instead of a 4xx.

## Added fields and the Transition_Period

The worker rename adds these fields. Rocket does not need them, and the old fields stay in every response during the Transition_Period, so existing clients keep working.

| Added | Where | Old field kept |
| --- | --- | --- |
| `worker_id` | `pleiades` object of `POST /v1/chat/completions`; `POST /chat` response | `node_id` |
| `active_safe_workers_count` | `ModelEntry` of `GET /models` | `active_safe_nodes_count` |

The worker routes also moved (`/worker/register`, `/worker/heartbeat`, `/worker/jobs/{id}/result`, `/worker/console-key`, `/worker/server-model-policy`, `GET /admin/workers`). The old routes stay as aliases and answer with `Deprecation: true`. `GET /health`, `GET /models` and `POST /v1/chat/completions` keep their paths and shape.

## Legacy harness client (reference only)

The harness `PleiadesServerClient` targeted the worker flow (then called node), not the Rocket flow: `POST /register`, `POST /node/console-key`, `POST /heartbeat` (Worker Token), `GET /models` and `POST /chat` (Application/Admin key), plus an unauthenticated `GET /health` probe. It decoded errors from `detail` (the server's real shape), which is the behavior Rocket lacks (divergence 2). It never called `/v1/app-version` or `/v1/chat/completions`, and it did not send `x-openwork-org-id`.
