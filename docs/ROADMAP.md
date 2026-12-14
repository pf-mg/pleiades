# Roadmap

This file lists what is planned and not yet done, by phase. How the pieces fit together is in [architecture.md](architecture.md). Why they were chosen is in [decisions.md](decisions.md).

Status legend: done, in progress, planned.

| Phase | Scope | Status | Spec |
|---|---|---|---|
| 0 | v0 prototype | removed (task 18, see [removed-v0.md](removed-v0.md)) | none |
| 1 | Own Open WebUI / Rocket web | done, real identity provider pending | tracked in a local spec; code in the `rocket-web` repository |
| 2 | LiteLLM proxy with own Postgres, budgets, evaluation report | superseded by Phase 3 | `pleiades-gateway` (local spec) |
| 3 | Pleiades 1.0.0, a fork of LiteLLM | in progress (pilot deployment pending) | `pleiades-gateway` (local spec) |
| 4 | Hardening and long term | planned | none |

Specs live in a local, unversioned folder. This repository only references them by name.

## Phase 0: v0 prototype

Status: removed. The prototype was superseded by Phase 3 (see ADR 1 and ADR 9) and deleted from the repository in task 18 of the `pleiades-gateway` spec. [removed-v0.md](removed-v0.md) lists what went away and what replaces each part.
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

Status: superseded by Phase 3. Spec: `pleiades-gateway` (local spec). The fork replaces the evaluation of a stock LiteLLM proxy (ADR 13); the items below are kept as input for the fork.

- LiteLLM proxy at a pinned version, with its own Postgres and no Redis, single instance.
- Port 4000, the LiteLLM default, read from the environment. The v0 prototype used port 8000 while LiteLLM ran, so the two did not collide.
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

## Phase 3: Pleiades 1.0.0, a fork of LiteLLM

Status: in progress. Built and checked on the development stack, pilot deployment pending. Spec: `pleiades-gateway` (local spec).

Pleiades is a fork of LiteLLM v1.113.2 (ADR 13). The license of the imported version was reviewed before the import ([license.md](license.md)). Code under `enterprise/` is not imported, and license checks in MIT files are not bypassed. Upstream updates follow [gateway-update.md](gateway-update.md).

Delivered:

- **Fork and layout.** `gateway/` (LiteLLM, imported with `git subtree`, `UPSTREAM.md` records every change), `server/`, `worker/`, `deploy/`, `scripts/`, `tests/`. The v0 prototype and the Streamlit dashboard were removed.
- **Three listeners.** Client API (4000), workers (4001) and panel (4443, TLS), with routes limited by the port a request arrives on. No use of ports 80 and 443.
- **Postgres and migrations.** One database, schema `public` for the gateway (Prisma) and `pleiades` for Pleiades (Alembic). No Redis.
- **Authentication.** Personal keys validated against Rocket Web, Rocket Web service key limited to its addresses, panel sign-in by OIDC only, administrator list, IP allowlist for the admin port, worker tokens separate from every other credential (ADR 6).
- **Workers.** Outbound WebSocket, registration codes, heartbeat and hardware report, Ollama and vLLM adapters with loopback checks, model allocation and benchmarks, a CLI (`register`, `run`, `pause`, `resume`, `status`, `unregister`) and installers for Linux and Windows.
- **Job queue.** Per model in Postgres with lease and timeout (`SKIP LOCKED`), retries after 10, 30 and 90 seconds, real streaming from the worker to the client.
- **Quotas.** Rolling 5-hour, weekly and monthly windows in weighted tokens, by e-mail. A user over quota gets a 429 with `Retry-After` or waits in a low-priority queue. Jobs of users over quota can be preempted and resumed from a checkpoint.
- **Model catalog.** Profiles with quality level and consumption multiplier, the model `auto`, and `minha-gpu/<model>` for a user's own worker.
- **Privacy, audit and metrics.** Prompts and responses not stored by default, payload TTL, append-only audit log, `/metrics`.
- **Panel.** The LiteLLM panel with the Pleiades identity, pt-BR by default with English, no outbound connections by default, and screens for the cluster, catalog, benchmarks, allocations, quotas, Auto, IP allowlist, worker codes and audit.
- **Rocket clients.** Error codes that Rocket Desktop reads, and the Rocket Web setup in [rocket-web-setup.md](rocket-web-setup.md).
- **Quality gates (task 19.1).** Tests, neutrality and secret scans, image scans, Semgrep and dependency audits, with the results in [security-findings.md](security-findings.md). The Postgres and Caddy images moved to Docker Hardened Images (ADR 14).

Remaining:

- **Pilot deployment.** Compose project `pleiades` on the pilot server, beside Rocket Web, with new secrets. Rocket Web switches to Pleiades through the variables in [rocket-web-setup.md](rocket-web-setup.md).
- **Real workers.** Done for the Windows 11 machine (task 19.3): a worker with Ollama, owned by an administrator and shared with the whole cluster (the owner's jobs go first), serving two models with initial profiles and a short benchmark. Remaining: the 4×H200 server with vLLM when access is granted, following [gpu-server-vllm-runbook.md](gpu-server-vllm-runbook.md), and the final quality levels and multipliers, to be set with the administrators from the measurements.
- **Institutional identity provider.** Replace the development Keycloak for the panel and Rocket Web. Only environment variables change.
- **On-demand TLS limit.** Add an `ask` endpoint to the internal CA of the proxy so it signs only the configured host names ([security-findings.md](security-findings.md)).
- **Optional tests.** Property tests for the queue, retries, quota windows, admission, Auto and the panel E2E, listed as optional in the spec.

## Phase 4: hardening and long term

Status: planned. No spec yet.

- Local secrets in the operating system store (keychain, Credential Manager, Secret Service).
- Optional local gateway over a named pipe or Unix socket.
- mTLS between components, signed jobs, end-to-end encryption of sensitive payloads, secret vault.
- Cost-center billing, if LiteLLM tags and teams are enough.
- Model profiles per application and versioned model policies, if LiteLLM groups or teams are enough.
- Other runtime adapters: llama.cpp and LM Studio.
