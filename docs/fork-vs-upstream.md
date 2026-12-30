# Fork versus upstream

What Pleiades adds on top of LiteLLM, and what it takes away or changes inside the LiteLLM code. The layout is in [architecture.md](architecture.md), the update procedure in [operations.md](operations.md#update-the-litellm-base), and the per-file record kept next to the code in [gateway/UPSTREAM.md](../gateway/UPSTREAM.md).

## 1. Introduction

LiteLLM is an open source gateway. It receives requests in the OpenAI format and forwards them to model services that already exist somewhere, usually a cloud API. Pleiades uses LiteLLM as its front door and adds what LiteLLM does not do: it turns the GPUs of an institution (shared servers and the computers of individual people) into one private pool of language models, and decides who may use which model, how much, and on which machine.

The repository holds three kinds of material.

- **Pleiades code outside the fork.** `server/`, `worker/`, `deploy/`, `scripts/`, `tests/` and `docs/`. LiteLLM knows nothing about these. They connect to the fork only through LiteLLM settings (`custom_auth`, `custom_provider_map` and callbacks in `deploy/gateway-config.yaml`) and through `server/boot.py`, which starts the gateway. No upstream Python file imports `server/`.
- **Unchanged LiteLLM.** Most of `gateway/` is LiteLLM exactly as published in the pinned base.
- **A small set of changes inside the fork.** Identity, language, removed services and a few screens in the admin panel, plus a few lines in the proxy. Each one is recorded in `gateway/UPSTREAM.md`.

How to read this document. Section 2 lists what comes from LiteLLM and is used as is. Section 3 is the catalog of Pleiades features, each with what it does, why LiteLLM does not cover it, where it lives and its status. Section 4 lists what was changed or removed inside the LiteLLM code. Section 5 lists planned work that does not exist yet. Section 6 explains how to keep the document accurate, and ends with a glossary.

Base used: LiteLLM `v1.113.2`, commit `ef776b97d4c4ceca1b03216800cffe9f94bb18a3` ([BerriAI/litellm](https://github.com/BerriAI/litellm), MIT license). The repository history starts after that import, so the upstream tree is fetched by tag when it is needed.

## 2. What LiteLLM already provides and Pleiades uses as is

| Capability | What Pleiades gets from it |
| --- | --- |
| OpenAI-compatible proxy server | The client API on port 4000: chat completions, model list, streaming, error handling and the request and response translation. |
| Router | Choice between model entries, and the place where Pleiades registers the models that workers offer. |
| Provider adapters (`litellm/llms`) | Every adapter stays untouched. The `pleiades` provider that sends work to workers is registered from outside through `custom_provider_map`, not added to the adapters. |
| Custom authentication and callback hooks | The extension points that `server/` uses for keys, quota admission, the Auto model and usage reporting. |
| Keys, users, teams and budgets base model | The virtual key and session machinery. The panel session that Pleiades issues after OIDC sign-in is the standard gateway session, so the dashboard and the admin routes accept it unchanged. |
| Prisma schema and migrations | The `public` database schema is upstream. Pleiades keeps its own tables in a separate `pleiades` schema, managed by its own migrations. |
| Admin panel base | The Next.js dashboard with its screens for keys, teams, models, logs, usage and settings, and its translation machinery. |
| Spend tracking and logging callbacks | Used with prompt storage switched off. |
| Native Rust extension | Built from source in the image and used by several routes. |
| Price and context map | Bundled and read in offline mode. |
| Complexity classification rules | The scoring rules of the upstream complexity router are the starting point of the Auto model classifier, ported to `server/provider/auto.py` so the server does not import the gateway. |
| Upstream test suite | Kept as a regression check for the fork. |

The Python package keeps the name `litellm` so that upstream updates stay possible.

## 3. What Pleiades added

Each feature below has four points: what it does, why LiteLLM does not cover it, where it lives, and its status. The specs are in `.kiro/specs`: `pleiades-gateway` (the core), `worker-model-management`, `ollama-installer-distribution`, `platform-tls` and `public-neutrality`. Every feature in this section is implemented in Pleiades 1.0.0 unless the status says otherwise. Planned work is in [section 5](#5-planned-not-implemented-yet).

### Worker network

#### 3.1 Worker agent and worker hub

- **What it does.** A small program on a GPU machine opens one outbound connection to the gateway, announces its hardware and models, receives chat jobs, runs them on the local model runtime and streams the answer back token by token. It reconnects by itself and reports a heartbeat. The person at the machine can pause the supply of the GPU to the cluster for 30 minutes, 1, 2, 4 or 8 hours (`pause --for`), and the pause ends by itself because the gateway keeps the deadline on its own clock; an administrator can pause the use of any worker under the same rules from the Panel. While paused the worker gets no job, and its Owner still uses Pleiades as a client. The gateway side is the hub that accepts these connections, tracks which workers are online, and hands jobs out.
- **Why upstream does not cover it.** LiteLLM forwards to endpoints that someone already runs and exposes. It has no agent for user machines, no reverse connection through firewalls and NAT, and no notion of a worker fleet.
- **Where.** `worker/cli/` (agent, commands `register`, `run`, `pause --for`, `resume`, `status`, `use-scope`, `allocation`, `benchmark`, `unregister`, `uninstall`), `worker/cli/pause.py`, `worker/runtimes/` (Ollama and vLLM adapters), `server/workers/hub.py`, `server/workers/protocol.py`, `server/workers/pause.py` and `server/workers/pause_routes.py` (the pause).
- **Status.** Implemented (spec `pleiades-gateway`). The first Windows worker with Ollama is connected on the pilot server.

#### 3.2 Secure worker connection

- **What it does.** The worker connects only over `wss://` and `https://` and checks the gateway certificate against a trust bundle saved by the installer. The server never connects to a worker, so workers need no inbound firewall rule and work behind NAT and corporate HTTP proxies. The worker accepts a model runtime only when it listens on loopback, and in strict mode a runtime that fails the checks announces no model. Prompts and answers stay in memory and are never logged or written to disk. The worker state folder is restricted to the current user.
- **Why upstream does not cover it.** There is no worker side in LiteLLM, so there is nothing to secure.
- **Where.** `worker/cli/tls.py`, `worker/cli/security.py`, `worker/cli/proxy.py`, `worker/cli/state.py`, and the worker listener in `server/workers/hub.py`.
- **Status.** Implemented (specs `pleiades-gateway`, `platform-tls`).

#### 3.3 Registration codes and worker tokens

- **What it does.** An administrator creates a one-time registration code in the panel. The worker exchanges it for a worker token that is shown once. Only hashes of the code and the token are stored. A revoked token never works again. The token is accepted only on the worker routes and never for inference or administration.
- **Why upstream does not cover it.** LiteLLM has keys for clients, not credentials for machines that serve models.
- **Where.** `server/workers/registry.py`, the Add worker dialog of the Workers page (panel).
- **Status.** Implemented (spec `pleiades-gateway`).

#### 3.4 One-command installers and the worker bundle

- **What it does.** One command installs the worker on Windows (PowerShell, no administrator rights, a scheduled task with no window) or on Linux (a systemd service). The machine needs no repository copy, no `uv` and no internet. The gateway serves the installer and a self-contained bundle (a pinned Python plus the worker code) on the worker port, and the installer checks the bundle hash before it changes anything. Running the command again updates the worker and keeps its registration. The Windows bundle keeps the signed python.org interpreter unchanged so managed machines with attack surface reduction rules accept it. A "bootstrap command" shown in the panel pins the platform CA fingerprint, so a machine that does not trust the platform yet can still install safely. The panel shows the command for each system, without the registration code.
- **Why upstream does not cover it.** There is no worker to install.
- **Where.** `worker/install/install.sh`, `worker/install/templates/install.ps1`, `server/workers/install.py`, `server/workers/bootstrap.py`, `scripts/build-worker-bundle.py`, panel component `InstallWorkerCard`. Usage is in [operations.md](operations.md#install-a-worker-with-the-installer).
- **Status.** Implemented (specs `pleiades-gateway`, `platform-tls`). `worker/install/pleiades-worker-start.ps1` is for development only.

#### 3.5 Ollama on Windows, installed by the installer

- **What it does.** On Windows, the worker installer checks whether Ollama answers. If it is installed but stopped, it starts it. If it is missing, it downloads the Ollama installer from the gateway, verifies size, SHA-256 and the publisher signature, installs it silently for the current user and sets it to keep one model loaded at a time. If anything fails, the worker stays installed and the installer prints the manual step. An uninstall option can also remove Ollama.
- **Why upstream does not cover it.** LiteLLM never installs software on the machine that serves a model.
- **Where.** `worker/install/templates/install.ps1`, `server/workers/runtime_installers.py`.
- **Status.** Implemented (spec `ollama-installer-distribution`).

#### 3.6 vLLM on Linux, managed by the worker

- **What it does.** On Linux the worker can drive vLLM for multi-GPU servers. For each allocated model it starts one `vllm serve` process on loopback with the arguments of the model profile (tensor parallelism, memory use, context length), with CPU offload and swap disabled. The installer selects the runtime (`--runtime auto|ollama|vllm`). Installing vLLM itself is a manual step, described in [operations.md](operations.md#multi-gpu-server-with-vllm).
- **Why upstream does not cover it.** LiteLLM can call a vLLM server that already exists. It does not start, size or supervise one.
- **Where.** `worker/runtimes/vllm.py`, `worker/cli/allocation.py`, `worker/install/install.sh`.
- **Status.** Implemented. Not yet connected to the planned 4-GPU server. Pinning each vLLM process to chosen GPUs is not done (listed in `docs/TODO.md`).

#### 3.7 Runtime installer distribution and the weekly Ollama check

- **What it does.** The gateway checks the Ollama release page once a week, downloads a new Windows installer when one appears, stores it with a manifest (name, size, SHA-256) and serves it to workers on the worker port. Download hosts are restricted to the Ollama release location and its known redirect hosts, and each check is written to the audit log by a system actor. The check can be switched off with `PLEIADES_OLLAMA_RELEASE_CHECK`.
- **Why upstream does not cover it.** It is the other half of feature 3.5. LiteLLM has no concept of runtimes for workers.
- **Where.** `server/workers/runtime_installers.py`, the `PLEIADES_RUNTIME_INSTALLERS_DIR` volume in `deploy/docker-compose.yml`.
- **Status.** Implemented (spec `ollama-installer-distribution`). This is the one deliberate outbound connection of the gateway. The other outbound connections are off, see 3.26.

#### 3.8 Cloud model exclusion

- **What it does.** A model whose name ends in `:cloud` or `-cloud` runs on a remote service, so it would send the prompt outside the institution. The gateway drops such models when a worker announces them, so they are never listed or served.
- **Why upstream does not cover it.** Routing to cloud models is the purpose of LiteLLM. Pleiades does the opposite for worker models.
- **Where.** `server/workers/cloud.py`, used by the hub and the installer.
- **Status.** Implemented (spec `ollama-installer-distribution`).

### Models and scheduling

#### 3.9 Model catalog and governance

- **What it does.** One central catalog decides which models the cluster may serve. Each model has a state (for example available, local only, pending approval, blocked, unavailable) with a reason, and a profile (family, size, quantization, memory need per runtime, context window, capabilities such as vision and tools, quality tier and consumption multiplier). A model announced by a worker for the first time enters as pending approval with a provisional profile. A model is offered to users only when it is available and a healthy worker that shares it announces it. The list that clients see in `/v1/models` is built from this, with the user's own GPU models added.
- **Why upstream does not cover it.** LiteLLM has a static list of model entries written by an administrator. It has no catalog that fills itself from machines that come and go, no approval step and no per-model fit data.
- **Where.** `server/governance/catalog.py`, `server/governance/model_catalog.py`, panel screen Model catalog.
- **Status.** Implemented (spec `pleiades-gateway`). Only one model has a multiplier today (1). Tiers and multipliers will be set from benchmarks when a second model joins ([TODO](TODO.md)).

#### 3.10 Allocation and model requests

- **What it does.** An allocation says which models a worker serves. An administrator sets it in the panel. The server checks it against the memory of the worker before saving, and a refused allocation reports the required and the free memory. A worker pulls the allocated Ollama models, or starts one vLLM process per model. The Owner of a personal worker can set the allocation from the machine with `allocation set`. A model outside the catalog becomes a model request: only the Owner can use it, as `minha-gpu/<model>`, until an administrator approves it with a memory figure. Every change is audited with the kind of actor.
- **Why upstream does not cover it.** LiteLLM has no concept of "this machine serves these models" or of a request raised by a machine owner.
- **Where.** `server/governance/allocation.py`, `worker/cli/allocation.py`, the Models tab of the Worker detail and the Model catalog (panel). Rules are in [operations.md](operations.md#owner-allocation-and-model-requests).
- **Status.** Implemented (specs `worker-model-management` and `worker-model-push-and-panel`). An allocation set by an administrator is active at once, with no pending Owner step. Installing a model onto a worker from the panel is feature 3.30.

#### 3.11 GPU-only fit rules and scheduling

- **What it does.** A model runs only in GPU memory. For every model on every worker the gateway computes a fit status: `fits`, `too_large`, `unknown_vram` or `offloaded`. Only models that fit receive jobs. Ollama models are checked one at a time, because the worker keeps one loaded. vLLM models are checked together, plus the largest Ollama model. A worker with no GPU connects, but all its models are `too_large`. The worker sets Ollama to full GPU use, reads what Ollama really loaded, plans which idle models to unload before the next load, and cancels a job with a retryable error if the runtime spilled into RAM. The job then goes to another worker, and the first worker is excluded from that job.
- **Why upstream does not cover it.** LiteLLM does not know the memory of the machines behind its endpoints and does not schedule by it.
- **Where.** `server/governance/fit.py`, `worker/cli/gpu_planner.py`, `worker/runtimes/`, the `model_fit` message in `server/workers/protocol.py`, migrations `0010_worker_fit` and `0011_job_excluded_workers`, panel component `FitStatusBadge`. Rules are in [operations.md](operations.md#gpu-only-rules).
- **Status.** Implemented (spec `worker-model-management`). Setting the Ollama single-model option by the installer is done on Windows.

#### 3.12 Job dispatch to workers

- **What it does.** A chat request becomes a job in a PostgreSQL queue and is claimed by an eligible worker. Eligibility covers online status, a free slot, a model that fits, a secure runtime and the concurrency limit. Failures are retried up to three times after 10, 30 and 90 seconds on any eligible worker. A job that already produced output continues from a saved checkpoint on another worker, and the client keeps its connection. When an over-quota person is using a slot that an inside-quota person needs, the running job is preempted and resumed later. The owner of a worker is never preempted on it. A client that disconnects cancels the job on the worker.
- **Why upstream does not cover it.** LiteLLM sends a request straight to an endpoint, with retries and fallbacks between endpoints. It has no queue, no leases, no resume from partial output and no preemption.
- **Where.** `server/scheduler/` (`queue.py`, `retry.py`, `preemption.py`), `server/provider/provider.py`, `server/provider/broker.py`, migration `0005_create_jobs`. Behavior in [architecture.md](architecture.md#job-lifecycle).
- **Status.** Implemented (spec `pleiades-gateway`).

#### 3.13 Benchmarks and measurements

- **What it does.** A fixed, versioned prompt set (no user data) runs against one model at several concurrency levels and reports tokens per second, time to first token and peak GPU memory. A level that does not fit is reported with the free memory. A worker owner runs it from the command line, and an administrator asks for it in the panel, which compares workers side by side. The results guide the concurrency setting of each model.
- **Why upstream does not cover it.** LiteLLM measures requests that pass through it. It does not measure a model on a particular machine.
- **Where.** `worker/cli/benchmark.py`, `worker/cli/benchmark_prompts.json`, `server/workers/benchmarks.py`, the Measurements tab of the Worker detail and the measurement summary of the Catalog rows (panel).
- **Status.** Implemented (spec `pleiades-gateway`).

#### 3.14 Personal and shared workers, and Owners

- **What it does.** A person asks for a registration code with their personal key and registers their own GPU computer. That worker has an Owner and starts with the use scope "Owner only", serving only the Owner as `minha-gpu/<model>`. The Owner can switch it to "Whole cluster" (`use-scope cluster`) so the cluster may use it too, with the Owner's own jobs first. A worker without an Owner is administered by administrators only. Usage on the Owner's own worker weighs zero in the quota.
- **Why upstream does not cover it.** LiteLLM has no concept of a machine that belongs to one user.
- **Where.** `server/workers/personal.py`, `worker/cli/commands.py` (`use-scope`, `allocation`), `server/quotas/weights.py`.
- **Status.** Implemented (specs `pleiades-gateway`, `worker-model-management`). The Rocket Desktop "My GPU" screen belongs to the `rocket` repository and is not done (see `docs/TODO.md`).

#### 3.15 The Auto model

- **What it does.** Clients can ask for `auto`. The gateway reads only the newest user message locally (nothing is stored or sent to a model), estimates its complexity tier and the capabilities it needs (vision, tools), and picks the smallest adequate model that has free capacity. It keeps the same model for a conversation for 30 minutes when the client sends a session header, and records each decision without content. When no adequate model exists it takes the nearest lower tier and marks the choice as downgraded.
- **Why upstream does not cover it.** LiteLLM has routing strategies between configured deployments. It does not choose between worker models by quality tier and live cluster capacity, nor by fit and ownership.
- **Where.** `server/provider/auto.py`, `server/provider/auto_router.py`, `server/provider/auto_hook.py`, migration `0008_create_auto_decisions`, panel screen Auto choices.
- **Status.** Implemented (spec `pleiades-gateway`). With one model in the catalog the choice is trivial today.

### Access, quotas and accounting

#### 3.16 Quotas, consumption weights and usage

- **What it does.** Each person (by Rocket Web user id, across keys, clients and e-mail changes) has limits in three windows: a sliding five hours, the calendar week and the calendar month, measured in weighted tokens, which are tokens times a model multiplier. Auto weighs one and the person's own GPU weighs zero. A request holds a reservation of its estimated tokens from admission until it settles, so parallel requests of one person cannot all pass the same check: the request is inside quota when settled usage plus held reservations is below the limit, and a person has at most `PLEIADES_MAX_INFLIGHT_PER_USER` requests in flight (`429 too_many_requests` beyond that). A stream the client closes after output, or a job that times out after output, is charged by estimate (a usage row flagged `partial`). A person inside quota is served first. A person over quota is either answered with 429 and a retry time, or waits in a low priority queue, depending on a setting. Defaults come from the environment and administrators set overrides per user id. Responses carry the weighted usage, and a client can read its own status. The panel Quotas page lists people with paging, search, per-day and per-model usage, and a CSV export.
- **Why upstream does not cover it.** LiteLLM has budgets in money and rate limits per key, team or user. It has no rolling token windows per person, no per-model multipliers for a private cluster, no free use of one's own hardware, no queue priority by quota and no reservation of estimated tokens that bounds the overshoot of parallel requests.
- **Where.** `server/quotas/` (`limits.py`, `admission.py`, `reservations.py`, `reservation_sweep.py`, `ledger.py`, `meter.py`, `weights.py`, `admin.py` and the two hooks), `server/admin/usage_query.py`, migrations `0006_create_usage`, `0007_create_quota_overrides`, `0012_quota_identity` and `0013_quota_identity_cutover`, `scripts/migrate-identities.py`, panel screen Quotas and the user detail view. Operation in [operations.md](operations.md#cutover-quota-and-identity-migration), tables in [architecture.md](architecture.md#identity-and-quota).
- **Status.** Implemented (specs `pleiades-gateway` and `quota-identity-hardening`). Quota is keyed by user id and uses reservations. The data of an installation moves once, at the Cutover, with no e-mail fallback afterwards. Residual risk: quota does not protect against a second Rocket Web account of the same person (see 3.17).

#### 3.17 Identity: Rocket Web keys and panel sign-in

- **What it does.** Rocket Web chat calls the gateway with one service key plus the headers `X-OpenWebUI-User-Id` and `X-OpenWebUI-User-Email`, accepted only from configured addresses. Rocket Desktop and other clients use a personal key that the gateway validates against Rocket Web (the answer carries the user `id`, `email`, `role` and the key times). The identity of a request is the user id, a UUID; the e-mail is a label that can change. Rocket Web stores only a hash of each key, shows it once, can expire it, and tells the gateway through `POST /v1/pleiades/key-revocations` when a key is regenerated, deleted or expired or an account becomes pending or is removed. The gateway then drops that user's cached validations at once. The cache lifetime (30 s by default, never past the key expiry) bounds a lost signal. A pending account is refused with its own error. Administrators sign in to the panel through OpenID Connect (authorization code with PKCE, verified ID token, allowed e-mails and an optional required role). Username and password sign-in routes answer 404. Changing the identity provider changes only environment variables.
- **Why upstream does not cover it.** LiteLLM issues and checks its own keys. Its panel single sign-on depends on Enterprise code, which is not shipped here.
- **Where.** `server/auth/custom_auth.py`, `server/auth/key_status.py`, `server/auth/sso.py`, `server/identity/` (identity records, revocation route, aliasing), `deploy/gateway-config.yaml`. Contract in [rocket-api-contract.md](rocket-api-contract.md); the Rocket Web side (hash storage, expiry, revocation sender) in `docs/key-contract.md` of the `rocket-web` repository.
- **Status.** Implemented (specs `pleiades-gateway` and `quota-identity-hardening`). The institutional provider replaces the temporary one later ([TODO](TODO.md)).

**Residual risk of the identity model.** The quota protects against several keys, an e-mail change and an alias or plus-address of one Rocket Web account, because none of them changes the user id. It does not protect against a second Rocket Web account for the same person, which is a second user id with its own quota. A deleted and recreated account also starts with a new user id and a new quota. Only the sign-up policy of Rocket Web and of the identity provider closes this: sign-up off or restricted, `DEFAULT_USER_ROLE=pending` so an administrator approves each account, verified e-mail, and allowed e-mail domains. The panel marks possible duplicate accounts for the administrator. The settings are in [operations.md](operations.md#residual-risk-a-second-account).

#### 3.18 Rocket contract routes

- **What it does.** `/health` and `/v1/app-version` are answered before a request reaches the gateway, without authentication, database or worker access, in the format the Rocket clients expect. Error bodies follow a flat, stable format per route.
- **Why upstream does not cover it.** The gateway has its own authenticated `/health`, and registered routes cannot be replaced after startup.
- **Where.** `server/contract.py`, `server/errors.py`.
- **Status.** Implemented (spec `pleiades-gateway`).

#### 3.19 Three listeners: client, worker and admin ports

- **What it does.** One process serves three ports. The port a request arrives on decides which routes it can reach, never a header. A client route on the worker port, or an admin route on the client port, answers 404. Each port has its own authentication and TLS setting.
- **Why upstream does not cover it.** LiteLLM serves the API and the admin routes on the same port.
- **Where.** `server/app.py`, `server/config.py`, `deploy/caddy/`.
- **Status.** Implemented (spec `pleiades-gateway`).

#### 3.20 IP allowlist and admin hardening

- **What it does.** The admin port answers 403 to any origin outside an allowlist, which administrators edit in the panel (with a safe bootstrap range from the environment while the list is empty). The worker port can be restricted to given ranges. The 403 body is identical for every path. The Rocket Web service key is never accepted on the admin port. The master key stays a command-line credential only. Health probes are exempt so container checks work.
- **Why upstream does not cover it.** The upstream allowed-IP setting requires an Enterprise license.
- **Where.** `server/auth/ip_allowlist.py`, migration `0002_create_admin_ip_allowlist`, panel screen IP allowlist.
- **Status.** Implemented (spec `pleiades-gateway`).

#### 3.21 Audit trail

- **What it does.** Every administrative action (model state, profile, allocation, quota override, allowlist change, registration code, installer check) becomes an event with who, what, target, origin and result. The table is append-only, enforced by the database itself, and secrets are removed from details before storage. The panel filters by person, action and period.
- **Why upstream does not cover it.** Upstream audit logging requires an Enterprise license.
- **Where.** `server/audit/__init__.py`, migration `0009_create_audit_log`, panel screen Audit log.
- **Status.** Implemented (spec `pleiades-gateway`).

#### 3.22 Privacy: redaction and retention

- **What it does.** Prompts and responses are not stored by default. Log output passes through a filter that removes keys, tokens and message content from every logger, including the gateway's. The queue payload and checkpoints are cleared a set time after a job ends (24 hours by default). A debug switch turns content storage on, and while it is on every panel page shows a warning banner.
- **Why upstream does not cover it.** A job queue and its payload retention do not exist upstream, and the redaction filter and the warning banner are Pleiades additions.
- **Where.** `server/privacy/` (`log_filter.py`, `retention.py`, `content_logging.py`).
- **Status.** Implemented (spec `pleiades-gateway`).

#### 3.23 Metrics

- **What it does.** An administrator-only Prometheus route reports queue length per model, workers by state, wait and run time histograms and error counts. Values are read from the database at scrape time, so they survive restarts. No Prometheus or Grafana is deployed.
- **Why upstream does not cover it.** The upstream Prometheus integration is a premium feature and has no worker or queue metrics.
- **Where.** `server/observability/metrics.py`.
- **Status.** Implemented (spec `pleiades-gateway`).

### Security, deployment and project hygiene

#### 3.24 Platform CA and certificate handling

- **What it does.** Every connection is encrypted. A command-line tool creates a private certificate authority on the administrator's machine, issues server certificates, renews them, prepares a request for the institution's IT, installs an institutional certificate next to the platform root, and copies files to the server over SSH. The server refuses to start with clear text on a non-loopback address. The panel and the gateway log warn 30 days before a certificate expires. The worker verifies the gateway against the trust bundle the installer saved.
- **Why upstream does not cover it.** LiteLLM expects TLS to be handled outside it, and has nothing for issuing certificates or for worker trust.
- **Where.** `scripts/platform-ca.py`, `server/tls.py`, `deploy/caddy/`, `worker/cli/tls.py`. Procedures in [operations.md](operations.md#tls-certificates).
- **Status.** Implemented (spec `platform-tls`). The switch to the institutional certificate depends on the institution.

#### 3.25 Deployment stack and hardened images

- **What it does.** A compose project with PostgreSQL, the gateway and a Caddy reverse proxy. Images are Docker Official or Docker Hardened Images pinned by digest. The gateway image has no shell and no package manager, runs as a non-root user with a read-only root file system, dropped capabilities and `no-new-privileges`, and publishes no port of its own. The panel is built from this repository in the image build and must pass the brand and egress scans. Migrations of both schemas run at every start, and a failed migration stops the container.
- **Why upstream does not cover it.** The upstream image is based on a different base, includes extra components (shell entrypoint, nginx, PgBouncer) and the upstream panel bundle.
- **Where.** `deploy/Dockerfile.gateway`, `deploy/docker-compose.yml`, `deploy/docker-compose.e2e.yml`, `deploy/caddy/`, `deploy/.env.example`, `server/boot.py`, `server/migrations/`. Image decisions are in `gateway/UPSTREAM.md`.
- **Status.** Implemented (spec `pleiades-gateway`).

#### 3.26 Outbound connections off by default

- **What it does.** Before the gateway is loaded, Pleiades sets every LiteLLM switch that stops it from contacting outside services on its own: price map download, blog and release feeds, policy templates, password breach check, telemetry, tokenizer downloads and others. A value already in the container environment wins and is logged. The compose file does not pass these switches on, so turning one on means adding its line to the `gateway` service. The only deliberate outbound connection is the weekly Ollama release check in 3.7.
- **Why upstream does not cover it.** Upstream is built to use those services by default.
- **Where.** `server/egress.py`, with a table of defaults in [architecture.md](architecture.md#data-handling-and-outbound-connections).
- **Status.** Implemented (spec `pleiades-gateway`).

#### 3.27 Neutrality, secret and panel scans

- **What it does.** Scripts fail a build when tracked files contain configured institutional terms, private network addresses, government domains, e-mail addresses or secrets, when the upstream name or logo appears in the served panel outside the allowed credit files, or when the built panel refers to a telemetry or upstream host. The panel scans also run as a step of the image build.
- **Why upstream does not cover it.** These are rules of this project.
- **Where.** `scripts/scan-neutrality.py`, `scripts/scan-secrets.py`, `scripts/scan-panel-brand.py`, `scripts/scan-panel-egress.py`.
- **Status.** Implemented (spec `public-neutrality`).

#### 3.28 Upstream update tool and end-to-end checks

- **What it does.** `scripts/update-gateway` checks for a new stable LiteLLM tag, pulls it, deletes the enterprise directory without reading it, re-applies the dependency change, records the import and runs the tests and scans. `scripts/rebrand-panel.py` and `scripts/localize-panel-links.py` re-apply the panel identity after an update. A set of `scripts/e2e-*.py` checks drive a local stack with a fake worker, and cover installers, quotas, preemption, privacy, Auto, panel and the Rocket clients.
- **Why upstream does not cover it.** These exist because of the fork.
- **Where.** `scripts/`, `tests/` (unit, property, integration, worker and server tests of the Pleiades code).
- **Status.** Implemented.

### Admin panel screens

#### 3.29 Pleiades screens in the admin panel

- **What it does.** A "Pleiades" menu group with seven pages: Cluster, Workers, Model catalog, Quotas, Auto choices, IP allowlist and Audit log. The Cluster and Workers pages are feature 3.32. They read and write the `/pleiades/admin/*` routes of `server/`, in Portuguese or English.
- **Why upstream does not cover it.** The features behind the screens do not exist upstream.
- **Where.** Panel source `gateway/litellm/ui/litellm-dashboard/src/components/pleiades/`, `src/components/PleiadesNav.tsx`, `src/lib/pleiades/`, `src/lib/http/pleiadesFetch.ts` and one route per screen under `src/app/(dashboard)/pleiades-*`. Server side: `server/admin/`.
- **Status.** Implemented (specs `pleiades-gateway` and `worker-model-push-and-panel`). The earlier menus Measurements, Allocations and Worker codes no longer exist, and their old keys have no redirect.

#### 3.30 Model push and removal, fit preview and registry reader

- **What it does.** An administrator picks a worker and any Ollama model, and the gateway tells the worker to download it, with visible progress, cancel, and resume after a reconnection. Before the download the panel shows a fit preview: the estimated memory need against the usable memory, and the download size against the free disk minus a reserve. A model that does not fit, or whose size is unknown, is allowed only after a confirmation, and it still receives no jobs under the GPU-only rule. A cloud model, or a model that needs more disk than the worker has, is refused even with a confirmation. An installed model can also be deleted unless it is allocated or in use. The gateway reads model metadata only from a configured mirror host or the public registry, and every action is admin-only and audited. The model picker offers the catalog, the models seen in the cluster and a curated list.
- **Why upstream does not cover it.** LiteLLM forwards to endpoints that exist already. It cannot order a user machine to download a model, or estimate if a model fits on it.
- **Where.** `server/workers/model_push.py`, `server/workers/model_push_routes.py`, `server/workers/model_operations.py`, `server/workers/model_registry.py`, `server/workers/curated_models.py`, `worker/cli/model_push.py`, the `model_push*` and `model_remove*` messages in `server/workers/protocol.py`, migration `0012`, and the Worker detail of the panel (`AddModelPanel.tsx`, `WorkerModelsTab.tsx`). Settings and procedures are in [operations.md](operations.md#models-from-the-panel).
- **Status.** Implemented (spec `worker-model-push-and-panel`). Manual acceptance on a pilot worker is still to do.

#### 3.31 Agent version and worker auto-update

- **What it does.** The gateway stores and shows the version and the capabilities of every worker agent and marks outdated ones. The agent updates itself from the gateway's bundle manifest while idle, with size, checksum and signature verification, and goes back to the earlier version if the new build does not reconnect.
- **Why upstream does not cover it.** LiteLLM has no worker agents to update.
- **Where.** `server/workers/agent_update.py`, `server/workers/agent_update_routes.py`, `worker/cli/auto_update.py`, the helper `pleiades-worker-swap`, and the `agent_update_status` message. Behavior in [operations.md](operations.md#worker-auto-update).
- **Status.** Implemented (spec `worker-model-push-and-panel`). On Linux the standard install does not update itself, see the limits in operations.md.

#### 3.32 Cluster and Workers pages

- **What it does.** The Cluster page answers "is the fleet healthy and is there capacity": summary cards, an alert list, four charts (requests and tokens, job time, VRAM per worker, jobs by model) with a range of 24 hours, 7 days or 30 days, and a collapsible topology. The Workers page lists every worker with search, filters, sort and quick actions, and an Add worker button. One worker opens in the same page (`?worker=<id>`) with the tabs Models, Measurements, Activity and Settings. The pages follow the light and dark themes, and show every text, number and date in the language of the panel.
- **Why upstream does not cover it.** The data behind the pages (workers, models on workers, operations, measurements) does not exist upstream.
- **Where.** Panel source `src/components/pleiades/` (`ClusterScreen.tsx`, `WorkersScreen.tsx`, `FleetScreen.tsx`, `WorkerDetailScreen.tsx` and the tab files), `src/lib/pleiades/`, and on the server `server/admin/overview*.py`, `server/admin/worker_detail.py`, `server/admin/worker_rows.py` and `server/workers/worker_settings.py`.
- **Status.** Implemented (spec `worker-model-push-and-panel`). The Settings tab starts and ends a pause through the routes of section 3.1.

## 4. What Pleiades changed or removed inside the LiteLLM code

### Identity and language

- **Rebranding and neutrality.** Name, logos, favicon, fonts and colors are Pleiades. The upstream name and logo remain only in the About screen and in `public/licenses/NOTICE.txt`, which carry the credit and the MIT text. `scripts/scan-panel-brand.py` enforces this. The upstream logo files in the panel and in the proxy are deleted.
- **Language and theme.** The panel offers four languages (English, Portuguese of Brazil, Spanish and Chinese), chosen from the browser language, with English as the fallback. A light and dark switch follows the system until the user picks the other theme. See `docs/operations.md`.
- **New screens.** The Pleiades screens (3.29), an About screen and a local Documentation screen that replaces links to the upstream documentation.

### Services removed or blocked

- **Telemetry.** The Telemetry page and its banner are deleted, and telemetry is switched off at boot.
- **Analytics and external links.** The panel has no analytics script. The blog feed, the "what is new" card, the release notice and the community and chat buttons are removed. Every link to upstream documentation, website or repositories is rewritten to the local Documentation screen.
- **Calls to upstream services.** Price map, blog, release feed, policy templates, presets, password breach check and tokenizers are switched to bundled or offline mode (see 3.26). No upstream Python file changes for this.
- **Enterprise code.** The `litellm/enterprise` directory and the link to it from the proxy are deleted. The `litellm-enterprise` dependency is removed. `scripts/update-gateway` deletes the directory again after every update. The enterprise code is under a commercial license and must never be in this repository.
- **Upstream single sign-on.** Replaced by the OIDC sign-in in 3.17. The one changed proxy file here is `litellm/proxy/discovery_endpoints/ui_discovery_endpoints.py`, which reports SSO as configured and sends the login page to it when `PLEIADES_SSO_ISSUER` is set. Password sign-in routes answer 404.
- **Cost export dependency.** `polars` is uninstalled in the image build, because only optional export integrations use it.

### Small edits in the proxy and types

| File | Change |
| --- | --- |
| `litellm/proxy/discovery_endpoints/ui_discovery_endpoints.py` | SSO reporting described above. |
| `litellm/proxy/proxy_server.py` | `/get_image` answers 404 when no custom logo is configured, because the upstream logo files were deleted. |
| `litellm/proxy/public_endpoints/provider_create_fields.json` | Product name in the provider label shown in the panel. |
| `litellm/types/proxy/guardrails/guardrail_hooks/litellm_content_filter.py` | The label "Pleiades Content Filter" shown in the panel. |
| `pyproject.toml`, `uv.lock` | Enterprise dependency removed, `authlib` added for the panel sign-in, lock file regenerated, and a security upgrade of one dependency. |

### Settings, not code

`ROOT_REDIRECT_URL=/ui/` and `DOCS_URL=/docs` are upstream settings, set in `deploy/docker-compose.yml`. They send `/` to the panel and move the API reference to `/docs` on the admin port. No upstream file changed for them. See [operations.md](operations.md).

### Panel tests and tooling

Upstream panel tests that expected the old name, links, English-only text or system theme follow the new identity. The test setup runs in English and UTC and replaces the local font loader. Dependency overrides in the panel `package.json` fix findings of `npm audit`. A Playwright configuration and a spec cover the Pleiades screens in `gateway/tests/e2e/ui`.

### Container image

The upstream Dockerfile is unchanged and unused. Pleiades builds `deploy/Dockerfile.gateway`, described in 3.25. The decisions and reasons are in the "Container image" table of `gateway/UPSTREAM.md`.

### Not changed

The router, the provider adapters, the Rust extension, the Prisma schema and the rest of the proxy and panel code are upstream files.

## 5. Planned, not implemented yet

Nothing from the spec [worker-model-push-and-panel](../.kiro/specs/worker-model-push-and-panel/requirements.md) is planned any more: it is implemented and described in sections 3.1 and 3.30 to 3.32. Other open items are in [TODO.md](TODO.md).

Items not done: embeddings and audio transcription through workers, pinning vLLM processes to chosen GPUs, a "My GPU" screen in Rocket Desktop, and the institutional identity provider.

## 6. How to keep this document accurate

Each spec or change that adds, removes or edits a file inside `gateway/` updates this document in the same change, and records the file in [gateway/UPSTREAM.md](../gateway/UPSTREAM.md). A new Pleiades feature outside the fork gets a subsection in section 3. A feature that ships moves out of section 5. When LiteLLM is updated with `python scripts/update-gateway <tag>` (see [operations.md](operations.md#update-the-litellm-base)), update the base in section 1 and re-check sections 2 and 4.

Verify. To list the files Pleiades touched inside the fork (status letters `M`, `A`, `D`), run from the repository root. The first command fetches the upstream tag (depth 1) and the second compares its tree with `gateway/`:

```text
git fetch --depth=1 --no-tags https://github.com/BerriAI/litellm.git refs/tags/v1.113.2
git diff --no-renames --name-status 'FETCH_HEAD^{tree}' HEAD:gateway
```

Do not use the result for statistics. Use it to find which areas to describe.

### Glossary

| Term | Meaning |
| --- | --- |
| Upstream | The original LiteLLM project by Berri AI, the source of `gateway/`. |
| Fork | A copy of an open source project that can change on its own. Here, `gateway/`. |
| Gateway | The Pleiades server: LiteLLM plus the code in `server/`. |
| Proxy | The LiteLLM server that receives requests and sends them to models. |
| Provider | An adapter that talks to one model service. `pleiades` is the provider that sends work to workers. |
| Panel | The web administration screens. |
| Worker | The Pleiades agent on a GPU machine that runs the models. |
| Hub | The part of the gateway that accepts worker connections. |
| Runtime | The program that runs models on a worker: Ollama or vLLM. |
| Owner | The person whose computer is a personal worker. |
| Shared worker | A worker that serves the whole cluster. |
| Catalog | The central list of models, with states and profiles. |
| Allocation | The set of models a worker serves. |
| Fit | Whether a model fits in the GPU memory of a worker. |
| Quota | The limit of weighted tokens per person (Rocket Web user id) in a time window. |
| Reservation | The estimate of a request's weighted tokens that the gateway holds from admission until the request settles. |
| Weighted token | A token multiplied by the multiplier of the model. |
| Auto | The model name that lets the gateway choose the model. |
| Platform CA | The private certificate authority that signs the server certificates until the institution provides its own. |
| OIDC and SSO | Sign-in through an identity provider such as Keycloak. |
| Enterprise code | Part of LiteLLM under a paid license. It is not in this repository. |
| Prisma and Alembic | Prisma is the database layer of LiteLLM and owns the `public` schema. Alembic manages the Pleiades schema. |
| Offline mode | LiteLLM settings that use bundled data instead of downloading from the internet. |
