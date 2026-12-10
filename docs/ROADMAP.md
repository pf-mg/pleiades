# Roadmap

This file lists what is planned and not yet done, by phase. How the pieces fit together is in [architecture.md](architecture.md). Why they were chosen is in [decisions.md](decisions.md).

Status legend: done, in progress, planned.

| Phase | Scope | Status | Spec |
|---|---|---|---|
| 0 | v0 prototype | done (superseded) | none |
| 1 | Own Open WebUI / Rocket web | done, real identity provider pending | tracked in a local spec; code in the `rocket-web` repository |
| 2 | LiteLLM proxy with own Postgres, budgets, evaluation report | planned | tracked in a local spec |
| 3 | Pleiades as a patch on LiteLLM | planned | backlog tracked in a local spec; a new, smaller spec will be created when the phase starts |
| 4 | Hardening and long term | planned | none |

Specs live in a local, unversioned folder. This repository only references them by name.

## Phase 0: v0 prototype

Status: done. Superseded by the plan below (see ADR 1 and ADR 9).

What exists today:

- A single FastAPI server (jobs, orchestration, node registry) with a SQLite database created at boot.
- A headless worker ("node") that registers, sends heartbeats and runs jobs on a local Ollama runtime. Jobs are pushed to the worker over HTTP.
- Three separate credentials: admin key, worker token, per-application keys (HMAC-SHA256, shown once, revocable).
- Two model whitelists (local on the worker, central on the server) and a model availability rule.
- Sensitive-data redaction by default, with independent store, log and display switches.
- Per-application rate limit, sanitized logs and errors, administrative CLI.
- A Streamlit dashboard, shell test scripts and a pytest suite.
- Redis is present in the compose file but no code uses it.

Known gaps in the prototype that are not fixed in place, because Phase 3 replaces the design:

- Asynchronous mode returns `queued` and never dispatches the job.
- Streaming is simulated from a finished response, and `usage` is zeroed.
- Node selection uses the latest heartbeat, not load. Hardware detection returns "unknown".
- Per-application `max_concurrent_jobs` and `max_payload_size_mb` are stored but not enforced. `max_output_chars` is never read.
- Key expiry column exists and is never checked.
- A late job result is discarded without an audit record.
- An empty central policy lets a worker run every model.
- Payload TTL and retention variables are documented but not read.
- CORS is open for demonstration.

## Phase 1: own Open WebUI / Rocket web

Status: done, except the real identity provider. Spec: tracked in a local spec (Rocket web). Code: the separate `rocket-web` repository.

- Run a self-hosted Open WebUI with 1 administrator and a few local test users. Local tests use a Keycloak container as the OIDC provider, with the users created from an imported realm.
- Free sign-up disabled. Personal API keys enabled.
- Rocket web: a fork of Open WebUI v0.6.5 with generic OIDC login and the Rocket identity (ADR 2, ADR 3).
- Pinned image versions, ports and bind address from the environment, memory limits, health checks, log rotation.
- Publish only on the internal network interface.

Pending:

- **Real identity provider.** The organization's IT registers Rocket web as an application in its identity provider (for example Microsoft Entra ID) and hands over the client ID, the client secret and the provider URL. Until then, SSO is tested against the local Keycloak. Switching needs only environment variables.

## Phase 2: LiteLLM proxy with own Postgres

Status: planned. Spec: tracked in a local spec (Open WebUI and LiteLLM stack).

- LiteLLM proxy at a pinned version, with its own Postgres and no Redis, single instance.
- Port 4000, the LiteLLM default, read from the environment. The Pleiades v0 prototype keeps port 8000 while LiteLLM runs, so the two do not collide.
- Rocket web integration first: the personal API key generated in Rocket web is used against LiteLLM, and LiteLLM applies the per-user quotas it supports out of the box.
- Identify the user by e-mail and apply budgets and limits to the person, not to the key. Test three options: a custom auth hook that validates the personal key against Rocket web, one virtual key per user, and forwarded user headers.
- Windows of 5 hours, weekly and monthly, if the pinned version supports them. Synthetic per-token cost on local models so money budgets apply.
- Native `/metrics`, if the open-source edition includes it.
- vLLM backend for the first model, with network restriction or authentication.
- Evaluation report (English, in `docs/`): what LiteLLM delivers and what it lacks against the goals. It must also check:
  - whether prompts and responses are written to spend logs, and how to keep redaction on by default;
  - per-model limits for input, output and timeout;
  - model access by group or team, and tags for cost centers;
  - per-user and per-model usage dashboards.
- Confirms or changes the Phase 3 approach.

## Phase 3: Pleiades as a patch on LiteLLM

Status: planned. The backlog is tracked in a local spec. A new, smaller spec will be created when the phase starts.

Pleiades replaces the LiteLLM service on the same port (4000, from the environment) once the extra features below are built. The Pleiades v0 prototype on port 8000 is retired at that point.

License gate: before any LiteLLM code is reused, review the license of the pinned LiteLLM version, as was done for Open WebUI in Rocket web. The root license is MIT, but the `enterprise/` directory has a separate commercial license, and some features documented as Enterprise are gated by a license key inside MIT files (see [BerriAI/litellm#34241](https://github.com/BerriAI/litellm/issues/34241)). Do not copy `enterprise/` code and do not bypass license checks.

The repository holds no LiteLLM code. Pleiades runs on a pinned upstream LiteLLM through its official extension points (custom auth, callbacks and hooks, custom providers, extra routes, configuration). Version-controlled patch files applied at build time are the last resort. Each LiteLLM release is revalidated, with a documented update process and a supported-version matrix (ADR 1).

Backlog:

- **Pull workers with GPU and vLLM.** Workers open outbound connections only, to fetch jobs and send heartbeats. No inbound firewall rule, no local API URL. The server keeps a per-worker, per-model queue with lease and timeout. Delivered in the worker-runtimes change (ADR 12): the vLLM adapter, the runtime registry with automatic detection, and a runtime tag on every advertised model. Still open: the pull transport, the per-worker and per-model queue with lease and timeout, and GPU capacity reporting. Jobs are still pushed to workers over HTTP.
- **Worker CLI.** `register`, `run`, `pause`, `resume`, `status`, `unregister`. Pause is temporary. Unregister is final. A bootstrap script registers and runs the worker, keeps the local runtime bound to loopback and is idempotent. The local console UI is removed.
- **Capacity inventory and diagram.** Workers report CPU, RAM, GPU and VRAM. The dashboard shows machines, GPUs, models, load and free capacity. External OpenAI-compatible upstreams appear as upstreams without GPU, with a configurable concurrency limit.
- **Idle-hardware quota rule.** Per-user quotas (key: e-mail) in a rolling 5-hour window, weekly and monthly. A user inside quota is served first. A user over quota is served only when hardware is idle, otherwise gets a 429 with `Retry-After` and a reason, or waits in a low-priority queue with a timeout.
- **Job interruption and resume.** Running jobs of a user over quota are interrupted when users inside quota arrive. The server stores partial output as checkpoints and resumes later without losing what was generated. Real streaming (or incremental capture) is required. Resumed output is not byte-identical to an uninterrupted run, and the context cache is lost.
- **Access control.** Login with the personal key generated in Rocket web, validated against Rocket web. Administrators come from a configurable list. The static admin key and the demo values go away. Allowed e-mail domains are configured in Rocket web, with an optional second check in Pleiades (ADR 5).
- **React dashboard with i18n.** React, TypeScript and Vite, replacing the Streamlit dashboard. English and Brazilian Portuguese. The capacity view, the model governance view (states Available, Pending approval, Unavailable, Blocked, Local only, with the reason a model is unavailable and alerts), usage and quotas, and indicators for unsafe workers and active privacy or debug modes.
- **Audit log.** Append-only table of administrative actions (who, when, action, target, origin, result), including late results that were discarded, plus structured logs without secrets.
- **Postgres and migrations.** Replace SQLite with Postgres, versioned migrations (Alembic), no published port.
- **Redis removal.** Drop Redis from compose and configuration. The job queue lives in Postgres (`SELECT ... FOR UPDATE SKIP LOCKED`, lease and timeout).
- **Folder renames.** Partly done in the worker-runtimes change: `pleiades-node` became `pleiades-worker` (ADR 12). The `pleiades-` prefix stays. The final folder names for the server and the dashboard are decided in this phase.
- **Remove legacy aliases.** Drop the old "node" environment variables, routes (including `GET /admin/nodes`), JSON fields, `node-config.json` support and wrapper scripts after the transition period. The date is not set and needs a decision.
- **uv.** Python environments managed with uv.
- **Environment refactor.** Cleaner variable names, ports and upstream URLs in the environment, placeholders only in `.env.example`.
- **Real streaming and a stable client contract.** Streaming from worker to client. Error bodies in the shape the desktop client reads. A version endpoint. A 4xx error when `model` is missing. See [rocket-api-contract.md](rocket-api-contract.md).
- **Observability.** Use the native `/metrics` of LiteLLM if it exists. No separate Prometheus or Grafana at first.
- **English repository.** All code, comments, logs and messages in English.

Additions not covered by the earlier backlog:

- **Retry with backoff.** Wait 10, 30 and 90 seconds between attempts, a list of errors that are not retried, re-select the worker on each attempt, and a final `max_retries_exceeded` state.
- **Runtime security validation for vLLM.** Generalize the Ollama checks (loopback bind, owner of the port, no proxy from the environment) to vLLM, which often starts without authentication. Define one behavior for the strict and warn-only modes. Delivered in the worker-runtimes change (ADR 12): a per-runtime check for loopback host, loopback-only listener and no proxy, a `vllm_no_api_key` warning (usable in warn-only mode, blocked in strict mode), a per-runtime report sent in the heartbeat, and a dispatcher that selects only workers whose runtime is safe. Still open: checking the owner of the vLLM port by process name, and an automated check against a real vLLM instance.
- **Payload TTL and purge.** Enforce payload retention, and delete local history on the worker after the TTL. Run the purge as part of the Postgres migration.
- **CORS restriction.** Replace the open CORS setting with an allowed-origin list when the React dashboard is added.
- **Worker policy failure.** If the central policy cannot be fetched, or is empty, the worker runs no jobs.

## Phase 4: hardening and long term

Status: planned. No spec yet.

- Local secrets in the operating system store (keychain, Credential Manager, Secret Service).
- Optional local gateway over a named pipe or Unix socket.
- mTLS between components, signed jobs, end-to-end encryption of sensitive payloads, secret vault.
- Cost-center billing, if LiteLLM tags and teams are enough.
- Model profiles per application and versioned model policies, if LiteLLM groups or teams are enough.
- Other runtime adapters: llama.cpp and LM Studio.
