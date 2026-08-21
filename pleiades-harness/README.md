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
> | `openai_compat` (configured servers) | ✅ implemented | user-configured remote OpenAI-compatible servers with a declared `trust_zone` |
>
> Remaining: validate packaging/installers on the pilot platforms; OS sandbox.
>
> A fixed `openshift_ai` route existed until F16. It was removed once configured
> OpenAI-compatible servers covered the institutional case: an OpenShift AI endpoint is
> reached as an `openai_compat` provider declared `institutional`.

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

### Visual theme

`docs-theme/` (a MkDocs `custom_dir`, so still nothing inside `docs/diataxis/`) restyles
Material with the harness's own design tokens, so the in-app help does not read as a
third-party site opened inside the product:

- **Palette** — [`pleiades.css`](docs-theme/assets/pleiades/pleiades.css) mirrors the light and
  dark tokens from `src/renderer/styles/theme.css`. Values there are **copied, not invented**;
  if a token changes in the renderer, change it here too.
- **Fonts** — IBM Plex Sans Condensed (headings), IBM Plex Sans (body), IBM Plex Mono (code),
  self-hosted in `docs-theme/assets/pleiades/fonts/` from the `@fontsource*` packages.
  Self-hosting is a requirement, not a preference: the help window runs under a no-network CSP.
- **Logo** — `apps/desktop/build/icon.svg`, copied (not symlinked, so clean checkouts and CI
  work). One `theme.logo` value feeds both the header and the hamburger drawer.
- **Code blocks** — they use the app's own recipe (`color-mix` of ink over panel, plus a
  1px border). The border is load-bearing: without it, in dark mode the code surface and the
  content panel sit ~2 luminance points apart and the block visually disappears. Syntax tokens
  are mapped to the harness accent hues rather than Material's slate defaults.

`watch: [docs-theme]` in `mkdocs.yml` is what makes `docs:serve` live-reload on theme edits —
MkDocs does not watch the custom dir on its own.

### Deployment targets

`use_directory_urls: false` makes one build portable across all three targets, since nothing
depends on a server resolving directory indexes and no absolute base path is baked in. The
cost is that URLs end in `.html`.

| Target | Status |
|---|---|
| Local preview | ✅ `npm run docs:serve` |
| In-app help inside Electron | ✅ Help → *Documentação do PLEIADES* (`F1`, `Cmd+?` on macOS) |
| GitHub Pages | ⏳ the build is ready; the Actions workflow is not written yet, and whether these docs should be public is an open product decision — tracked in the repo-root `TODOS.md` (P2) |

### In-app help

[`src/main/docsHost.ts`](apps/desktop/src/main/docsHost.ts) serves `dist-docs/` over a
`pleiades-docs://` scheme, reusing the boundary-checked path resolver already covered by
`appletProtocol.test.ts`. The help window carries **no preload and no bridge** — the
documentation is content, not an applet, so it gets no channel to the harness — and runs in
its own session that cancels every request outside the scheme. External links (`diataxis.fr`,
the Material footer) open in the OS browser rather than failing silently.

It is served over a scheme rather than `file://` for a concrete reason: under `file://`
everything renders, but search dies, because its web worker cannot be created from that
origin. A real origin fixes it. Verified end-to-end against a running Electron instance —
search returns results in ~200 ms over the custom scheme, with no CSP violations.

Two consequences worth remembering:

- `theme.font: false` in `mkdocs.yml` is **not cosmetic**. Material fetches Roboto from
  Google Fonts by default, which an offline-first app under a no-network CSP cannot do.
- `npm run docs:build` must run **before packaging**. `electron-builder` copies `dist-docs/`
  to `Resources/docs` via `extraResources` but does not generate it. If it is missing, the
  build still succeeds and Help reports an actionable message at runtime instead of failing.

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
  `pi_provider`, `openai_compat` — shown on every session, message and in the model selector
  (§10A, RF-006). Local/Pi paths stream tokens; governed paths show progress (no streaming in MVP).
- **`@`-mentions** with file autocomplete and a pre-send confirmation when content leaves the
  machine (RF-011, §12A.2A).
- **Permission gates** with approval scope, and **diff approval** with per-file accept/reject —
  nothing is written before approval (RF-013, §13A).
- **Projects as folders** with secrecy/inference and permission profiles, Git state, and skill
  inheritance (RF-010, RF-010A, §15.5, §15.6, §12A.5).
- **Governance**: dual-whitelist model list, node/Pi/server status with recovery actions,
  local audit timeline, onboarding (§12A.1), light/dark themes.
