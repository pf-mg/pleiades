# Rocket client follow-ups

Work the Pleiades gateway expects from the Rocket clients that is out of scope for the `pleiades` repository. Each item is meant to become a requirement of a future spec in the client repository. Nothing here was changed in `rocket` or `rocket-web` (Requirement 18.6, task 17.1 of the `pleiades-gateway` spec).

The gateway side of every item already exists. Routes and fields are described in [rocket-api-contract.md](rocket-api-contract.md).

## Rocket Desktop (`rocket` repository, read at commit `0cab52c`)

### 1. Auto as the default model

- `GET /v1/models` always lists `auto` first.
- When the user has not chosen a model, the Pleiades provider should start on `auto`.
- The chosen real model comes back in the response `model` field and in the `x-pleiades-routed-model` header. The client may show it next to the answer.
- Sending a stable `x-pleiades-session-id` per conversation keeps Auto on the same model for 30 minutes, which avoids switching models in the middle of a conversation.

### 2. Multiplier in the model selector

- Each item of `GET /v1/models` has `pleiades.multiplier`: `1` for `auto`, `0` for `minha-gpu/<model>`, and the model's value otherwise.
- The selector should show it (for example "2x") so the user knows how fast a model consumes the quota.
- The weighted cost of a request is in `usage.pleiades.weighted_tokens`, and the quota state is in `GET /v1/pleiades/quota` (used, limit and remaining per 5 h, week and month window).

### 3. Minha_GPU option

- For the owner of a personal worker, `GET /v1/models` lists `minha-gpu/<model>` while the worker is healthy. These jobs weigh 0 against the quota.
- The client should present them as a separate group ("My GPU") instead of mixing them with the cluster models.
- `POST /v1/pleiades/workers/registration-code` with the personal key returns a one-time code to register the user's own machine (`pleiades-worker register --server <url>:4001 --code <code>`). The client may offer this as a guided step.
- When the worker is off, a request answers `503 own_worker_unavailable`. The client should say that the user's own GPU is offline, not that Pleiades is unreachable.

### 4. Local direct mode

- Using the local Ollama without going through Pleiades is a Rocket Desktop feature (design section 16 of the `pleiades-gateway` spec).
- The client should offer a direct local provider, with no Pleiades key, no quota and no usage record. The user must see clearly that this mode does not go through Pleiades.

### 5. Finer error mapping

- `getPleiadesStatus` reports `unreachable` for every status except `401` and `404`.
- These codes deserve their own messages:
  - `403 account_pending`: the Rocket Web account is waiting for approval.
  - `429 quota_exceeded` and `429 quota_wait_timeout`: the quota ran out. Show when it frees from `Retry-After`.
  - `503 own_worker_unavailable`: the user's own GPU is offline.
  - `503 identity_unavailable`: Rocket Web could not validate the key.
- The chat errors arrive in the OpenAI format (`error.code`) through the OpenCode engine.

## Rocket Web (`rocket-web` repository, read at commit `92ac982`)

### 6. Pass the Pleiades variables to the container

- The `environment:` block of the Rocket Web service in `docker-compose.yaml` lists `OPENAI_API_BASE_URL` and `OPENAI_API_KEY` but not `ENABLE_FORWARD_USER_INFO_HEADERS` and `DEFAULT_MODELS`.
- Without the first, a request with the service key is refused with `403 forbidden_origin`, because the e-mail header is missing.
- Add both entries, with `ENABLE_FORWARD_USER_INFO_HEADERS` defaulting to `false`, and document them in `.env.example`. The setup is in [rocket-web-setup.md](rocket-web-setup.md).
