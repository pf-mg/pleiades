# PLEIADES Desktop Harness

Desktop interface (Electron + React + TypeScript) for the PLEIADES chatbot and the Pi-based
agentic harness. Implements the product surface defined in
[`docs/desktop-harness-requirements-v3b.md`](../docs/desktop-harness-requirements-v3b.md).

> **Status — GUI-first foundation.** This pass delivers the full desktop UI and the monorepo
> architecture from §13B, runnable end-to-end. The backend (model inventory, sessions, Git,
> harness events) runs as **typed mocks with simulated streaming** so every screen is
> demonstrable. Real wiring — rewriting the Python node in TS (registration, heartbeat, Ollama
> with proxy-env disabled per §6.2), spawning Pi over RPC JSONL, SQLite persistence, OS sandbox
> and Git — slots in behind the same contracts without UI changes.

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
