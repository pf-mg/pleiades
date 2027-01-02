# Decisions

Short architecture decision records. Each has Context, Decision and Consequences.

## ADR 1: Patch over LiteLLM, not a fork (superseded by ADR 13)

**Context.** The product needs budgets, billing, streaming and a model proxy. LiteLLM provides these. It lacks pull workers, idle-hardware quotas and job resume. A fork means carrying a large codebase, and part of it has a separate license.

**Decision.** Pleiades is a patch over a pinned upstream LiteLLM release. The repository holds no LiteLLM code. It uses official extension points first (custom auth, callbacks and hooks, custom providers, extra routes, configuration) and version-controlled patch files only as a last resort. The enterprise-licensed parts are not used.

**Consequences.** Each LiteLLM release needs revalidation and possibly a rebase. Internal APIs may change without notice. Some features may not fit the extension points and may need a service beside LiteLLM. Security fixes come from upstream, so the pinned version must be kept current. The Phase 2 evaluation confirms or changes this decision.

## ADR 2: Rocket web is a fork of Open WebUI v0.6.5

**Context.** The web chat needs the Rocket identity. Open WebUI licensing changed after v0.6.5 and added a branding clause that restricts replacing its name and logo for deployments above a user threshold.

**Decision.** Rocket web is based on Open WebUI v0.6.5, the last release before that clause, with the Rocket identity applied as an overlay on a pinned version. Credit to Open WebUI is kept.

**Consequences.** Security fixes made upstream after v0.6.5 must be reviewed and ported by hand. Moving to a newer release requires a new license check.

## ADR 3: Generic OIDC login, provider set by environment

**Context.** The identity provider differs between environments and may change.

**Decision.** Rocket web signs users in with a generic OIDC client. Issuer, client id, client secret and scopes come from environment variables. No provider is named in the code.

**Consequences.** Any compliant provider works. Deployments must supply the variables. Users are identified by the e-mail claim.

## ADR 4: Users are identified by e-mail and keys are personal

**Context.** Quotas must follow the person. A key that carries the quota can be bypassed by creating another key.

**Decision.** The user's e-mail is the identifier. The key is generated in Rocket web, pasted in Rocket desktop and validated by Pleiades through a Rocket web endpoint that returns the e-mail and role. Pleiades never stores or logs the key. It may keep a short-lived hash as a cache.

**Consequences.** If Rocket web is down, new key validations fail until the cache is warm or the service returns. Rocket web must allow the validation route for API keys. The key is as sensitive as a password.

## ADR 5: Allowed e-mail domains are set by an administrator in Rocket web

**Context.** Access must be limited to some e-mail domains, and that list changes over time.

**Decision.** An administrator configures the allowed domains in Rocket web. Pleiades may also check the domain as an optional second layer, set by environment.

**Consequences.** Rocket web is the main control. The second check in Pleiades protects against a misconfigured Rocket web, at the cost of one more setting.

## ADR 6: Operational and consumption credentials are separate

**Context.** The prototype showed that mixing credentials, for example an admin key stored in a browser to run chats, exposes the whole system.

**Decision.** Operational credentials (administrator access, worker credential) never authorize inference. Consumption credentials (personal keys) never authorize administration or worker actions. Chat clients never hold an administrator key.

**Consequences.** More credential types to issue and rotate. A leaked key limits the damage to its own role.

## ADR 7: Sensitive data is redacted by default

**Context.** Prompts, responses and file text can hold sensitive content. LiteLLM may write them to spend logs.

**Decision.** Prompts, responses, file text and raw payloads are redacted by default. Store, log and display are independent switches, all off by default. Debug or pilot modes are explicit and temporary. Payloads have a retention limit.

**Consequences.** Debugging needs an explicit switch. The Phase 2 report must show how to keep this default in LiteLLM.

## ADR 8: Model governance with a local and a central whitelist

**Context.** Owners of GPU machines decide what they share. Administrators decide what is allowed overall.

**Decision.** A model is available only when the worker's local list and the central list both allow it. A worker that cannot fetch the central policy runs no jobs.

**Consequences.** Two lists to keep in step. The dashboard must show why a model is unavailable.

## ADR 9: The v0 prototype is superseded

**Context.** The v0 prototype (single server, push to workers, SQLite, Redis in compose, Streamlit dashboard, one key per application) proved the credential and governance model. Its transport, storage and quota design do not scale to the target.

**Decision.** The prototype stays in the repository until Phase 3 replaces it. Gaps in it are listed in the roadmap and are not fixed in place. Its useful content was moved into the roadmap and these documents.

**Consequences.** The prototype is not a base for new features. Its tests and scripts are removed or rewritten with the code they cover.

**Update.** The prototype code has been removed. See [architecture.md](architecture.md).

## ADR 10: The public repository is neutral

**Context.** The repository is public. It must not expose real hosts, addresses, keys or the identity of any organization.

**Decision.** Documents and code use placeholders such as `<SERVER_IP>` and `<ADMIN_API_KEY>`. Real values live only in a local, git-ignored `.env`. A list of terms to avoid is kept locally outside the repository. A scanner script checks the working tree, paths, commit messages and commit trees against that list and against secret patterns. Commits and pushes happen only when the scanner reports nothing.

**Consequences.** Every change must pass the scanner. The terms list must be maintained by hand. The history of the old repository is not published.

## ADR 11: Documents in `docs/` are the source of truth

**Context.** Notes kept outside the repository are not versioned and contributors cannot see them.

**Decision.** `docs/TODO.md`, `docs/architecture.md` and `docs/decisions.md` (English, neutral) hold the plan, the design and the decisions.

**Consequences.** Plans and decisions must be updated in `docs/` when they change.

## ADR 12: "Worker" replaces "node", and runtimes are pluggable adapters

**Context.** The v0 prototype called the machines that run jobs "nodes". "Worker" is the term used across the roadmap and the other documents. The worker also needs to run more than one local runtime (Ollama and vLLM) without the server or the executor depending on a concrete runtime.

**Decision.**

- **Term.** "Worker" replaces "node" in code, routes, variables, scripts, logs and documents. The folders keep the `pleiades-` prefix: `pleiades-server`, `pleiades-worker` (formerly `pleiades-node`) and `pleiades-observatory`. Folders were moved with `git mv` to keep history.
- **No legacy aliases.** Old `node` names are not accepted anywhere: no environment variable aliases, routes, request fields, config files or wrapper scripts. Operators update their `.env` and scripts together with the deploy. Server and workers must be upgraded together.
- **Database.** The physical names (`nodes`, `node_models`, `node_id`, `ollama_safe_to_use`) are kept. The ORM uses new logical names (`Worker`, `WorkerModel`, `worker_id`) mapped onto them. The change adds `node_models.runtime` (default `'ollama'`), `nodes.vllm_safe_to_use` and `nodes.vllm_security_json`, and makes the model key `(node_id, model_name, runtime)`. The migration is idempotent and runs in one transaction with rollback. A database with no tables gets the final schema.
- **Rollback.** Because no table or column was renamed or dropped, the previous server version still opens the migrated database. It ignores the added columns. One caveat: a model advertised by two runtimes under the same name has two rows after the change, and the previous version assumes one row per name. Roll back only after removing the duplicate rows or while only one runtime is in use.
- **Runtimes.** The worker talks to local runtimes through one `LocalRuntime` interface and a `RuntimeRegistry`. Each adapter (Ollama, vLLM) reports models and generates text. Every advertised model carries one runtime tag. When the same name exists in both runtimes, the tag is chosen by `PLEIADES_WORKER_RUNTIME_PREFERENCE` (default `ollama,vllm`). The executor and the server dispatcher do not know which runtime serves a job. The dispatcher only selects workers whose runtime for that model is marked safe.
- **Runtime security.** Both runtimes must listen on loopback only, with no environment proxy. The vLLM URL defaults to `http://127.0.0.1:8001`. A vLLM runtime without an API key is allowed with a warning in warn-only mode and is blocked in strict mode. The API key is never logged, reported or sent to the server.

**Consequences.** One name per concept and no compatibility code to carry. Server and workers are upgraded together. Adding another runtime means adding one adapter and registering it, with no change to the executor.

## ADR 13: Pleiades is a fork of LiteLLM, versioned from 1.0.0

**Context.** ADR 1 chose a patch over a pinned LiteLLM release. The features Pleiades needs (pull workers, quotas on idle hardware, job resume, automatic model choice) do not fit LiteLLM's extension points well, and the root of the LiteLLM repository is MIT-licensed, which allows a fork.

**Decision.** Pleiades is a fork of LiteLLM. The first release is **Pleiades 1.0.0**. The earlier prototype is not numbered 0.x. Images and containers share one name, without the LiteLLM version in it (`pleiades-gateway:1.0.0` runs in the container `pleiades-gateway`).

- **Base and import.** The fork starts from LiteLLM **v1.113.2**, the latest stable tag on 2026-12-09. It is imported into `gateway/`, so later upstream tags can be merged with `scripts/update-gateway`. `gateway/UPSTREAM.md` records the version, the commit, the date, the removed paths and every change made to upstream files.
- **Enterprise code is removed.** `litellm/enterprise/` has a separate commercial license ("BerriAI Enterprise"). It is deleted in the same commit as the import, and no code from it is read or copied. The `litellm-enterprise` dependency is removed from `pyproject.toml`. The imports of it in the proxy are already optional (inside `try`). License checks (`premium_user`) in MIT files are not bypassed or edited to unlock features. Any change on those lines is recorded in `UPSTREAM.md`.
- **Internal name.** The Python package stays `litellm`, so later upstream tags keep merging cleanly. Everything a user sees (dashboard, logs, docs, images, messages) uses the Pleiades name and identity. The LiteLLM name and logo appear only where the MIT license and the notices require them, and in an "About" screen.
- **Own code outside upstream files.** Pleiades code lives in `server/` and attaches to the gateway through its extension points (`custom_auth`, custom provider, callbacks, extra routes), not by editing upstream files.
- **Three ports.** One gateway process serves three listeners: the client port (4000, the LiteLLM default), the worker port (4001) and the admin port (4443, TLS). The port a request arrives on decides which routes it can reach. A reverse proxy in front adds TLS. The ports 80 and 443 are not used.
- **Own Postgres.** The deployment has a Postgres for Pleiades, separate from the Rocket web database. The gateway uses the `public` schema and the Pleiades tables use the `pleiades` schema, changed only by versioned migrations. There is no Redis.
- **Base images.** Images are built only on Docker Official Images or Docker Hardened Images (`dhi.io`). The Wolfi base of the upstream Dockerfile is not used. Third-party images are pinned to a version.

The license analysis, with sources and the legal review notice, is in [license.md](security.md#licensing).

**Consequences.** Pleiades carries the LiteLLM code it forks and must port upstream security fixes by hand, as Rocket web does for Open WebUI. Each upstream update goes through the same steps: pull the new tag, remove `litellm/enterprise/`, reapply the Pleiades identity and update `UPSTREAM.md`. Keeping the package name `litellm` and the Pleiades code outside upstream files keeps these conflicts small. The license of the forked version is reviewed before each import. Files under other licenses (for example Apache-2.0) keep their headers and are credited in `NOTICE`. Supersedes ADR 1.

## ADR 14: Hardened images for every container, and the release quality gates

**Context.** The quality gates scanned the three images of the stack. The Docker Official Images of Postgres (`postgres:17.12`, Debian with `gosu`) and Caddy (`caddy:2.11.9-alpine`) carried critical, high and medium vulnerabilities that already had fixes, in OpenSSL, glibc, zstd, BusyBox and the Go standard library of `gosu` and Caddy, and no newer tag of either image had them yet. The gateway image carried fixable findings only in the npm that came with the Node binary (`tar`, `glob`, `minimatch`) and in the Python package `filelock`.

**Decision.**

- **Postgres and Caddy come from Docker Hardened Images**, `dhi.io/postgres:17` and `dhi.io/caddy:2`, pinned by digest. ADR 13 already allows them. Both scanned with no critical, high or medium finding that has a fix.
- **The proxy needs no shell.** The hardened Caddy image has no `/bin/sh`, so the Caddyfile generator script was replaced by a static `deploy/caddy/Caddyfile` that imports `public_<PLEIADES_TLS>.caddy` and `admin_<PLEIADES_ADMIN_TLS>.caddy`. The variables and their values did not change, and an unknown value still stops the proxy at start. The proxy runs as a non-root user with a read-only root file system.
- **New volumes.** The hardened images run as other users and keep their data in other paths, so the compose file uses new volumes (`pleiades-postgres-17`, `pleiades-caddy-data`, `pleiades-caddy-config`). The old ones are kept for a rollback. Moving data is a dump and a restore ([operations.md](operations.md)).
- **No npm in the gateway image.** The runtime stage copies only the `node` binary, which the Prisma CLI needs. npm and its bundled packages are not shipped.
- **Release gates.** A release passes when the Python tests (with the property tests), the panel tests, the neutrality and secret scans, Trivy and Docker Scout on the three images, Semgrep on `server/`, `worker/` and `scripts/`, and `pip-audit` and `npm audit` on the dependencies show no critical, high or medium finding that has a fix. Findings without a fix are listed with a reason in [security-findings.md](security.md#latest-results) and checked again at each run. Reports are kept outside the repository.
- **Locale-independent panel tests.** The upstream panel tests assume English formatting and UTC. The test setup fixes both (`tests/defaultLocale.ts`, `process.env.TZ`), so the result does not depend on the machine. Tests that checked the LiteLLM name in the panel now check the Pleiades name.

**Consequences.** Base image updates come from the hardened catalog, which needs a login to `dhi.io` on the build and deployment hosts. A host that ran the official images moves its data once with a dump and a restore. The proxy health check can only check that the configuration loads, because the image has no HTTP client. A crash still ends the container and the restart policy brings it back.
## ADR 15: The secret scanner skips private keys, certificate files and private addresses in the vendored gateway tree

**Context.** gateway/ is the vendored LiteLLM fork (ADR 13). Its upstream tests, fixtures and UI code contain PEM private key headers (dummy keys used to test redaction and credential forms) and a public key file (gateway/litellm/proxy/auth/public_key.pem). scripts/scan-secrets.py reported them as secret:private-key and secret:cert-file. Its upstream tests and examples also contain private-network addresses, reported as secret:private-ip. They are not Pleiades credentials, and editing them would make every upstream update conflict.

**Decision.** scripts/scan-secrets.py does not apply secret:private-key, secret:cert-file and secret:private-ip to paths under gateway/. Every other rule still applies there, and every rule applies to every other path. There is no per-finding allowlist. The exemption is a path prefix plus a fixed list of three labels in the script, covered by a unit test.

**Consequences.** A real key or internal address committed under gateway/ would not be reported by this scanner. The .gitignore rules for key and certificate extensions and review of changes to gateway/ remain the controls there. Rocket and Rocket Web have no such exemption.

## ADR 16: The worker version is one number, stamped in the package and in the agent, and an agent updates only to a higher one

**Context.** The Worker_Agent updates itself from the Bundle_Manifest. The first build with that code and the build before it both reported `1.0.0`, so a worker from the earlier commit could never see the new bundle as newer.

**Decision.** The version of the Worker_Bundles and of `manifest.json` is `version` in `worker/pyproject.toml`, and it must equal `VERSION` in `worker/cli/agent.py` (the Agent_Version). `scripts/build-worker-bundle.py` refuses to build when they differ, and a test checks it. Versions have up to four numeric components compared as numbers; an unparseable text is never newer. The auto-update build is `1.1.2`. Every change that has to reach the fleet raises both numbers. Two decisions follow: an attempt is made once per version, and a `failed` or `rolled_back` version is not tried again until the manifest names a higher one.

**Consequences.** Forgetting to raise the number means the fleet does not update, which the Panel shows as no "outdated" workers. A worker from the build before `1.1.0` has no updater and is installed again once. The same text of this decision is in [operations.md](operations.md#worker-auto-update).

## ADR 17: Distributed inference Workers: no LiteLLM routing, Auto in the gateway, GPU only

**Context.** The `distributed-inference-workers` spec adds a managed runtime, External Backends, a video memory planner and an Auto model that can choose among Worker and backend models. Pleiades already owns scheduling through its job queue, leases, preemption and quotas. LiteLLM offers its own retries, fallbacks and routing strategies, which would act without knowing the Pleiades state.

**Decision.**

- **LiteLLM retries, fallbacks and routing strategies stay off for Pleiades models.** The gateway configuration keeps `num_retries: 0` and sets no `fallbacks` and no `routing_strategy` for them. The Pleiades provider decides where a request runs and what happens on failure. A retry or fallback made by LiteLLM could send a request to a model the policy or the quota did not admit, or repeat a job that already has a lease.
- **Auto stays in the Gateway.** The Auto_Router remains a keyword classifier inside the gateway. It does not move to a Worker or to a separate service. A change to the classifier is decided from the Auto_Evaluation_Report, which compares it with fixed-tier baselines using recorded Auto_Decision data.
- **Workers are GPU only.** A model is accepted only when it fits fully in NVIDIA video memory. There is no CPU or partial offload placement, and no CPU or Vulkan value for `fit_basis`. A Worker without a usable NVIDIA GPU advertises no model.
- **This spec supersedes `worker-vram-safety`.** The planner, context choice, admission, state machine, retry guard and events of that held spec are absorbed here and made runtime-neutral. `worker-vram-safety` is not executed, and its migration number 0017 is reused by this spec.

**Consequences.** Failure handling and re-dispatch exist in one place, the Pleiades broker, so a request cannot be served twice by two layers. Changing LiteLLM routing for these models needs a new decision. CPU-only machines cannot serve models. Work planned under `worker-vram-safety` is tracked only in `distributed-inference-workers`.
## ADR 18: llama.cpp is the default Worker runtime; Ollama and vLLM stay as detected runtimes
**Context.** The Worker supported Ollama and vLLM and installed Ollama on Windows. The managed llama.cpp runtime of `distributed-inference-workers` runs one `llama-server` process per model with a fixed context size. The llama.cpp project publishes official CUDA builds for Windows and Linux, with a SHA-256 digest for each release asset.
**Decision.**
- **llama.cpp is the default runtime.** The Worker installers (`install.ps1` and `install.sh`) install it after the Worker files are in place, by running `python -m cli runtime install llamacpp`. The command picks the asset by operating system and by the NVIDIA driver (CUDA 13 from driver 580, CUDA 12 from driver 525), downloads the llama archive and the CUDA runtime archive of the pinned release tag over HTTPS, checks both against the SHA-256 in `worker/runtimes/llamacpp_pin.json` before extracting, runs `llama-server --version`, and only then switches the `current` pointer. It refuses without a readable NVIDIA driver. `-NoLlamaCpp` (Windows) and `--no-llamacpp` (Linux) skip it.
- **A failed install does not fail the Worker install.** The installer prints the cause and the retry command and goes on. The Worker keeps working with the runtimes it detects.
- **Ollama and vLLM are kept as detected runtimes.** They are used when they answer. The Windows installer no longer downloads Ollama for a Worker that has llama.cpp, and it saves the runtime setting `auto` instead of `ollama`.
- **Preference.** When several runtimes can serve a model, the Worker prefers llama.cpp, then Ollama, then vLLM. An allocation can name a runtime, and then only that runtime is used. The Administrator chooses it per model in an allocation (`worker_allocations.runtime`). Empty means the Worker's preference. The server accepts a name only when the Worker reports that runtime.
- **Why.** The official pinned builds exist for CUDA on Windows and on Linux and carry published digests, so the install can be verified without trusting a mirror. One process per model with a fixed context size means the video memory a model needs is known before it loads, and the Worker has no CPU fallback to switch off (`--n-gpu-layers 999`, no mmap). That gives exact VRAM control for the GPU-only rule of ADR 17.
**Consequences.** A Worker without an NVIDIA driver gets no llama.cpp and depends on Ollama or vLLM, as before. Moving to a new llama.cpp release means changing the tag and the digests in the pin file and raising the Worker version. The model download for llama.cpp (GGUF from Hugging Face) is a separate change. Until the llama.cpp adapter can install models, a Worker in `auto` mode still pulls new allocation models through Ollama. An older Windows install that saved `"runtime": "ollama"` keeps that value and does not discover llama.cpp until the value is changed to `auto`.

