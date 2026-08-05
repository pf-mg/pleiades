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

npm run docs:serve          # documentation site at http://localhost:8123 (see Documentation)
npm run docs:build          # static documentation into dist-docs/
```

### Connect to a PLEIADES Server (Phase 4) — ready to run

The governed path (`pleiades_server`) is implemented and waits only on a credential. The Node
Token only registers/heartbeats; inference uses the Application API Key obtained automatically via
`/node/console-key` (§15.1). Point the app at a live instance with two env vars:

**macOS / Linux (bash/zsh):**

```bash
# 1) Verify the full server path end-to-end WITHOUT the UI
#    (health → register → Application API Key → heartbeat → governed /chat):
PLEIADES_API_URL=http://10.32.0.47:8000 \
PLEIADES_NODE_TOKEN=<seu-node-token> \
npm run verify:server

# 2) Run the desktop app already connected to that server
#    (registers on startup, then pleiades_server models become selectable):
PLEIADES_API_URL=http://10.32.0.47:8000 \
PLEIADES_NODE_TOKEN=<seu-node-token> \
npm run dev

PLEIADES_API_URL=http://10.32.0.47:8000 \
PLEIADES_NODE_TOKEN=1F32F9DD-4360-4E9E-B514-EF5EF7CADBD5 \
npm run dev
```

**Windows (PowerShell):** `$env:` sets the variables for the current session, so you only need to
set them once before running either command.

```powershell
# 1) Verificar o caminho do servidor (sem UI):
$env:PLEIADES_API_URL  = "http://10.32.0.47:8000"
$env:PLEIADES_NODE_TOKEN = "<seu-node-token>"
npm run verify:server

# 2) Rodar o app já conectado ao servidor:
$env:PLEIADES_API_URL  = "http://10.32.0.47:8000"
$env:PLEIADES_NODE_TOKEN = "<seu-node-token>"
npm run dev
```

For a single command without keeping the variables in the session, use a child scope:

```powershell
& { $env:PLEIADES_API_URL="http://10.32.0.47:8000"; $env:PLEIADES_NODE_TOKEN="<seu-node-token>"; npm run dev }
```

**Windows (cmd.exe):**

```bat
set "PLEIADES_API_URL=http://10.32.0.47:8000" && set "PLEIADES_NODE_TOKEN=<seu-node-token>" && npm run dev
```

Alternatively, persist the credentials (no env needed next time) in
`~/.pleiades/settings.json` — `{ "apiUrl": "http://10.32.0.47:8000", "nodeToken": "<token>" }`.
The Application API Key is fetched and cached there automatically after the first connect.
(Secrets in a JSON file is an MVP limitation; the OS vault is the target per §15.1.)

## Documentation

Two kinds of documents live under `docs/`, and they are not interchangeable:

| Path | What it is | Audience |
|---|---|---|
| `docs/*.md` | Engineering specs and decision records — `feature-*.md`, `spike-*.md`, `analise-*.md`, `features-overview.md` (the top-level requirements spec lives one level up, in the repo-root `docs/`) | Whoever builds the harness |
| `docs/diataxis/` | Product documentation, organised per [Diátaxis](https://diataxis.fr/) — tutorials, how-to guides, reference, explanation (pt-BR) | Whoever **uses**, extends, administers or maintains the product |

`docs/diataxis/` has a **dual role**: it is also an OKF wiki, registrable as a project
knowledge base by F3 and checkable with `validar_wiki_okf`. Every page carries OKF
frontmatter (`type`, `title`, `description`, `tags`, `timestamp`, `diataxis`) and links to
its siblings with relative `.md` paths, so it stays readable in Obsidian and inside the
harness itself.

### The site

The static site is generated by [Material for MkDocs](https://squidfunk.github.io/mkdocs-material/):

```bash
npm run docs:serve          # live preview at http://localhost:8123, reloads on save
npm run docs:build          # static output into dist-docs/
```

The first run provisions a Python virtualenv in `.venv-docs/` from `requirements-docs.txt`
(Python 3 must be on the PATH); [`scripts/docs.mjs`](scripts/docs.mjs) hides that behind the
usual npm flow. Both `.venv-docs/` and `dist-docs/` are gitignored.

The design rule is that **the generator is a read-only consumer of `docs/diataxis/`, never
its owner**. [`mkdocs.yml`](mkdocs.yml) therefore lives outside that folder and adds nothing
to it: no generator-specific frontmatter, no rewritten links, no moved files. Page titles in
the navigation are read from the OKF `title` key, so renaming a page is a single edit. The
consequence worth knowing: switching to another generator later would cost the config, not
the content.

`docs:build` runs `--strict`, which fails on broken internal links and on pages missing from
the navigation — the same structural check `validar_wiki_okf` performs on the source, applied
to the output.

### Deployment targets

`use_directory_urls: false` makes one build portable across all three targets, since nothing
depends on a server resolving directory indexes and no absolute base path is baked in. The
cost is that URLs end in `.html`.

| Target | Status |
|---|---|
| Local preview | ✅ `npm run docs:serve` |
| GitHub Pages | ✅ the build is ready; the Actions workflow is not written yet |
| In-app help inside Electron | ⏳ not implemented |

For the in-app help, serve `dist-docs/` through a custom scheme via the `protocol.handle`
machinery already used for applets in `src/main/appletHost.ts` — **not** through `file://`.
Everything renders under `file://`, but client-side search breaks there: its web worker
cannot be created from that origin. A real origin fixes it.

> **Toolchain note.** Versions are pinned in `requirements-docs.txt` on purpose. MkDocs 2.0
> is an incompatible rewrite — it drops the plugin system, replaces YAML with TOML, and at the
> time of pinning ships with no license. Material does not run on it and already declares
> `mkdocs<2`. The upgrade path is therefore *not* MkDocs 2.0: either stay in this range, or
> move to [Zensical](https://zensical.org/), the drop-in successor from the same team.
> Re-evaluate once Zensical has a verifiable license and track record.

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
