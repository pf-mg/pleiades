# Architecture

How Pleiades, Rocket Web and Rocket Desktop work together. How to run each piece is in [operations.md](operations.md), why it was built this way in [decisions.md](decisions.md), and the API the clients use in [rocket-api-contract.md](rocket-api-contract.md). What is Pleiades code and what is LiteLLM is in [fork-vs-upstream.md](fork-vs-upstream.md).

Host names and addresses in this repository are placeholders (`<SERVER_HOST>`, `<GPU_HOST>`). No inventory of real machines is kept here.

## The whole system

```mermaid
flowchart TB
    %% ---------- people ----------
    user(["👤 User<br/>browser"])
    duser(["👤 User<br/>desktop"])
    admin(["🛡️ Administrator<br/>browser"])

    %% ---------- identity ----------
    subgraph idp["🔐 Identity (OpenID Connect)"]
        direction LR
        kc["Temporary Keycloak<br/>rocket-web-keycloak · :8443 (HTTPS)<br/>realm rocket · clients rocket-web, pleiades-panel"]
        inst["Institutional OIDC provider<br/>(replaces Keycloak, only env vars change)"]
    end

    %% ---------- desktop ----------
    subgraph desk["💻 Rocket Desktop (repo rocket)"]
        direction TB
        electron["Electron shell + React UI"]
        engine["Local server + OpenCode engine<br/>agents, tools, document templates"]
        electron --> engine
    end

    %% ---------- Rocket Web host ----------
    subgraph rwhost["🖥️ Server <SERVER_HOST> · compose project rocket-web"]
        direction TB
        rwproxy["rocket-web-proxy<br/>Caddy · :80 / :443"]
        subgraph rwapp["rocket-web container (one image: rocket-web:1.0.0)"]
            direction LR
            rwfront["Frontend<br/>SvelteKit static build"]
            rwback["Backend<br/>FastAPI · Open WebUI 0.6.5 fork<br/>chat, personal keys, key-status, RAG"]
            rwfront --- rwback
        end
        rwdb[("rocket-web-postgres<br/>PostgreSQL 19 + pgvector<br/>users, chats, documents")]
        rwproxy --> rwapp
        rwback --> rwdb
    end

    %% ---------- Pleiades host ----------
    subgraph plhost["🖥️ Server <SERVER_HOST> · compose project pleiades"]
        direction TB
        plproxy["pleiades-proxy<br/>Caddy · :4000 :4001 :4443 (TLS)"]
        subgraph gw["pleiades-gateway (LiteLLM v1.113.2 fork + server/)"]
            direction LR
            l1["client listener<br/>OpenAI-compatible API"]
            l2["worker listener<br/>WebSocket hub"]
            l3["admin listener<br/>panel + admin routes"]
            core["auth · quotas · Auto · catalog<br/>job queue · audit · /metrics"]
            l1 --> core
            l2 --> core
            l3 --> core
        end
        pldb[("pleiades-postgres<br/>PostgreSQL 17 · 127.0.0.1:4002<br/>schemas public + pleiades")]
        plproxy --> l1
        plproxy --> l2
        plproxy --> l3
        core --> pldb
    end

    %% ---------- GPU machines ----------
    subgraph gpus["🎮 GPU machines (workers)"]
        direction LR
        w1["pleiades-worker<br/>Windows · Ollama"]
        w2["pleiades-worker<br/>Linux · vLLM (4× H200, planned)"]
        o1["Ollama<br/>127.0.0.1:11434"]
        v1["vLLM<br/>127.0.0.1:8001"]
        w1 --> o1
        w2 --> v1
    end

    %% ---------- flows ----------
    user -- "HTTPS" --> rwproxy
    duser --> electron
    admin -- "https :4443" --> plproxy
    rwback -- "service key + user e-mail · :4000" --> plproxy
    engine -- "personal key sk-… · :4000" --> plproxy
    core -- "validate personal key<br/>GET /api/v1/rocket/key-status" --> rwproxy
    w1 -- "outbound WebSocket · :4001" --> plproxy
    w2 -- "outbound WebSocket · :4001" --> plproxy
    rwback -. "SSO login" .-> kc
    l3 -. "panel SSO" .-> kc
    kc -. "later" .-> inst

    classDef people fill:#1f2937,stroke:#9ca3af,color:#f9fafb
    classDef idpc fill:#3b0764,stroke:#a855f7,color:#f5f3ff
    classDef rocket fill:#0c4a6e,stroke:#38bdf8,color:#f0f9ff
    classDef pleiades fill:#422006,stroke:#f59e0b,color:#fffbeb
    classDef data fill:#052e16,stroke:#22c55e,color:#f0fdf4
    classDef gpu fill:#450a0a,stroke:#f87171,color:#fef2f2
    class user,duser,admin people
    class kc,inst idpc
    class electron,engine,rwproxy,rwfront,rwback rocket
    class plproxy,l1,l2,l3,core pleiades
    class rwdb,pldb data
    class w1,w2,o1,v1 gpu
```

Today Rocket Web, the temporary Keycloak and Pleiades run on the same pilot server, each in its own compose project with its own network and volumes. They talk to each other only through published ports.

## Components

| Component | What it is | Where it runs | Repository |
|---|---|---|---|
| **Rocket Web** | Web chat. A fork of Open WebUI v0.6.5 with the Rocket identity, OIDC login, personal keys, document search (RAG) and voice. Frontend and backend ship in one container. | `rocket-web` container behind `rocket-web-proxy` | `rocket-web` |
| **Rocket Web database** | PostgreSQL 19 with pgvector: users, chats, files, vectors. | `rocket-web-postgres` | `rocket-web` |
| **Rocket Desktop** | Desktop app. A fork of OpenWork (Electron, React, local server with the OpenCode engine). Calls Pleiades with the user's personal key. | user's computer | `rocket` |
| **Pleiades gateway** | A fork of LiteLLM v1.113.2 in `gateway/`, with the Pleiades code from `server/` attached through its extension points. One process, three listeners. | `pleiades-gateway` behind `pleiades-proxy` | `pleiades` |
| **Pleiades panel** | The LiteLLM admin panel with the Pleiades identity and the cluster screens. pt-BR by default, English available. OIDC sign-in only. | admin listener (:4443) | `pleiades` |
| **Pleiades database** | PostgreSQL 17: schema `public` (gateway, Prisma) and `pleiades` (jobs, workers, catalog, quotas, usage, audit). No Redis. | `pleiades-postgres`, 127.0.0.1 only | `pleiades` |
| **Workers** | The agent in `worker/`. Opens a WebSocket to the worker port, receives jobs, runs them on the local runtime and streams tokens back. Listens on no port. | GPU machines | `pleiades` |
| **Runtimes** | Ollama or vLLM, bound to loopback on each worker machine. Models run only here, never on the gateway. | GPU machines | upstream |
| **Temporary Keycloak** | OIDC provider for Rocket Web users and panel administrators until the institutional provider is available. | `rocket-web-keycloak` | `rocket-web` (realm file) |
| **Institutional OIDC provider** | The organization's identity provider. Switching to it changes only environment variables. | external | — |

Users are identified by the Rocket Web user id (a UUID). Quotas, usage, overrides, queued jobs, Auto decisions and worker ownership are keyed by that id. The e-mail is a label that can change; see [Identity resolution](#identity-resolution).

## Ports

| Port | Service | Who uses it | Encryption |
|---|---|---|---|
| 80 | `rocket-web-proxy` | Browsers | Redirect to 443 only (`308`), serves no content |
| 443 | `rocket-web-proxy` | Users of Rocket Web | TLS 1.2/1.3, HSTS |
| 8443 (`KEYCLOAK_HTTPS_PORT`) | `rocket-web-proxy` in front of `rocket-web-keycloak` | Browsers during sign-in, Rocket Web and the Pleiades panel | TLS 1.2/1.3 |
| 4000 | Pleiades client API (`PLEIADES_PORT`) | Rocket Web, Rocket Desktop, any OpenAI-compatible client | TLS 1.2/1.3 |
| 4001 | Pleiades worker port (`PLEIADES_WORKER_PORT`) | Workers (`wss://`), installer and CA downloads | TLS 1.2/1.3 |
| 4443 | Pleiades panel and admin routes (`PLEIADES_ADMIN_PORT`) | Administrators | TLS 1.2/1.3, HSTS |
| 4002 (127.0.0.1) | `pleiades-postgres` | Maintenance on the host only | Loopback, clear text |
| 17100, 17102, 17103 (127.0.0.1) | Rocket Web app, its database, Keycloak's own port | Maintenance on the host and the proxy only | Loopback, clear text |

The port a request arrives on decides which routes it can reach: a client route on the worker port, or an admin route on the client port, answers 404. The gateway container publishes no port; only the proxy does.

## Encryption

Every network connection is encrypted. Certificates come from the Platform_CA, a root created once on the Administrator's machine with `scripts/platform-ca.py`; later the institutional certificate replaces them by swapping files in the TLS_Directory (`/etc/rocket-platform/tls`), with no code change. No certificate, key or fingerprint is stored in the repositories. Commands and renewal are in [operations.md](operations.md#tls-certificates).

| Connection | Encryption | How the caller verifies the server |
|---|---|---|
| Browser to Rocket Web (443) | HTTPS | Platform_CA installed in the browser (download on the sign-in screen) or institutional root |
| Browser to Keycloak (8443) | HTTPS | Same certificate |
| Browser to the panel (4443) | HTTPS | Same certificate |
| Rocket Web backend to Pleiades (4000) | HTTPS | `ROCKET_WEB_TRUST_BUNDLE` |
| Pleiades to Rocket Web (`key-status`) and to the OIDC provider | HTTPS | `PLEIADES_TRUST_BUNDLE` |
| Rocket Web backend to Keycloak | HTTPS | `ROCKET_WEB_TRUST_BUNDLE` |
| Rocket Desktop to Pleiades (4000) | HTTPS | Operating system trust store, plus an optional extra root |
| Worker to Pleiades (4001) | `wss://` and HTTPS only | Trust_Bundle saved by the Installer in the worker state folder |
| Worker machine setup | HTTPS | Bootstrap_Command pins the Platform_CA fingerprint before it trusts the server |
| Proxy to the gateway and to the Rocket Web app | Clear text | Same host or Docker network |
| Gateway or Rocket Web to Postgres | Clear text | Same Docker network, or `127.0.0.1` |
| Worker to Ollama or vLLM | Clear text | Loopback of the worker machine |

Clear text is allowed only on loopback or between services of the same Docker network. A service refuses to start, and names the setting, when a listener has no TLS on a non-loopback bind address, or when a URL uses `http://` to any other host. The worker refuses an `http://` server URL unless its host is loopback. A certificate that fails verification is refused and logged with the host and the reason only. The panel shows the certificate expiry and warns 30 days before it ends.

Example names in the documentation: `pleiades.example.test`, `rocket.example.test`, `keycloak.example.test` and `192.0.2.10`.
## A chat request

```mermaid
sequenceDiagram
    autonumber
    participant C as Rocket Desktop / Rocket Web
    participant G as Pleiades gateway
    participant R as Rocket Web backend
    participant Q as Postgres (job queue)
    participant W as Worker
    participant M as Ollama / vLLM
    C->>G: POST /v1/chat/completions
    alt personal key (Rocket Desktop)
        G->>R: GET /api/v1/rocket/key-status
        R-->>G: id, name, e-mail, role, key times
    else service key + user id and e-mail headers (Rocket Web)
        G->>G: accept only from PLEIADES_ROCKET_WEB_ADDRESSES
    end
    G->>G: quota (5 h, week, month) + reservation · model access · Auto choice
    G->>Q: enqueue job (priority by quota)
    W->>G: ready (free slots)
    G->>W: assign job over the WebSocket
    W->>M: generate (loopback)
    M-->>W: tokens
    W-->>G: chunks (seq)
    G-->>C: SSE stream
    G->>Q: settle the reservation and write usage, by user id
```

1. The user signs in to Rocket Web through OIDC and can generate a personal key there.
2. Rocket Desktop sends that key as a Bearer token. Rocket Web chat sends its service key with the headers `X-OpenWebUI-User-Id` and `X-OpenWebUI-User-Email`. The gateway keeps only a short-lived hash of a validated personal key (`PLEIADES_KEY_CACHE_SECONDS`, at most 30 s and never past the key expiry), and drops it at once when Rocket Web sends a revocation signal.
3. Quotas apply to the person, in weighted tokens: `(input + output tokens) × model multiplier`. `auto` always weighs 1, and a user's own GPU (`minha-gpu/<model>`) weighs 0.
4. A user inside quota is served first. A user over quota gets a 429 with `Retry-After`, or waits in a low-priority queue (`PLEIADES_OVER_QUOTA_MODE`). Jobs of users over quota can be preempted and resumed later.
5. `auto` picks the smallest model whose quality level and capabilities (vision, tools) fit the request, and keeps the same model for a conversation for 30 minutes (`x-pleiades-session-id`).

## Identity and quota

### Identity resolution

Every authenticated request becomes a Subject (user id, e-mail) once, in `server/auth/custom_auth.py`. After that, quota code reads only the user id. The e-mail travels as a label for reports.

```mermaid
flowchart TD
    REQ[Request on the client port] --> KIND{Credential}
    KIND -->|Service key| ORIGIN{Address allowed and<br/>user id header is a UUID<br/>and e-mail header present?}
    ORIGIN -->|no| F403[403 forbidden_origin]
    ORIGIN -->|yes| SUBJ[Subject: user id from header, e-mail as label]
    KIND -->|Personal key sk-...| CACHE{Key_Cache hit<br/>by hash?}
    CACHE -->|yes| SUBJ
    CACHE -->|no| KS[GET key-status at Rocket Web]
    KS -->|401| F401[401 invalid_token]
    KS -->|pending| F403P[403 account_pending]
    KS -->|no UUID id or no e-mail, or Rocket Web down| F503[503 identity_unavailable]
    KS -->|200 id, e-mail, role, key times| STORE[Cache by hash and by user id,<br/>lifetime min of setting and key expiry]
    STORE --> SUBJ
    SUBJ --> REC[Identity record upsert,<br/>at most once per 60 s or when the e-mail changes]
    SUBJ --> QUOTA[Admission, reservation, usage, ownership<br/>all keyed by user id]
    RWREV[Rocket Web: key regenerated, deleted, expired,<br/>account pending or removed] -->|POST key-revocations| DROP[Drop every cache entry of that user id]
    DROP --> CACHE
```

The panel sign-in (OpenID Connect) is not a quota subject, and the OpenID `sub` claim is never read as a user id.

### Reservation lifecycle

A chat request holds an estimate of its weighted tokens from admission to settlement. Inside one transaction under a per-user lock, admission reads the settled usage of each window, the total still held and the number of held reservations, then inserts the new reservation. A request is inside the quota when settled plus held is below the limit in every window, checked before the new estimate is added. A request to the user''s own worker (`minha-gpu/<model>`) creates no reservation.

```mermaid
stateDiagram-v2
    [*] --> held: admitted (estimate, expires at creation + TTL)
    held --> settled: job ended with real token counts
    held --> partial_settled: client closed or job timed out after output
    held --> released: ended before any output, refused after admission, or gateway restart
    held --> expired: sweep after the TTL
    expired --> settled: request ends after the TTL, usage is real
    settled --> [*]
    partial_settled --> [*]
    released --> [*]
    expired --> [*]
```

- Only `held` reservations count in the held total and in the in-flight cap, and an expired one does not.
- Settlement writes the usage row and changes the state in one transaction, so the estimate leaves the held total at the same instant the usage enters the settled usage. If the write fails, the reservation stays `held` until it expires and the failure is logged.
- A state leaves `held` (or `expired`, for a late settlement) once: the update is guarded by the current state, so a second settle or release changes nothing.
- A request that outlives the TTL is marked `expired` by the 60-second sweep, which removes its hold. When the request later ends, its usage is real, so the settlement moves `expired` to `settled` and writes the usage row. Nothing is lost and nothing is charged twice.
- `released` and `expired` without a later settlement write no usage row. `partial_settled` writes a row flagged `partial`, charged from the prompt and the text received.
- At start the gateway releases every reservation still `held`, because the process that held them ended. Reservations that ended more than 7 days ago are deleted.

### Tables

| Table | Role |
|---|---|
| `identities` (migration `0012`) | One row per user id: latest e-mail and name, first and last seen, and a snapshot of the key creation, expiry and last use. Used for labels, search and the panel list, never for a quota decision. |
| `quota_reservations` (migration `0012`) | One row per admitted chat request: user id, estimated weighted tokens, state (`held`, `settled`, `partial_settled`, `released`, `expired`), `expires_at`, `settled_at` and the id of the usage row. |
| `usage`, `quota_overrides`, `jobs`, `auto_decisions`, `model_requests` | Gain `user_id` (`0012`), which is NOT NULL and the key after `0013`. `usage` also has `partial`. The `email` columns that remain are labels and appear in no filter. `quota_overrides` is keyed by `user_id`. |
| `workers`, `registration_codes` | Gain `owner_user_id` (nullable, since a shared worker has no owner). `owner_email` is dropped by `0013`. |
| `usage_unresolved`, `jobs_unresolved`, `auto_decisions_unresolved` | Rows of the Cutover whose e-mail had no entry in the Identity_Map. They count for no quota. |

The procedure that moves the existing data is in [operations.md](operations.md#cutover-quota-and-identity-migration).

## Job lifecycle

The queue lives in `pleiades.jobs`, per model, claimed with `SELECT … FOR UPDATE SKIP LOCKED` and a lease (`PLEIADES_LEASE_SECONDS`, default 60). The worker numbers its chunks (`seq`), and the gateway drops any chunk it has already accepted.

### Retries

The rule lives in `server/scheduler/retry.py`. A job runs once and is retried at most three times, after 10, 30 and 90 seconds, each time on any eligible worker. The failure after the third retry ends the job as `max_retries_exceeded` (HTTP 502). The router of the gateway does not retry `pleiades/*` models (`num_retries: 0`); retrying belongs to the queue.

| Failure | Result |
|---|---|
| 1st | queued again after 10 s |
| 2nd | queued again after 30 s |
| 3rd | queued again after 90 s |
| 4th | `max_retries_exceeded` |

- Retried: `runtime_unavailable`, `worker_lost`, `lease_expired`, `timeout` and `model_offloaded`. After `model_offloaded` the worker that reported it is added to `jobs.excluded_workers` and never claims that job again.
- Never retried (the job fails at once): `invalid_request`, `model_not_found`, `context_length_exceeded` and `content_policy`.
- Any other code follows the `retryable` flag of the worker's `error` message (default: not retried).

### Preemption and resume

`server/scheduler/preemption.py` picks, for each job of a person inside quota that is waiting, one running job of a person over quota whose slot would let it run (the one that started last). The owner of a worker is never preempted on it. The gateway sends `preempt`, the worker answers `preempted` with the last `seq`, and the partial output is kept in `job_checkpoints`. When a slot frees, the job is assigned again with `resume {text, reasoning, next_seq, chunks}`, and the client keeps its connection, receiving `: ping` SSE comments every 15 s meanwhile. The same resume path serves a worker that fails after sending output.

A resumed answer continues from a prefix, so it can differ from an uninterrupted run: the vLLM runtime uses `continue_final_message`, and Ollama receives the prefix as the last `assistant` message. Checkpoints are deleted when the request ends.

## Workers and models

- A worker registers once with a one-time code (`pld_rc_…`) and keeps a worker token (`pld_wk_…`) in its own file. Its name defaults to the machine name. On Windows it runs as one windowless `pleiades-workerw.exe` process (log in `logs\worker.log` of the state folder) under the scheduled task `pleiades-worker`; on Linux as the systemd unit `pleiades-worker`.
- It opens one outbound WebSocket to port 4001. The server never connects to a worker, so workers need no inbound firewall rule and work behind NAT and HTTP proxies (`HTTPS_PROXY` is used only for the server, never for the runtime).
- Each runtime must listen on loopback only, with no proxy in between. In strict mode a runtime that fails the checks announces no model.
- Every heartbeat (15 s) the worker reads its runtime again and re-announces when the model list changed, so models pulled or removed by hand reach the server within one heartbeat.
- A model is offered to users only when it is in the central catalog as `available` and a healthy worker that shares it serves it. A new model enters the catalog as `pending_approval`.
- A **shared** worker serves the whole cluster (its owner's jobs first). A **private** worker serves only its owner, through `minha-gpu/<model>`.
- **Allocation:** an administrator can set which models a worker serves. The server checks them against the worker's free VRAM, and the worker pulls them (Ollama) or starts one `vllm serve` per model with the profile arguments. Only models from `PLEIADES_MODEL_SOURCES` are downloaded.
- **Owner allocation:** the Owner of a personal worker sets its models with `allocation set` (`PUT /pleiades/worker/allocation`, worker token). A model outside the catalog becomes a row in `model_requests` that only the Owner can use as `minha-gpu/<model>` until an administrator approves it, which needs a `vram_gb` figure.

### Fit and GPU-only

Models run only on the GPU. `server/governance/fit.py` (the fit service) computes a fit status for each `worker_models` row: `fits`, `too_large`, `unknown_vram` or `offloaded`, with the required and usable VRAM. Ollama models are checked one by one; vLLM models are summed, plus the largest Ollama model. A worker with no GPU gets `too_large` for every model. The service runs after `hello`, after a heartbeat that changes the model list, and when a profile or an allocation changes. It also checks allocations before they are stored.

- **`model_fit` message:** after each computation the gateway sends the worker `{usable_gb, models: [{model, required_gb, status}]}`. The worker uses `required_gb` to plan which idle Ollama models to unload before a load.
- **`heartbeat.loaded`:** the worker reports `[{name, size_bytes, size_vram_bytes}]` from Ollama `/api/ps`. A model with `size_vram_bytes < size_bytes` becomes `offloaded`. A worker that does not send `loaded` is never marked `offloaded`, but the fit check still applies. Unknown fields are ignored on both sides.
- **Claim eligibility:** `claim_next` counts a `worker_models` row only when `fit_status = 'fits'`. A model in `pending_approval` is claimable only as `minha-gpu/<model>` by the Owner of that worker. A job that failed with `model_offloaded` is not claimed again by the worker listed in `jobs.excluded_workers`.
- **Migrations:** `0010_worker_fit` adds `fit_status`, `fit_reason`, `required_vram_gb`, `usable_vram_gb`, `gpu_residency` and `fit_checked_at` to `worker_models` and creates `model_requests`. `0011_job_excluded_workers` adds `jobs.excluded_workers`. Both are additive. After the upgrade, existing models stay `unknown_vram` until the first fit check at gateway start, a few seconds.

### Model push, the Registry_Reader and the Panel pages

The Worker_Agent only opens outbound connections, so a model push is a message on the worker's WebSocket. The Panel never talks to a worker.

| Message | Direction | Content |
|---|---|---|
| `model_push` | Gateway to worker | `{model, mirror?}`: pull this model (the mirror is the Registry_Mirror setting, never a value of the request). |
| `model_push_progress` | worker to Gateway | `{model, bytes_done, bytes_total}`, throttled. |
| `model_push_result` | worker to Gateway | `{model, status, code?, size_bytes?}`. |
| `model_push_cancel` | Gateway to worker | `{model}`. |
| `model_remove` | Gateway to worker | `{model}`: unload, then delete. |
| `model_remove_result` | worker to Gateway | `{model, status, code?}`. |
| `agent_update_status` | worker to Gateway | `{state, target_version?, result?, code?}` of Auto_Update. |
| `pause_state` | Gateway to worker | `{paused, paused_by?, duration_seconds?, paused_until?, remaining_seconds?, server_time}`. Sent before the first `ready` of each connection, when a pause starts or is ended, and when the sweep ends one. `paused: false` means no pause. |
| `hello.capabilities` | worker to Gateway | Must contain `model_push`, `auto_update` and `timed_pause`, otherwise the Gateway answers `agent_too_old`. |

- **Orchestration.** `server/workers/model_push.py` holds the pure functions (reference format, cloud detection, fit status, disk verdict, preflight verdict, operation state machine) and the service that persists every operation in `model_operations`. Routes are in `server/workers/model_push_routes.py`, mounted on the admin router only, so the worker listener answers 404 for all of them. Every refusal, push and removal is audited, and no token, registration code or mirror credential is written to an audit record, a log line or a response.
- **Registry_Reader.** `RegistryReader` (`server/workers/model_registry.py`) reads model metadata from the Registry_Mirror or the public registry, never from another host. It verifies TLS, times out after 10 seconds, reads at most 1 MB, caches the answer (Metadata_Cache) and serves a stale entry when the registry is unreachable. `estimate_vram` turns the layer sizes, parameter count and quantization, plus a configured context and KV-cache overhead, into the VRAM_Estimate shown in the Fit_Preview.
- **Curated_List.** A JSON file of at most 50 model names, read at each request (`GET /pleiades/admin/curated-models`). The Panel shows its entries next to the Catalog and the models already seen in the cluster. Invalid entries are ignored and logged by position only.
- **Auto_Update.** The Gateway stores `agent_version`, `capabilities` and `update_state` for each worker and one row per attempt in `update_attempts`. The agent verifies size, SHA-256 and signature of the bundle, updates only when idle, and rolls back if the new build does not reconnect in time.
- **Admin authority.** An Admin_Allocation on a worker with an Owner is active at once and leaves no `pending_owner` row. The Owner path from the worker CLI is unchanged.
- **Pause.** A timed pause is decided only by the Gateway clock. The worker routes are `POST /pleiades/worker/pause` (one of the five fixed durations) and `/resume`, the admin routes are `POST /pleiades/admin/workers/<id>/pause` and `/resume`, and the four columns `pause_started_at`, `paused_until`, `pause_duration_seconds` and `paused_by` of `workers` hold the state. A sweep every 5 seconds ends a pause whose deadline passed, and the job claim tests the deadline again on the Gateway clock whatever the worker reports in `ready`. The worker stores the deadline with the clock difference of that moment, so a restart keeps the pause, and the `pause_state` message sets or clears it at each connection. The Use scope of a worker with an Owner (stored as `private` or `shared`) is a different setting and is never changed by a pause.
- **Overview_Data.** `GET /pleiades/admin/overview` returns the cards, the four chart series and the alerts. It is computed with SQL aggregation, cached for 30 seconds per range and limited to 64 KB. Alerts are derived by a pure function of current data and are not stored.
- **Panel.** The Cluster page (`pleiades-cluster`) and the Workers page (`pleiades-fleet`) replace the menus Cluster, Measurements, Allocations and Worker codes. The Worker detail is the same page with `?worker=<id>` and the tabs Models, Measurements, Activity and Settings (`?tab=`). The Catalog rows link to the workers where a model is installed and fits. The removed keys have no redirect. Every Gateway error is a language-neutral code that the Panel shows through `pleiades.errors.<code>`.

## Distributed inference
Pleiades has two suppliers of models behind one LiteLLM provider (`pleiades`): Workers on user machines, and the External_Backend, an HTTP service that speaks the OpenAI protocol. Authentication, admission and metering hooks run before either path, so both suppliers are governed alike. Português: [distributed-inference.pt-BR.md](pt-BR/distributed-inference.pt-BR.md).
```mermaid
flowchart LR
  C["Clients"] --> H["auth, admission, usage hooks"] --> A["Auto"] --> P["PleiadesProvider"]
  P --> B["JobBroker + queue"] <== "WSS, outbound only" ==> W["Worker_Core"]
  P --> D["BackendDispatcher"] --> E["External_Backend"]
  W --> R["Runtime contract: llama.cpp, Ollama, vLLM"]
  W --- L["Local_API"]
```
Rollout order and the compatibility rules are at the end of this section.
### Runtime contract (Worker)
The Worker_Core talks to a runtime only through a `RuntimeAdapter` (`worker/runtimes/base.py`): `discover`, `catalog`, `load`, `unload`, `memory`, `stream_chat` and `capabilities`. A stream chunk carries `content` and `reasoning` as separate fields.
| Adapter | Managed by the Worker | Notes |
|---|---|---|
| `llamacpp` | Yes | One `llama-server` process per loaded model, on loopback, with a random port and a random key. All layers on the GPU, no CPU placement. The context is fixed at process start, so a context change restarts the process. |
| `ollama` | No (detected) | The Worker uses an Ollama that is already installed. It never unloads a model it did not load, unless the owner enables owner unloading, and then only after the idle period. `num_gpu` stays 999. |
| `vllm` | No | Linux only, unchanged apart from the contract. |
- **llama.cpp pin.** The Worker downloads only the tag in `worker/runtimes/llamacpp_pin.json`, with a SHA-256 for each asset (CUDA 12 and CUDA 13 builds). It checks the hash before extracting, installs beside the current version, runs a start check and then switches a `current` pointer. It never asks for the latest release.
- **GPU only.** The fit rule, the planner and the adapters accept only a full placement in NVIDIA video memory. `fit_basis` holds `gpu` and nothing else.
- **VRAM planner** (`worker/cli/vram_planner.py`, pure, runtime-neutral). The budget is total video memory minus the reserve. A load is allowed only when the loaded models plus the planned model fit the budget. The planned size grows with the context and with the slots. The planner picks the largest supported context that fits, never shortens a request (a request above the loaded context is refused as `context_too_large`), and does not unload a resident model for idleness. A model that reports bytes outside video memory is unloaded and reported `unavailable` with the reason `offloaded`. A safety state (`ok`, `degraded`, `cooldown`) reads free video memory every 5 seconds, accepts no new job while `degraded`, and recovers only above a threshold higher than the one that triggered it.
- **Wire changes are additive.** `hello.runtimes` accepts a list of names or a list of objects (`name`, `version`, `managed`, `backend`, `status`). `hello.models[]` gains optional `format`, `quantization`, `context_loaded`, `fit_basis` and `state`. `chunk` gains optional `reasoning`. The gateway ignores unknown message types and fields, accepts the runtime `llamacpp` before any bundle announces it, and keeps the `assign` fields. Workers of version 1.1.0 keep working.
### Worker states
A worker has four independent settings, and the gateway decides eligibility with an allow-list: a value the code does not know makes the worker ineligible.
| Setting | Values | Effect |
|---|---|---|
| Sharing | `private`, `shared` | `private` serves only the owner. `shared` serves the cluster, with the owner's jobs first. |
| Availability | `active`, `paused`, `offline`, `revoked` | Only `active` gets jobs. A pause lasts from 30 minutes to 8 hours and ends by itself or when the owner resumes. Revoking closes the connection and clears the token. |
| Schedule | weekday and minute ranges (`worker_schedules`) | When a schedule exists, cluster jobs go to the worker only inside it. |
| Model scope | `authorized`, `not_authorized` per model (`worker_model_scope`), with an optional concurrency limit | A shared worker serves a cluster job only for an authorized model, and never above its limit. |
A worker is eligible for a cluster job on a model only when sharing is `shared`, availability is `active`, no pause is active, the instant is inside the schedule, the model is `authorized` and its fit status is `fits`. The helper `serves_cluster` (`server/governance/model_catalog.py`) holds this rule and the queue uses it. The migration that adds the scope copies the current models of existing shared workers as `authorized`, so behavior does not change on upgrade.
### Model identifiers and token rotation
- **Public_Model_Id.** A model has the same name on every worker: `family:size-quantization`, for example `qwen3:8b-q4_k_m`. The pure functions are in `server/governance/model_id.py`. When the identifier cannot be derived, the model is `pending_approval` until an administrator sets it.
- **Token rotation.** A worker has up to two valid token hashes (`token_hash`, `next_token_hash`) with expiry times. `POST /pleiades/admin/workers/{id}/rotate` creates the next token, the worker receives it in a `token_rotate` message, and the first connection with the new token promotes it and clears the old hash. The overlap is bounded by `PLEIADES_TOKEN_ROTATION_OVERLAP_HOURS` (default 24).
### External_Backend
The External_Backend (`server/backends/`) is an HTTP service with an OpenAI-compatible API. The gateway reaches it; nothing connects to the gateway from it.
| Module | Role |
|---|---|
| `registry.py` | Backends and instances (`external_backends`, `backend_instances`). The API key is stored encrypted with the existing secret helper. |
| `client.py` | One HTTP client per instance. Sends `x-api-key` when a key exists, verifies the certificate on `https`, and also trusts the Platform_CA bundle. |
| `sync.py` | Reads `/models` at each interval and reconciles `backend_models`. A listed id is published only when it is the real name of the served model: ids in the deny set of generic and market aliases (`PLEIADES_BACKEND_ALIAS_DENY`) are dropped, and when several ids share one `root` the first is kept. A 404 for a published name triggers one sync at once. |
| `limiter.py` | In-flight counter per instance with the concurrency limit. A full limiter refuses at once and never waits. |
| `health.py` | Circuit breaker. The instance becomes `unavailable` after N failures in a window, and `available` again after one successful probe. |
| `dispatcher.py` | Finds the instance of a model, takes a limiter slot, calls the client, maps errors and releases the slot. |
An instance has a kind: `chat`, `ocr` or `speech`. A backend model also has rows in `models` and `model_profiles`, which start as `pending_approval`, so approval, quotas and the panel work as for worker models. Auto reads approved backend models as candidates: the capacity is the concurrency limit, the load is the in-flight counter divided by it, an `unavailable` instance gives no candidate, and an OCR-only model is chosen only when the request asks for OCR.
- **Reasoning.** `server/provider/reasoning.py` reads `reasoning_content`, `reasoning` or `thinking` from a delta and returns content and reasoning separately. Reasoning text never goes into `content`, and it counts as output in usage.
- **OCR.** An OCR instance is a chat-style instance whose model has the `ocr` capability. The input limit is `max_input_tokens` of the profile, checked before the call.
- **Transcription.** `POST /v1/audio/transcriptions` (`server/backends/transcribe.py`) runs authentication and admission, with seconds estimated from the file size and `PLEIADES_STT_MIN_BYTES_PER_SECOND`. It sends the multipart body to a speech instance and settles with the `duration` of the `verbose_json` answer. Weighted tokens are the seconds times `PLEIADES_STT_TOKENS_PER_SECOND`. The route is registered before the LiteLLM route of the same path. The audio is streamed and never written to disk. Files above `PLEIADES_STT_MAX_BYTES` are refused.
- **Unencrypted channel.** In this phase the instances are reached over plain `http`. Traffic between the gateway and an instance, including the API key and the prompt, is not encrypted. The panel shows a warning for every `http` base URL. HTTPS and the API key are supported in code, and the channel stays unencrypted until the organization enables HTTPS on the instances.
- **Settings.** `PLEIADES_BACKEND_SYNC_SECONDS`, `PLEIADES_BACKEND_BREAKER_FAILURES`, `PLEIADES_BACKEND_BREAKER_WINDOW_SECONDS`, `PLEIADES_BACKEND_PROBE_SECONDS`, `PLEIADES_BACKEND_ALIAS_DENY`, `PLEIADES_STT_TOKENS_PER_SECOND`, `PLEIADES_STT_MAX_BYTES`, `PLEIADES_STT_MIN_BYTES_PER_SECOND`.
### Local_API
The Worker offers a local control channel with no TCP port: a named pipe `\\.\pipe\pleiades-worker` on Windows (access for the current user and SYSTEM) and a Unix socket on Linux (`$XDG_RUNTIME_DIR/pleiades-worker.sock` in user mode, `/run/pleiades-worker/api.sock` in system mode with mode 0660 and the group `pleiades-worker`). It speaks JSON lines and offers `status`, `models`, `pause` and `resume`. `python -m cli status --json` calls it and falls back to `status.json`. `python -m cli doctor` checks `nvidia-smi`, the driver, each runtime, the Platform_CA trust, a TLS handshake and a `hello` dry run, with redacted output. Rocket Desktop uses the Local_API to show status, models and availability.
### Rollout order
Gateway and migrations first, the new Worker bundle second, the Rocket Desktop section last. Each milestone can be deployed alone, and nothing is deployed before the owner asks.
| Milestone | Content |
|---|---|
| M0 | Decisions log entry, CI on Windows and Linux |
| M1 | Server: allow-list eligibility, `llamacpp` accepted, migrations 0017 to 0019, Public_Model_Id, reasoning normalization, token rotation |
| M2 | External_Backend: registry, sync, dispatcher, health, panel, quota |
| M3 | Auto with backend candidates and the evaluation report |
| M4 | Worker_Core refactor: runtime contract, Ollama detected, VRAM planner |
| M5 | Managed llama.cpp adapter |
| M6 | Installer modes, Local_API, `status --json`, `doctor`, Linux auto-update |
| M7 | Rocket Desktop section and reasoning display, Rocket Web reasoning display |
| M8 | Transcription route |
Migrations are numbered, additive and reversible: 0017 `worker_safety`, 0018 `catalog_normalization`, 0019 `worker_scope_and_tokens`, 0020 `external_backends`. Because the gateway ignores what it does not know and accepts `llamacpp` early, an older worker keeps working while the gateway is upgraded first. The decision to keep LiteLLM retries, fallbacks and routing strategies off is in [decisions.md](decisions.md) (ADR 17).
## Credentials

| Credential | Held by | Used for |
|---|---|---|
| Personal key (`sk-…`) | User | Inference from Rocket Desktop or any OpenAI client. Generated in Rocket Web. |
| Rocket Web service key | Rocket Web | Chat on behalf of the signed-in user. Accepted only from the Rocket Web addresses. |
| Registration code (`pld_rc_…`) | Administrator or owner, then the worker | One-time exchange for a worker token. |
| Worker token (`pld_wk_…`) | Worker | The worker connection only. Never inference or administration. |
| Administrator session | People in `PLEIADES_ADMIN_EMAILS` | Panel, after OIDC sign-in. |
| Master key (`PLEIADES_MASTER_KEY`) | Operator | Command-line maintenance only. |

## Images

Only Docker Official Images and Docker Hardened Images (`dhi.io`), pinned by digest.

| Container | Image |
|---|---|
| `pleiades-gateway` | `pleiades-gateway:1.0.0`, built from `deploy/Dockerfile.gateway` on `dhi.io/python:3.13`: no shell, no package manager, non-root, read-only root file system |
| `pleiades-postgres` | `dhi.io/postgres:17` |
| `pleiades-proxy` | `dhi.io/caddy:2` |
| `rocket-web` | `rocket-web:1.0.0` on `dhi.io/python:3.14` |
| `rocket-web-postgres` | `rocket-web-postgres:1.0.0`, Docker Official `postgres:19` plus pgvector |
| `rocket-web-proxy` | Docker Official `caddy` |
| `rocket-web-keycloak` | `dhi.io/keycloak:26` |

## Data handling and outbound connections

Prompts, responses and file text are not stored by default. The gateway spend logs keep no content (`store_prompts_in_spend_logs: false`), the queue payload and checkpoints are cleared `PLEIADES_PAYLOAD_TTL_HOURS` (default 24) after a job ends, and log output passes through a filter that removes keys and tokens. `PLEIADES_DEBUG_CONTENT_LOGGING=true` turns content storage on for debugging, with a red warning banner on every panel page.

Nothing leaves the host unless the administrator configures it. `server/egress.py` turns off, before the gateway loads, everything the upstream gateway contacts on its own; a value that is already in the container environment wins and is logged at start. `deploy/docker-compose.yml` does not pass these switches on, so turning one on means adding its line to the `gateway` service.

| Upstream feature | Pleiades default |
|---|---|
| Model price map, beta headers, router presets, policy templates (GitHub raw) | Bundled copies (`LITELLM_OFFLINE_MODE=true`, `LITELLM_LOCAL_*`) |
| Blog feed and latest release check | Off; the panel no longer shows them |
| Usage telemetry and the panel Telemetry page | Vetoed (`LITELLM_TELEMETRY_DISABLED=true`); page removed |
| Password breach check, exchange rates, Codex catalog, Hugging Face tokenizers | Off (offline mode, `HF_HUB_OFFLINE=1`) |
| Enterprise license check | Never configured |
| Prisma and Next.js telemetry | Off (`CHECKPOINT_DISABLE=1`, `NEXT_TELEMETRY_DISABLED=1`) |

The panel has no analytics script, and its upstream documentation links point to the local Documentation screen. `scripts/scan-panel-egress.py` fails the image build when the built panel refers to a telemetry or upstream host. Rocket Web follows the same rule: it runs with `OFFLINE_MODE=true` and downloads no model on its own.

## Repository layout

```text
pleiades/
├── gateway/   LiteLLM v1.113.2 fork; every change is recorded in gateway/UPSTREAM.md
├── server/    Pleiades code loaded by the gateway: auth, provider, scheduler, quotas,
│              workers, governance, privacy, audit, observability, admin, migrations
├── worker/    worker agent: cli/, runtimes/ (llama.cpp, Ollama, vLLM), install/ (Windows, Linux)
├── deploy/    compose project, gateway Dockerfile, Caddyfile, .env.example
├── scripts/   tests, e2e checks, scanners, update-gateway
├── tests/     unit, property, integration and worker tests
└── docs/      this documentation and the brand guide
```
