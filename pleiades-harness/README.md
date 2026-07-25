# PLEIADES Desktop Harness

Desktop interface (Electron + React + TypeScript) for the PLEIADES chatbot and the Pi-based
agentic harness. Implements the product surface defined in
[`docs/desktop-harness-requirements-v3b.md`](../docs/desktop-harness-requirements-v3b.md).

> **Status — real local backend (Phase 1–2 done).** The Electron app now runs on a **real
> node backend**: dynamic Ollama inventory + security checks (§6.2), real **streaming** local
> chat with multi-turn history, durable JSON persistence under `~/.pleiades`, real workspace
> filesystem + `@`-mention content with boundary enforcement, and real Git state. The mock
> backend is kept only for `preview:web` (browser design review).
>
> | Capability | Electron (real) | Notes |
> |---|---|---|
> | Local chat (`local_only`) | ✅ real, streaming | App → Ollama, proxy-env never consulted |
> | Model inventory / governance | ✅ real | `GET /api/tags`, dynamic refresh |
> | Sessions / projects / messages | ✅ real, persisted | `~/.pleiades/store.json` (SQLite is the later target) |
> | Workspace files + `@`-mentions | ✅ real | fs walk + content read, boundary-checked |
> | Git per project | ✅ real | branch/remotes/status/last-commit via `git` |
> | System status / onboarding | ✅ real | probes Ollama, Pi binary, server reachability |
> | `pleiades_server` (governed) | ✅ implemented | register + Application API Key + heartbeat + `/chat`; set creds to connect (see below) |
> | Pi subscriptions (`pi_provider`) | ✅ implemented | discovers `pi --list-models`, runs `pi --print` with authenticated providers |
> | Agentic tools/diff via **Pi RPC** | ✅ implemented | Pi runs under `--print --mode json --session-dir`; structured events translated in `packages/harness-adapter` (§14.8) |
> | `openshift_ai` | ⏳ Phase 4b | honest placeholder until institutional contract is final |
>
> Remaining: validate packaging/installers on the pilot platforms; OpenShift AI contract;
> OS sandbox.

## Layout (monorepo, npm workspaces)

```
pleiades-harness/
  packages/contracts         # §14 data contracts (zod) + PleiadesClient + HarnessEvent (§14.8)
  packages/core              # model inventory, dual-whitelist governance, system status (§6 → TS)
  packages/harness-adapter   # PleiadesHarnessAdapter: Pi → PLEIADES event translation (§7, §14.8)
  packages/project-store     # projects, sessions, messages, Git, skills (SQLite is the target)
  apps/desktop               # Electron main + preload + React renderer
    src/main                 # window, IPC allowlist, event forwarding
    src/preload              # the only renderer↔Node bridge (contextIsolation)
    src/shared/backend.ts    # composes the packages into one PleiadesClient
    src/renderer             # React UI (design system, components, store)
```

The renderer talks to a single `PleiadesClient`. In Electron it is the IPC bridge; under
`preview:web` (plain browser) the same mock backend runs in-process — so the UI is identical
whether or not Pi/Electron are present (the isolation §18 asks for).

## Run

```bash
npm install                 # from this folder (pleiades-harness/)

npm run dev                 # Electron app (electron-vite, HMR)
npm run preview:web         # renderer in a browser at http://localhost:5181 (mock backend)
npm run build               # package the renderer + main + preload
npm run typecheck           # tsc across the workspace
```

### Connect to a PLEIADES Server (Phase 4) — ready to run

The governed path (`pleiades_server`) is implemented and waits only on a credential. The Node
Token only registers/heartbeats; inference uses the Application API Key obtained automatically via
`/node/console-key` (§15.1). Point the app at a live instance with two env vars:

**macOS / Linux (bash/zsh):**

```bash
# 1) Verify the full server path end-to-end WITHOUT the UI
#    (health → register → Application API Key → heartbeat → governed /chat):
PLEIADES_API_URL=http://192.0.2.10:8000 \
PLEIADES_NODE_TOKEN=<seu-node-token> \
npm run verify:server

# 2) Run the desktop app already connected to that server
#    (registers on startup, then pleiades_server models become selectable):
PLEIADES_API_URL=http://192.0.2.10:8000 \
PLEIADES_NODE_TOKEN=<seu-node-token> \
npm run dev

PLEIADES_API_URL=http://192.0.2.10:8000 \
PLEIADES_NODE_TOKEN=1F32F9DD-4360-4E9E-B514-EF5EF7CADBD5 \
npm run dev
```

**Windows (PowerShell):** `$env:` sets the variables for the current session, so you only need to
set them once before running either command.

```powershell
# 1) Verificar o caminho do servidor (sem UI):
$env:PLEIADES_API_URL  = "http://192.0.2.10:8000"
$env:PLEIADES_NODE_TOKEN = "<seu-node-token>"
npm run verify:server

# 2) Rodar o app já conectado ao servidor:
$env:PLEIADES_API_URL  = "http://192.0.2.10:8000"
$env:PLEIADES_NODE_TOKEN = "<seu-node-token>"
npm run dev
```

For a single command without keeping the variables in the session, use a child scope:

```powershell
& { $env:PLEIADES_API_URL="http://192.0.2.10:8000"; $env:PLEIADES_NODE_TOKEN="<seu-node-token>"; npm run dev }
```

**Windows (cmd.exe):**

```bat
set "PLEIADES_API_URL=http://192.0.2.10:8000" && set "PLEIADES_NODE_TOKEN=<seu-node-token>" && npm run dev
```

Alternatively, persist the credentials (no env needed next time) in
`~/.pleiades/settings.json` — `{ "apiUrl": "http://192.0.2.10:8000", "nodeToken": "<token>" }`.
The Application API Key is fetched and cached there automatically after the first connect.
(Secrets in a JSON file is an MVP limitation; the OS vault is the target per §15.1.)

## What the UI demonstrates

- **Unified conversation** (no chat-vs-agent mode): attaching a project + citing files turns the
  same thread agentic (RF-004, RF-007).
- **Inference paths** with distinct hues and microcopy — `local_only`, `pleiades_server`,
  `openshift_ai`, `pi_provider` — shown on every session, message and in the model selector
  (§10A, RF-006). Local/Pi paths stream tokens; governed paths show progress (no streaming in MVP).
- **`@`-mentions** with file autocomplete and a pre-send confirmation when content leaves the
  machine (RF-011, §12A.2A).
- **Permission gates** with approval scope, and **diff approval** with per-file accept/reject —
  nothing is written before approval (RF-013, §13A).
- **Projects as folders** with secrecy/inference and permission profiles, Git state, and skill
  inheritance (RF-010, RF-010A, §15.5, §15.6, §12A.5).
- **Governance**: dual-whitelist model list, node/Pi/server status with recovery actions,
  local audit timeline, onboarding (§12A.1), light/dark themes.
