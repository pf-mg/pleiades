# Architecture

Target architecture. The v0 prototype in this repository does not match it yet (see [ROADMAP.md](ROADMAP.md)). Decisions are in [decisions.md](decisions.md).

## Components

| Component | What it is | Repository |
|---|---|---|
| Rocket desktop | Desktop client. A fork of OpenWork (Electron, Node). Users chat and run tasks here. | Rocket |
| Rocket web | Web chat. A fork of Open WebUI v0.6.5 with generic OIDC login and personal API keys. Shown to users as "Rocket". | Rocket (`web/`) |
| Pleiades | A patch over a pinned LiteLLM release. Adds quotas, usage, workers and a dashboard. | Pleiades (this one) |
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
    subgraph pl["Pleiades (patch over pinned LiteLLM)"]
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

Everything that changes per environment comes from environment variables. The real values live only in a local, git-ignored `.env`. `.env.example` lists the variable names the application reads, with placeholders.

| Variable | Meaning |
|---|---|
| `PLEIADES_API_URL` | Base URL of the Pleiades API, as seen by clients and workers. |
| `OPENWEBUI_BASE_URL` | Base URL of Rocket web, used to validate personal keys. |
| `OPENWEBUI_API_KEY` | Service key for Rocket web, if needed. |
| `PLEIADES_ADMIN_API_KEY` | Prototype admin key. Removed in Phase 3. |
| `PLEIADES_NODE_TOKEN` | Prototype worker token. Replaced by a worker credential in Phase 3. |
| `PLEIADES_LOCAL_API_URL` | Prototype worker address. Disappears with the pull model. |
| `PLEIADES_SERVER_IP` | Deployment host address, for local scripts only. |

In the stack itself, ports, bind address, image tags, memory limits, the OIDC provider (issuer, client id and secret) and the allowed e-mail domains are also set by environment variables. Use placeholders such as `<SERVER_IP>`, `<ADMIN_API_KEY>` and `<NODE_TOKEN>` in documents.

## What each repository holds

| Repository | Holds |
|---|---|
| Pleiades | The patch over LiteLLM, workers, dashboard, migrations, stack deployment files, these docs. No LiteLLM code. |
| Rocket | Rocket desktop (OpenWork fork) and Rocket web (`web/`, an overlay on pinned Open WebUI v0.6.5 with the Rocket identity). No Open WebUI code is copied into the repository. |

Pleiades is a patch, not a fork: it pins a LiteLLM version and uses official extension points (custom auth, callbacks, hooks, custom providers, extra routes, configuration). Patch files applied at build time are the last resort.

## Model governance

Two lists decide which models a user can reach:

- the local list on each worker, which says what the worker is willing to share;
- the central list, which says what is allowed overall.

A model is available only when both allow it and a healthy worker (or upstream) serves it. When it is not available, the dashboard shows the reason.

## Data handling

Prompts, responses and file text are redacted by default. Store, log and display are independent switches, all off by default. The LiteLLM spend logs must keep the same default (to be checked in the Phase 2 report).
