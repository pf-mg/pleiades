# Rocket ↔ Pleiades API contract

This document records the routes of the Pleiades gateway that the Rocket clients consume, how each one behaves, and where the clients' expectations still differ from the gateway. Any change to a route or format listed here updates this document in the same commit (Requirement 6.8).

## Sources read

| Source | Reference |
| --- | --- |
| Rocket Desktop client | `rocket/apps/app/src/app/lib/pleiades.ts` (read-only), commit `0cab52c` |
| Rocket Web | `rocket-web` (Open WebUI v0.6.5 fork, read-only), commit `92ac982`: `backend/open_webui/routers/openai.py`, `backend/open_webui/config.py`, `docker-compose.yaml` |
| Gateway | `server/app.py` (`CLIENT_ROUTES`), `server/contract.py`, `server/errors.py`, `server/auth/custom_auth.py`, `server/governance/model_catalog.py`, `server/quotas/limits.py`, `server/workers/personal.py`, `server/provider/` |
| Date read | 2026-12-12 |

Neither client repository was modified. Rocket Web setup is in [rocket-web-setup.md](operations.md#connect-rocket-web). Pending client work is in [rocket-desktop-followups.md](TODO.md#rocket-clients).

## Clients and credentials

| Client | Credential | Identity |
| --- | --- | --- |
| Rocket Web | Service key (`PLEIADES_ROCKET_WEB_SERVICE_KEY`), accepted only from `PLEIADES_ROCKET_WEB_ADDRESSES` | The e-mail in `X-OpenWebUI-User-Email` (sent with `ENABLE_FORWARD_USER_INFO_HEADERS=true`) |
| Rocket Desktop | Personal key (`sk-...`) generated in Rocket Web | The e-mail that `GET /api/v1/rocket/key-status` of Rocket Web returns for the key. Successful results are cached for `PLEIADES_KEY_CACHE_SECONDS` (default 60) by hash, never in clear |

Both credentials go in `Authorization: Bearer <key>`. Usage from both clients is counted against the same e-mail. The client API is served only on the client port (`PLEIADES_PORT`, default 4000). The worker port and the admin port answer `404 not_found` to these routes. Virtual keys and the master key of the gateway are not accepted on the client port.

## Rocket Desktop client behavior

- Base URL: `apiBaseUrl` if set, otherwise `baseUrl` (same origin). It does not derive `api.<host>`.
- `http://` is accepted only for localhost, loopback, RFC 1918, link-local, `.local`/`.lan`/`.internal`-style suffixes and single-label hostnames. Everything else must be `https://`.
- Default timeout: 12 s (`AbortSignal.timeout`) for the calls in `pleiades.ts`.
- Headers sent: `Accept: application/json`, `Authorization: Bearer <token>` when a token is set, `x-openwork-org-id` when an organization id is set, and `Content-Type: application/json` when a body is sent.
- Inference goes through the OpenCode engine as an OpenAI-compatible provider (`@ai-sdk/openai-compatible`) with `baseURL = <apiBaseUrl>/v1`. The engine issues `POST /v1/chat/completions` and reads errors in the OpenAI format.
- Error decoding in `pleiades.ts`: on a non-2xx response it reads the top-level `error` (string code), `message` and `details` and throws `DenApiError(status, code, message, details)`.
- Status mapping (`getPleiadesStatus`): `401` with a code in the session-termination set (which includes `invalid_token` and `unauthorized`) is `unauthorized`, `404` is `not-pleiades`, and everything else (including network failure) is `unreachable`.

## Routes

### `GET /v1/app-version`

| Item | Value |
| --- | --- |
| Auth | None. A bearer token and `x-openwork-org-id` are accepted and ignored. |
| Response 200 | `{"server":"pleiades","version":"1.0.0","minSupportedDesktop":"0.0.0"}` |

The version comes from `server.contract.VERSION`, which a test keeps equal to `server/pyproject.toml` and to the compose image tag. Rocket Desktop probes this route first, so `/health` is no longer needed for discrimination.

### `GET /health`

| Item | Value |
| --- | --- |
| Auth | None, on all three ports (`GET` and `HEAD`) |
| Response 200 | `{"ok": true, "component": "pleiades-gateway", "version": "1.0.0"}` |

Rocket Desktop accepts it as a fallback because `component` contains `pleiades` and `version` is not empty.

### `GET /v1/models` and `GET /models`

| Item | Value |
| --- | --- |
| Auth | Service key with the e-mail header, or personal key |
| Response 200 | `{"object":"list","data":[ModelItem, ...]}` |
| Errors | `401 invalid_token`, `403 account_pending`, `403 forbidden_origin`, `503 identity_unavailable` (flat format) |

`ModelItem` is `{"id", "object":"model", "created", "owned_by":"pleiades", "pleiades":{"multiplier": <number>}}`. Both paths answer the same list for the caller, in this order:

1. `auto`, always first, with multiplier `1`.
2. Each cluster model the caller may use that has at least one healthy worker offering it, with the multiplier of its model profile.
3. For the owner of a personal worker only, `minha-gpu/<model>` for each model of that worker while it is healthy, with multiplier `0`.

Rocket Desktop's `normalizePleiadesModels` reads `data[].id`, so it handles this shape. Rocket Web lists the same items in its model selector.

### `POST /v1/chat/completions` (also `POST /chat/completions`)

| Item | Value |
| --- | --- |
| Auth | Service key with the e-mail header, or personal key |
| Request | OpenAI chat completions body. `model` is required. `messages` and these parameters reach the worker: `temperature`, `top_p`, `max_tokens`, `max_completion_tokens`, `stop`, `seed`, `presence_penalty`, `frequency_penalty`, `response_format`, `tools`, `tool_choice`, `reasoning_effort` |
| Optional header | `x-pleiades-session-id`: with `auto`, keeps the model chosen for the pair (e-mail, session) for 30 minutes |
| Response 200 | OpenAI `chat.completion`. `message.reasoning_content` is present when the runtime produced reasoning. `usage` has the real `prompt_tokens` and `completion_tokens`, plus `usage.pleiades.weighted_tokens` |
| Streaming | `"stream": true` sends the pieces as the worker generates them (SSE, ending with `data: [DONE]`). With `stream_options.include_usage`, the last chunk carries `usage` with `pleiades.weighted_tokens` |
| Response header | `x-pleiades-routed-model`: the real model chosen when the request asked for `auto` |

**Auto.** For `model: "auto"` Pleiades classifies the request locally (no external call, no content stored) into a tier from 1 to 4 and picks the available model of the lowest tier that reaches it and has the needed capabilities (`vision` for images, `tools` when the body has `tools`). The response `model` field and `x-pleiades-routed-model` carry the real model. Without a model at the tier it takes the nearest tier below.

**Multiplier.** Each request counts `(prompt_tokens + completion_tokens) * weight` against the quota of the e-mail. The weight is `0` when the job runs on the caller's own worker (`minha-gpu/<model>`, or `auto` that landed on the caller's own worker), `1` for `auto`, and the model multiplier shown in `/v1/models` otherwise. The result is `usage.pleiades.weighted_tokens`.

**Minha_GPU.** `minha-gpu/<model>` runs only on the personal worker of the caller. When that worker is not available the request fails with `503 own_worker_unavailable` and is never sent to another worker.

### `GET /v1/pleiades/quota`

| Item | Value |
| --- | --- |
| Auth | Service key with the e-mail header, or personal key |
| Response 200 | `{"email", "unit":"weighted_tokens", "timezone", "windows": {"5h"|"week"|"month": {"used", "limit", "remaining", "exceeded", "window_start"}}}`. `limit` and `remaining` are `null` when the window has no limit |

### `POST /v1/pleiades/workers/registration-code`

| Item | Value |
| --- | --- |
| Auth | Personal key (or service key with the e-mail header) |
| Response 201 | `{"code", "expires_at", "owner_email"}`: a one-time code that registers a personal worker owned by the caller. The owner is the e-mail of the key, never a field of the body |

The worker uses the code with `pleiades-worker register`. After that, its models appear as `minha-gpu/<model>` for the owner.

## Errors

Chat routes (`/v1/chat/completions`, `/chat/completions`) answer in the OpenAI format, which the OpenCode engine and Rocket Web read:

```json
{"error": {"message": "The job did not finish in time.", "type": "server_error", "code": "job_timed_out"}}
```

Every other route answers in the flat format that `pleiades.ts` reads:

```json
{"error": "invalid_token", "message": "Invalid API key.", "details": {}}
```

| Situation | Status | Code |
| --- | --- | --- |
| Personal key refused by Rocket Web | 401 | `invalid_token` |
| Account pending in Rocket Web | 403 | `account_pending` |
| Rocket Web down or slow while validating a key | 503 | `identity_unavailable` |
| Service key from an address not allowed, or without the e-mail header | 403 | `forbidden_origin` |
| Route not served on this port | 404 | `not_found` |
| `model` missing | 400 | `missing_model` |
| Model not available, or no worker offers it | 404 | `model_not_available` |
| Quota exceeded with no idle hardware (`PLEIADES_OVER_QUOTA_MODE=reject`) | 429 with `Retry-After` | `quota_exceeded` |
| Low-priority wait over the quota ran out (`PLEIADES_OVER_QUOTA_MODE=wait`) | 429 with `Retry-After` | `quota_wait_timeout` |
| The job failed on the first run and on its three retries | 502 | `max_retries_exceeded` |
| The job did not finish within `PLEIADES_JOB_TIMEOUT_SECONDS` (default 600) | 504 | `job_timed_out` |
| The worker was lost and the job ended without a retry | 502 | `worker_lost` |
| The caller's own worker is not available for `minha-gpu/<model>` | 503 | `own_worker_unavailable` |
| Internal error | 500 | `internal_error`, with no internal detail in the body |

The provider errors (`quota_wait_timeout`, `max_retries_exceeded`, `job_timed_out`, `worker_lost`, `own_worker_unavailable`) carry their code as data from the provider to the error handler (`provider_specific_fields.pleiades_code`), never parsed from the message text. Their `message` is a fixed text from `server/errors.py`. A lost worker is a retryable failure: the job goes back to the queue (after 10, 30 and 90 s) and usually ends as `max_retries_exceeded` when every attempt fails. When a stream fails before its first piece, the client gets the HTTP status and body above. When it fails after the first piece, the status is already `200` and the gateway ends the stream with an SSE event that carries the `error` object.

Rocket Desktop maps `401 invalid_token` to `unauthorized` and every other error to `unreachable`. `scripts/e2e-provider-errors.py`, `scripts/e2e-quota-admission.py` and `scripts/e2e-personal-worker.py` check the provider errors on the local stack.

## Remaining divergences

1. **`x-openwork-org-id` is ignored.** Pleiades has no organization concept. The header is accepted on every client route.
2. **Desktop status mapping.** `getPleiadesStatus` reports `unreachable` for `403 account_pending`, `403 forbidden_origin`, `429` and `503`. The message is still available in `DenApiError`. A finer mapping is a Rocket Desktop change (see the follow-ups).
3. **Desktop default model and multiplier.** Rocket Desktop does not yet put `auto` first by default, show `pleiades.multiplier` or offer `minha-gpu/<model>` explicitly (see the follow-ups).
4. **`/v1/models` may hold only `auto`.** With no healthy worker, the list is `[auto]` and a chat request answers `404 model_not_available`.
5. **Rocket Web compose.** The Rocket Web compose file passes `ENABLE_FORWARD_USER_INFO_HEADERS`, `DEFAULT_MODELS` and `BYPASS_MODEL_ACCESS_CONTROL`. Without the last one a regular user sees an empty model selector (see [rocket-web-setup.md](operations.md#connect-rocket-web)). `scripts/e2e-rocket-clients.py` checks both clients against the gateway.

## Changes from the legacy server

The legacy FastAPI server (the v0 prototype) was replaced by the gateway and removed. See [removed-v0.md](architecture.md). For a client written against it:

- Errors now use the formats above instead of `{"detail": {"error": ...}}`, so `401` reaches Rocket Desktop as `unauthorized`.
- `GET /v1/app-version` exists, so discrimination no longer falls back to `/health`.
- Application API keys, Node Tokens, `x-pleiades-async`, `x-pleiades-timeout-seconds`, the `pleiades` object in the completion and `POST /chat` no longer exist. `ModelEntry` fields (`model`, `display_name`, `active_safe_workers_count`, and so on) are replaced by the OpenAI model item above.
- Streaming is real token streaming, and `usage` carries the real token counts.
- A body without `model` answers `400 missing_model` instead of `500`.
