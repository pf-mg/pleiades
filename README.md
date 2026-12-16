<div align="center">

<img src="https://capsule-render.vercel.app/api?type=waving&color=0:0B0C0E,55:2A2410,100:D4AF37&height=200&section=header&text=Pleiades&fontSize=60&fontColor=F5F1E8&animation=fadeIn&fontAlignY=36&desc=Distributed%20LLM%20inference%20on%20your%20own%20GPUs&descAlignY=58&descSize=18" alt="Pleiades" width="100%" />

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/brand/assets/logo-dark.svg" />
  <img src="docs/brand/assets/logo-light.svg" alt="Pleiades logo" height="72" />
</picture>

<br /><br />

<img src="https://img.shields.io/badge/version-1.0.0-D4AF37?style=for-the-badge" alt="Version 1.0.0" />
<img src="https://img.shields.io/badge/LiteLLM-v1.113.2%20fork-0B0C0E?style=for-the-badge" alt="LiteLLM v1.113.2 fork" />
<img src="https://img.shields.io/badge/Python-3.13-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.13" />
<img src="https://img.shields.io/badge/PostgreSQL-17-4169E1?style=for-the-badge&logo=postgresql&logoColor=white" alt="PostgreSQL 17" />
<br />
<img src="https://img.shields.io/badge/Workers-Ollama%20%C2%B7%20vLLM-3FD0E0?style=for-the-badge" alt="Ollama and vLLM workers" />
<img src="https://img.shields.io/badge/Docker-Hardened%20Images-2496ED?style=for-the-badge&logo=docker&logoColor=white" alt="Docker Hardened Images" />
<img src="https://img.shields.io/badge/API-OpenAI%20compatible-412991?style=for-the-badge&logo=openai&logoColor=white" alt="OpenAI-compatible API" />

<br /><br />

**[Access](#-access)** ·
**[How it works](#-how-it-works)** ·
**[Structure](#-repository-structure)** ·
**[Quick start](#-quick-start)** ·
**[Docs](#-documentation)**

</div>

---

Pleiades turns GPUs spread across many machines into one shared, governed inference service. Clients call a single OpenAI-compatible API; Pleiades checks who is calling, applies per-person quotas, picks a model and runs the request on a worker machine next to Ollama or vLLM. Prompts and answers are not stored, and nothing leaves the network on its own.

It is the backend of **Rocket Web** (web chat) and **Rocket Desktop** (desktop app).

## 🚪 Access

| What | Address | Who |
|---|---|---|
| 💬 Rocket Web (chat) | `http://<SERVER_HOST>` | Users, through single sign-on |
| 🛡️ Pleiades panel | `https://<SERVER_HOST>:4443/ui` | Administrators, through single sign-on |
| 🔌 OpenAI-compatible API | `http://<SERVER_HOST>:4000/v1` | Rocket Desktop and other clients, with a personal key `sk-…` generated in Rocket Web |
| 🎮 Worker port | `http://<SERVER_HOST>:4001` | Worker machines (outbound WebSocket) |

```sh
curl http://<SERVER_HOST>:4000/v1/models -H "Authorization: Bearer sk-<YOUR_KEY>"
```

The model `auto` is always listed first: it chooses a model that fits each request.

## 🧭 How it works

```mermaid
flowchart LR
    RW["💬 Rocket Web"] -- "service key + e-mail" --> GW
    RD["💻 Rocket Desktop"] -- "personal key" --> GW
    AD(["🛡️ Administrator"]) -- "panel · SSO" --> GW
    subgraph PL["Pleiades"]
        GW["⚙️ Gateway<br/>LiteLLM fork + server/<br/>auth · quotas · Auto · queue"]
        DB[("🐘 PostgreSQL")]
        GW <--> DB
    end
    W1["🎮 Worker · Ollama"] -- "outbound WebSocket" --> GW
    W2["🎮 Worker · vLLM"] -- "outbound WebSocket" --> GW
    GW -. "SSO" .-> IDP["🔐 OIDC provider"]
```

- **Per-person quotas** over 5 hours, a week and a month, in weighted tokens. A user over quota waits behind the others and can be paused and resumed.
- **Workers dial out.** A GPU machine needs no open port: it connects to the gateway and receives jobs over a WebSocket.
- **Your own GPU.** A user can connect their own machine and use it with `minha-gpu/<model>` at no quota cost, or share it with everyone.
- **Governance.** Models are approved in a central catalog; every administrative action is audited.

The full picture, with Rocket Web, Rocket Desktop, the identity providers and every container, is in [docs/architecture.md](docs/architecture.md).

## 🗂️ Repository structure

```text
pleiades/
├── gateway/   🧩 LiteLLM v1.113.2 fork (no enterprise code) · changes in gateway/UPSTREAM.md
├── server/    ⚙️ Pleiades code loaded by the gateway: auth, quotas, Auto, job queue, workers, audit
├── worker/    🎮 Worker agent and installers for Windows and Linux
├── deploy/    🐳 Compose project: gateway, PostgreSQL, Caddy proxy
├── scripts/   🛠️ Tests, end-to-end checks, scanners, LiteLLM update
├── tests/     ✅ Unit, property, integration and worker tests
└── docs/      📚 Documentation and brand guide
```

## 🚀 Quick start

**Server**

```sh
cp deploy/.env.example deploy/.env      # fill in the secrets; never commit it
docker compose -f deploy/docker-compose.yml up -d --build
```

**Worker** — create a registration code in the panel (Worker codes screen; creating it is the approval), then run one command on the worker machine. `<host>` is `PLEIADES_WORKER_PUBLIC_URL`, for example `https://192.0.2.10:4001`:

```powershell
# Windows (PowerShell, no administrator rights)
irm https://<host>:4001/install.ps1 | iex
```

```sh
# Linux (systemd)
curl -fsSL https://<host>:4001/install.sh | bash
```

On a machine that does not trust the platform certificate yet, copy the Bootstrap_Command from the panel instead (Windows and Linux). It checks the CA fingerprint (`<CA_FINGERPRINT>`) before it downloads anything, and Linux pipes it into `bash`. The Installer asks for the code (hidden) or reads `PLEIADES_CODE` (set it in the shell first: `export PLEIADES_CODE=... && curl ... | bash`; a prefix before `curl` would not reach `bash`), and downloads the worker from `https://<host>:4001/worker-bundles/manifest.json` with a SHA-256 check. Options (`--runtime`, `--uninstall`, `--unregister`, `-Uninstall`, `-Unregister`) are in [Operations](docs/operations.md#install-a-worker-with-the-installer). `worker/install/pleiades-worker-start.ps1` is for development only.

**Tests**

```sh
uv run pytest && uv run python scripts/scan-neutrality.py && uv run python scripts/scan-secrets.py
```

## 📚 Documentation

| Document | Contents |
|---|---|
| [Architecture](docs/architecture.md) | Pleiades, Rocket Web and Rocket Desktop together: components, ports, request flow, jobs, workers, credentials, data handling |
| [Operations](docs/operations.md) | Deploy, connect Rocket Web, install workers, back up, update, update LiteLLM, tests and quality gates |
| [Security](docs/security.md) | Security model, licensing, neutrality and the latest scan results |
| [Rocket API contract](docs/rocket-api-contract.md) | Routes, fields and error codes the Rocket clients use |
| [Decisions](docs/decisions.md) | Architecture decision records |
| [To do](docs/TODO.md) | Open work |
| [Brand](docs/brand/README.md) | Visual identity |

## 📄 License

The gateway is based on [LiteLLM](https://github.com/BerriAI/litellm) (MIT). Credits and third-party licenses are in [NOTICE](NOTICE); the analysis is in [docs/security.md](docs/security.md#licensing).

<div align="center">
<img src="https://capsule-render.vercel.app/api?type=waving&color=0:D4AF37,45:2A2410,100:0B0C0E&height=110&section=footer" alt="" width="100%" />
</div>
