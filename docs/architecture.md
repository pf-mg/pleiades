# Architecture

Architecture of Pleiades 1.0.0. What is still planned is in [ROADMAP.md](ROADMAP.md). Decisions are in [decisions.md](decisions.md). How to run it is in [operations.md](operations.md).

## Components

| Component | What it is | Repository |
|---|---|---|
| Rocket Desktop | Desktop client. A fork of OpenWork (Electron, Node). Calls Pleiades with the user's personal key. | `rocket` |
| Rocket Web | Web chat. A fork of Open WebUI v0.6.5 with generic OIDC login. Issues the personal keys and validates them for Pleiades. | `rocket-web` |
| Pleiades gateway | A fork of LiteLLM v1.113.2 in `gateway/` (ADR 13), with the Pleiades code from `server/` attached through its extension points. One process with three listeners: client API, workers and panel. | `pleiades` |
| Panel | The LiteLLM admin panel with the Pleiades identity and the cluster screens. pt-BR by default, English available. Sign-in by OIDC only. | `pleiades` (`gateway/litellm/ui/`) |
| Workers | The agent in `worker/`, on machines with a GPU. Opens a WebSocket to the worker port, receives jobs, runs them on the local runtime and streams the result back. | `pleiades` |
| Runtimes | Ollama or vLLM on each worker machine, bound to loopback. | upstream |
| PostgreSQL | One database for the gateway (schema `public`, Prisma) and Pleiades (schema `pleiades`, Alembic): jobs, workers, quotas, usage, catalog, audit. There is no Redis. | upstream |
| Reverse proxy | Caddy. TLS termination and the only container with published ports. | upstream |
| Identity provider | Any OIDC provider, used by Rocket Web for users and by the panel for administrators. | external |

Users are identified by e-mail. Quotas, usage and audit records are keyed by e-mail. Models run on the workers, never on the gateway.

## Containers and ports

```mermaid
flowchart LR
    desktop["Rocket Desktop"]
    web["Rocket Web"]
    admin([Administrator browser])
    idp[OIDC provider]
    subgraph host["Host, compose project pleiades"]
        proxy["pleiades-proxy<br/>Caddy"]
        subgraph gw["pleiades-gateway"]
            client["client listener :8000<br/>OpenAI-compatible API"]
            wport["worker listener :8001<br/>WebSocket"]
            panel["admin listener :8002<br/>panel and admin routes"]
            core["LiteLLM core + server/<br/>auth, quotas, Auto, job queue"]
        end
        db[("pleiades-postgres<br/>127.0.0.1:4002 only")]
    end
    subgraph gpu["GPU machines"]
        worker["pleiades-worker"]
        runtime["Ollama or vLLM<br/>loopback only"]
    end
    desktop -- "4000, personal key" --> proxy
    web -- "4000, service key + user e-mail" --> proxy
    admin -- "4443, TLS" --> proxy
    worker -- "4001, outbound WebSocket" --> proxy
    proxy --> client
    proxy --> wport
    proxy --> panel
    client --> core
    wport --> core
    panel --> core
    core <--> db
    core -- "validate personal key" --> web
    panel -- "SSO" --> idp
    worker --> runtime
```

The port a request arrives on decides which routes it can reach (Requirement 19). A client route on the worker port, or an admin route on the client port, answers 404. The gateway container publishes no port. Ports 80 and 443 are never used, because other services on the pilot host own them.

| Host port | Variable | Listener | Who uses it |
|---|---|---|---|
| 4000 | `PLEIADES_PORT` | client API | Rocket Web, Rocket Desktop, any OpenAI-compatible client |
| 4001 | `PLEIADES_WORKER_PORT` | workers | Worker agents |
| 4443 | `PLEIADES_ADMIN_PORT` | panel and administration, TLS by default | Administrators |
| 4002 (127.0.0.1) | `PLEIADES_POSTGRES_PORT` | PostgreSQL | Maintenance on the host only |

## Request flow

```mermaid
sequenceDiagram
    participant C as Client (Rocket Desktop)
    participant G as Gateway
    participant R as Rocket Web
    participant Q as Postgres (job queue)
    participant W as Worker
    C->>G: POST /v1/chat/completions (Bearer personal key)
    G->>R: GET /api/v1/rocket/key-status
    R-->>G: id, name, e-mail, role
    G->>G: quota check (5 h, week, month), model access, Auto choice
    G->>Q: enqueue job for the model
    W->>Q: lease job (SKIP LOCKED) through the worker hub
    G-->>W: job over the WebSocket
    W->>W: run on Ollama or vLLM
    W-->>G: tokens (stream)
    G-->>C: SSE stream
    G->>Q: usage in weighted tokens, by e-mail
```

1. The user signs in to Rocket Web through the OIDC provider and generates a personal key there.
2. Rocket Desktop sends that key as a Bearer token. Rocket Web chat sends its service key and the user's e-mail in headers, and the gateway accepts the service key only from `PLEIADES_ROCKET_WEB_ADDRESSES`.
3. The gateway validates a personal key against Rocket Web and keeps only a short-lived hash of it (`PLEIADES_KEY_CACHE_SECONDS`).
4. The quota rules apply to the person. A user inside quota is served first. A user over quota gets a 429 with `Retry-After`, or waits in a low-priority queue, depending on `PLEIADES_OVER_QUOTA_MODE`. Jobs of users over quota can be preempted, with the partial output kept as a checkpoint.
5. The job queue lives in Postgres, per model, with a lease and a timeout. A failed attempt is retried after 10, 30 and 90 seconds on another worker, then ends as `max_retries_exceeded`.
6. The model `auto` picks a real model by the quality level the request needs, and `minha-gpu/<model>` sends the request to the user's own worker.
7. Usage is recorded in weighted tokens (tokens times the consumption multiplier of the model) against the e-mail.

## Credentials

| Credential | Held by | Used for |
|---|---|---|
| Personal key (`sk-...`) | User | Inference and personal usage. Generated in Rocket Web. |
| Rocket Web service key | Rocket Web | Chat on behalf of the signed-in user. Accepted only from the Rocket Web addresses. |
| Worker token | Worker | Opens the worker connection. Never authorizes inference or administration (ADR 6). |
| Registration code | Administrator, then the worker | One-time code that a new worker exchanges for its token. |
| Administrator session | People in `PLEIADES_ADMIN_EMAILS` | Panel and administration, after OIDC sign-in. |
| Master key (`PLEIADES_MASTER_KEY`) | Operator | Command-line maintenance only. |

## Images

Every image is a Docker Official Image or a Docker Hardened Image (`dhi.io`), pinned by digest (ADR 13 and ADR 14).

| Container | Image | Notes |
|---|---|---|
| `pleiades-gateway` | `pleiades-gateway:1.0.0`, built by `deploy/Dockerfile.gateway` | Runtime stage on `dhi.io/python:3.13`, no shell, no package manager, non-root (65532), read-only root file system. The Node binary is copied only to run the Prisma CLI. npm is not in the image. |
| `pleiades-postgres` | `dhi.io/postgres:17` | Runs as user 70. Data in the volume `pleiades-postgres-17`. |
| `pleiades-proxy` | `dhi.io/caddy:2` | No shell, non-root (65532), read-only root file system. The Caddyfile in `deploy/caddy/` picks the listener modes by file name. |

## Configuration

Everything that changes per environment comes from environment variables. The real values live only in a local, git-ignored `.env`. `deploy/.env.example` lists the variables of the gateway stack with placeholders. The worker reads its own variables:

| Variable | Meaning |
|---|---|
| `PLEIADES_SERVER_URL` | Base URL of the worker port (4001) that a worker registers with and connects to. |
| `PLEIADES_REGISTRATION_CODE` | One-time code used by `pleiades-worker register`. |
| `PLEIADES_WORKER_HOME` | Folder with the worker token and local state. |
| `PLEIADES_WORKER_RUNTIME` | Runtime a worker uses: `auto` (default), `ollama` or `vllm`. |
| `OLLAMA_URL` | Ollama address, loopback only. |
| `PLEIADES_VLLM_URL` | vLLM address, loopback only. Default `http://127.0.0.1:8001`. |
| `PLEIADES_VLLM_API_KEY` | Optional key a worker sends to its local vLLM. |
| `PLEIADES_MODEL_SOURCES` | Host names a worker may download allocated models from, comma separated. Default `ollama.com,huggingface.co`. `local` also allows a vLLM model given as a path. Empty means no download. |
| `PLEIADES_VLLM_COMMAND` | Command that starts vLLM for an allocation (`<command> serve <model> ...`). Default `vllm`. |
| `PLEIADES_VLLM_START_TIMEOUT` | Seconds a worker waits for a `vllm serve` process to answer. Default 900. |
| `PLEIADES_MAX_CONCURRENCY`, `PLEIADES_MODEL_CONCURRENCY` | Jobs the worker accepts at once, in total and per model. |

**Model allocation (Requirement 25).** The server sends `allocation` (`managed`, and for each model its `vllm_args`) when a worker connects and whenever the allocation changes. The worker answers with `models` (what it announces now) and `allocation_result` (`ready`, `refused` or `failed` per model). A worker with no active allocation is not managed and announces every model its runtime lists. With Ollama, the worker runs `/api/pull` for a model that is not installed and stops announcing the ones that left. It never deletes a model. With vLLM, it starts one `vllm serve` per model on 127.0.0.1 with a random API key and the profile arguments, and stops the process when the model leaves. Only these arguments are accepted: `tensor_parallel_size`, `pipeline_parallel_size`, `gpu_memory_utilization`, `max_model_len`, `max_num_seqs`, `max_num_batched_tokens`, `dtype`, `quantization`, `kv_cache_dtype`, `enforce_eager`, `enable_prefix_caching` and `reasoning_parser`. A model from a source outside `PLEIADES_MODEL_SOURCES` is refused and nothing is downloaded. An allocation of a personal worker that waits for the owner (`pending_owner`) is not sent.

In the stack itself, ports, bind address, image tags, memory limits and the OIDC provider of the panel (issuer, client id and secret) are also set by environment variables. Use placeholders such as `<SERVER_IP>`, `<MASTER_KEY>` and `<WORKER_TOKEN>` in documents.

## What each repository holds

| Repository | Holds |
|---|---|
| `pleiades` | The LiteLLM fork (`gateway/`), the Pleiades code (`server/`), the worker (`worker/`), deployment files (`deploy/`), scripts, tests and these documents. |
| `rocket-web` | Rocket Web, a fork of Open WebUI v0.6.5 with the Rocket identity. |
| `rocket` | Rocket Desktop, a fork of OpenWork. |

Code under LiteLLM's `enterprise/` directory is not in this repository and is never read or copied (ADR 13).

## Model governance

Two lists decide which models a user can reach:

- the local list on each worker, which says what the worker is willing to share;
- the central list, which says what is allowed overall.

Both lists apply equally to every runtime. A model is available only when both allow it and a healthy worker serves it. When it is not available, the panel shows the reason.

## Data handling

Prompts, responses and file text are redacted by default. Store, log and display are independent switches, all off by default. The gateway keeps the same default: `store_prompts_in_spend_logs` is `false` in `deploy/gateway-config.yaml`, so the spend logs hold no prompt or response.

- `PLEIADES_PAYLOAD_TTL_HOURS` (default 24): once an hour the server clears `pleiades.jobs.payload` and deletes the `job_checkpoints` of jobs that finished before the TTL. Jobs still in progress are not touched.
- `PLEIADES_DEBUG_CONTENT_LOGGING=true` stores prompts and responses in the spend logs for debugging. While it is on (or while the gateway's own `STORE_PROMPTS_IN_SPEND_LOGS` is true), every HTML page of the panel shows a fixed red warning banner.
- `scripts/e2e-privacy.py` scans every table of the gateway and Pleiades schemas for the text of a test prompt and answer.

## Deployment topology (reference)

A generic layout for a host shared with other services. Names and addresses are placeholders. The container view is in "Containers and ports" above.

- The three public ports are published on `PLEIADES_BIND`, the internal address of the host (`<SERVER_IP>`). Clients and workers reach the host on that address. Postgres is published on 127.0.0.1 only.
- The compose project `pleiades` has its own network (`PLEIADES_SUBNET`) and volumes. The proxy has a fixed address in it (`PLEIADES_PROXY_ADDRESS`), and the gateway trusts `X-Forwarded-For` only from that address.
- Workers can be on any network with outbound access to the worker port. The server never connects to a worker.
- No inventory of real machines is kept in this repository.

### Worker connection

- Each worker registers itself with the server and receives jobs over a WebSocket that it opens to the worker port. The server never connects to a worker, so workers need no inbound firewall rule.
- The server stores the worker registry in its database.
- A worker registers once with a one-time registration code (`pleiades-worker register`, with `PLEIADES_SERVER_URL` and `PLEIADES_REGISTRATION_CODE`) and keeps its token in its own file in `PLEIADES_WORKER_HOME`.
- A worker serves models from a local runtime. Two runtimes are supported, Ollama and vLLM, each behind one adapter interface. With `PLEIADES_WORKER_RUNTIME=auto` the worker probes both, and with `ollama` or `vllm` it uses only that one. Each model it announces carries a runtime tag (`models: [{name, runtime}]`), and the server stores the tag per worker and model. A worker with no reachable runtime keeps running and probes again on every heartbeat.
- Each runtime is checked for loopback-only access on its own. The server dispatches a job only to a worker whose runtime for that model is safe.

### Removed names

The v0 prototype called workers "nodes". Every "node" alias (variables, routes, JSON fields, `node-config.json` and wrapper scripts) was removed with the prototype. See [removed-v0.md](removed-v0.md).

### Open items

1. Keep a GPU inventory (hosts, GPU models, VRAM) outside this repository.
2. Confirm the role of each network of the server host with the infrastructure team.
