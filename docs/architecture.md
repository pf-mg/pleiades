# Architecture

Architecture of Pleiades 1.0.0. What is still planned is in [ROADMAP.md](ROADMAP.md). Decisions are in [decisions.md](decisions.md).

## Components

| Component | What it is | Repository |
|---|---|---|
| Rocket desktop | Desktop client. A fork of OpenWork (Electron, Node). Users chat and run tasks here. | Rocket |
| Rocket web | Web chat. A fork of Open WebUI v0.6.5 with generic OIDC login and personal API keys. Shown to users as "Rocket". | Rocket (`web/`) |
| Pleiades | A fork of LiteLLM (ADR 13). Adds quotas, usage, workers and a dashboard. | Pleiades (this one) |
| LiteLLM | Upstream proxy, pinned version. Routing, budgets, billing, streaming. Its code is not copied here. | upstream |
| Workers | Processes on GPU machines. Pull jobs, run them on vLLM, report hardware and heartbeat. | Pleiades |
| vLLM | Inference runtime on each worker (or on an external OpenAI-compatible upstream). | upstream |
| Identity provider | Any OIDC provider. Configured in Rocket web by environment variables. | external |

Users are identified by e-mail. Quotas, usage and audit records are keyed by e-mail.

## Flow

1. The user signs in to Rocket web through the OIDC provider.
2. In Rocket web the user generates a personal API key.
3. The user pastes the key into Rocket desktop (or any OpenAI-compatible client).
4. The client calls Pleiades with the key as a Bearer token.
5. Pleiades validates the key against a Rocket web endpoint that returns the e-mail and role, and caches only a short-lived hash.
6. Pleiades applies the user's quota (5-hour, weekly and monthly windows) and the model whitelist.
7. Pleiades queues the job. A worker with the model and free capacity pulls it, runs it on vLLM and streams the result back.
8. Usage is recorded against the e-mail.

Rocket web chat can also call Pleiades directly, with the user's e-mail forwarded in headers.

```mermaid
flowchart LR
    user([User])
    idp[OIDC provider]
    desktop["Rocket desktop<br/>(OpenWork fork)"]
    web["Rocket web<br/>(Open WebUI v0.6.5 fork)"]
    subgraph pl["Pleiades (LiteLLM fork)"]
        api["API, auth, quotas, usage"]
        queue[("Postgres<br/>jobs, quotas, audit")]
        dash["Dashboard (React)"]
    end
    subgraph gpu["GPU machines"]
        w1["Worker + vLLM"]
        w2["Worker + vLLM"]
    end
    ext["External OpenAI-compatible upstream"]

    user --> web
    user --> desktop
    web -- OIDC login --> idp
    web -. "personal API key" .-> user
    desktop -- "Bearer key" --> api
    web -- "chat, user e-mail in headers" --> api
    api -- "validate key (e-mail, role)" --> web
    api <--> queue
    dash --> api
    w1 -- "pull jobs, heartbeat (outbound only)" --> api
    w2 -- "pull jobs, heartbeat (outbound only)" --> api
    api --> ext
```

Workers only open outbound connections. Pleiades never calls a worker, so workers need no inbound firewall rule. The runtime on each worker listens on loopback only.

## Credentials

| Credential | Held by | Used for |
|---|---|---|
| Personal API key | User | Inference and personal usage. Generated in Rocket web. |
| Worker credential | Worker | Fetch jobs, send heartbeat. Never authorizes inference. |
| Administrator access | People in a configured administrator list | Dashboard and administration. |
| Pleiades service key for Rocket web | Pleiades | Calls the key-validation endpoint, if the endpoint needs one. |

## Configuration

Everything that changes per environment comes from environment variables. The real values live only in a local, git-ignored `.env`. `deploy/.env.example` lists the variable names the application reads, with placeholders.

| Variable | Meaning |
|---|---|
| `PLEIADES_SERVER_URL` | Base URL of the worker port (4001) that a worker registers with and connects to. |
| `OPENWEBUI_BASE_URL` | Base URL of Rocket web, used to validate personal keys. |
| `OPENWEBUI_API_KEY` | Service key for Rocket web, if needed. |
| `PLEIADES_WORKER_RUNTIME` | Runtime a worker uses: `auto` (default), `ollama` or `vllm`. |
| `OLLAMA_URL` | Ollama address, loopback only. |
| `PLEIADES_VLLM_URL` | vLLM address, loopback only. Default `http://127.0.0.1:8001`. |
| `PLEIADES_VLLM_API_KEY` | Optional key a worker sends to its local vLLM. |
| `PLEIADES_WORKER_RUNTIME_PREFERENCE` | Which runtime wins when both serve the same model name. Default `ollama,vllm`. |
| `PLEIADES_MODEL_SOURCES` | Host names a worker may download allocated models from, comma separated. Default `ollama.com,huggingface.co`. `local` also allows a vLLM model given as a path. Empty means no download. |
| `PLEIADES_VLLM_COMMAND` | Command that starts vLLM for an allocation (`<command> serve <model> ...`). Default `vllm`. |
| `PLEIADES_VLLM_START_TIMEOUT` | Seconds a worker waits for a `vllm serve` process to answer. Default 900. |
| `PLEIADES_SERVER_IP` | Deployment host address, for local scripts only. |

**Model allocation (Requirement 25).** The server sends `allocation` (`managed`, and for each model its `vllm_args`) when a worker connects and whenever the allocation changes. The worker answers with `models` (what it announces now) and `allocation_result` (`ready`, `refused` or `failed` per model). A worker with no active allocation is not managed and announces every model its runtime lists. With Ollama, the worker runs `/api/pull` for a model that is not installed and stops announcing the ones that left. It never deletes a model. With vLLM, it starts one `vllm serve` per model on 127.0.0.1 with a random API key and the profile arguments, and stops the process when the model leaves. Only these arguments are accepted: `tensor_parallel_size`, `pipeline_parallel_size`, `gpu_memory_utilization`, `max_model_len`, `max_num_seqs`, `max_num_batched_tokens`, `dtype`, `quantization`, `kv_cache_dtype`, `enforce_eager`, `enable_prefix_caching` and `reasoning_parser`. A model from a source outside `PLEIADES_MODEL_SOURCES` is refused and nothing is downloaded. An allocation of a personal worker that waits for the owner (`pending_owner`) is not sent.

In the stack itself, ports, bind address, image tags, memory limits, the OIDC provider (issuer, client id and secret) and the allowed e-mail domains are also set by environment variables. Use placeholders such as `<SERVER_IP>`, `<MASTER_KEY>` and `<WORKER_TOKEN>` in documents.

## What each repository holds

| Repository | Holds |
|---|---|
| Pleiades | The LiteLLM fork, workers, dashboard, migrations, stack deployment files, these docs. |
| Rocket | Rocket desktop (OpenWork fork) and Rocket web (`web/`, an overlay on pinned Open WebUI v0.6.5 with the Rocket identity). No Open WebUI code is copied into the repository. |

Pleiades is a fork of LiteLLM (ADR 13, which supersedes the earlier patch decision in ADR 1). Code under LiteLLM's `enterprise/` directory is not copied.

## Model governance

Two lists decide which models a user can reach:

- the local list on each worker, which says what the worker is willing to share;
- the central list, which says what is allowed overall.

Both lists apply equally to every runtime. A model is available only when both allow it and a healthy worker (or upstream) serves it. When it is not available, the dashboard shows the reason.

## Data handling

Prompts, responses and file text are redacted by default. Store, log and display are independent switches, all off by default. The gateway keeps the same default: `store_prompts_in_spend_logs` is `false` in `deploy/gateway-config.yaml`, so the spend logs hold no prompt or response.

- `PLEIADES_PAYLOAD_TTL_HOURS` (default 24): once an hour the server clears `pleiades.jobs.payload` and deletes the `job_checkpoints` of jobs that finished before the TTL. Jobs still in progress are not touched.
- `PLEIADES_DEBUG_CONTENT_LOGGING=true` stores prompts and responses in the spend logs for debugging. While it is on (or while the gateway's own `STORE_PROMPTS_IN_SPEND_LOGS` is true), every HTML page of the panel shows a fixed red warning banner.
- `scripts/e2e-privacy.py` scans every table of the gateway and Pleiades schemas for the text of a test prompt and answer.

## Deployment topology (reference)

A generic layout. Names, addresses and ports are placeholders; use the documented defaults for ports.

```mermaid
flowchart LR
    subgraph ext["External network"]
        client["Clients (Rocket desktop, Rocket web)"]
        gw["Reverse proxy / gateway"]
    end

    subgraph host["Server host (<SERVER_HOSTNAME>)"]
        direction TB
        ifext["External interface<br/><SERVER_IP_EXTERNAL>"]
        ifint["Internal interface<br/><SERVER_IP>"]
        subgraph internal["Internal network only"]
            api["Pleiades server<br/>(default port)"]
            db[("Database<br/>worker registry, jobs, quotas")]
        end
        api --- db
    end

    subgraph workers["GPU machines (any network with outbound access)"]
        w1["Worker + runtime<br/>(loopback only)"]
        w2["Worker + runtime<br/>(loopback only)"]
    end

    client --> gw --> ifext
    ifext -.-> api
    ifint --> api
    w1 -- "register, pull jobs, heartbeat (outbound)" --> ifint
    w2 -- "register, pull jobs, heartbeat (outbound)" --> ifint
```

- The external interface carries the default route and outbound traffic. The internal interface reaches private ranges.
- Services (API, database, cache) bind to the internal interface only. Publish a service externally only through the gateway.
- No inventory of real machines is kept in this repository.

### Worker model (pull)

- Each worker registers itself with the server and fetches jobs over an outbound connection. The server never connects to a worker, so workers need no inbound firewall rule.
- The server stores the worker registry in its database.
- A worker registers once with a one-time registration code (`pleiades-worker register`, with `PLEIADES_SERVER_URL` and `PLEIADES_REGISTRATION_CODE`) and keeps its token in its own file in `PLEIADES_WORKER_HOME`.
- A worker serves models from a local runtime. Two runtimes are supported, Ollama and vLLM, each behind one adapter interface. With `PLEIADES_WORKER_RUNTIME=auto` the worker probes both, and with `ollama` or `vllm` it uses only that one. Each model it announces carries a runtime tag (`models: [{name, runtime}]`), and the server stores the tag per worker and model. A worker with no reachable runtime keeps running and probes again on every heartbeat.
- Each runtime is checked for loopback-only access on its own. The server dispatches a job only to a worker whose runtime for that model is safe.
### Removed names

The v0 prototype called workers "nodes". Every "node" alias (variables, routes, JSON fields, `node-config.json` and wrapper scripts) was removed with the prototype. See [removed-v0.md](removed-v0.md).

### Open items

1. Keep a GPU inventory (hosts, GPU models, VRAM) outside this repository.
2. Remove unused services (for example the cache) that listen on all interfaces.
3. Confirm the role of each network of the server host with the infrastructure team.
