# PLEIADES — inventory of open tasks and specifications

Updated on 2026-07-25. This revision is an **audit of the code** against the previous
documentation inventory (2026-07-22), not just a re-read of the Markdown files. Items that the
specs declared pending but that are already implemented were moved to the section
[Delivered and verified in the code](#delivered-and-verified-in-the-code), with the evidence
(file:line) that justifies the change of state.

Where the spec and the code disagree, **the code wins**, and the remaining item is to update the
spec, not to reimplement.

*Addition after the audit: **F17 — Project export/import** — spec written and
phases 0–3 implemented on 2026-08-05.*

> **Resuming work (paused on 2026-08-05, to continue from another machine).**
> The next item is the **decision on `.pleiades/meta/`**, in the section
> [Decisions needed](#decisions-needed--do-not-start-in-full), marked
> with ⬅️, which summarizes where the conversation stopped and what to read first.
> A practical F17 follow-up that only the real machine can close: **export a project in the packaged app,
> take the `.zip` to the other Mac and import it there**. The native file dialogs are the only part
> of the flow that has never been exercised, since `preview:web` does not have them.

> **Note from 2026-12 — the harness left this repository.** The desktop client is now **Rocket**
> (separate repository: <https://github.com/agnoldo/rocket>; contract with the server in
> [docs/rocket-api-contract.md](rocket-api-contract.md)). The pleiades-harness/ folder and the
> docs/desktop-harness-*.md files were removed; the paths cited below with those prefixes are
> **historical references** and can still be recovered from Git history. The Harness items
> in this inventory (F1–F17, packaging, typecheck, documentation) must be reassessed in
> the Rocket backlog.

## How to use

- **P0**: close before considering the Community Preview ready.
- **P1**: next product cycle; sufficiently defined specification.
- **P2**: important, but depends on P1, further detailing or evidence of use.
- **P3**: future bet; do not start without the indicated trigger.
- Items under **Decisions needed** are not ready for full implementation.

## P0 — close validation and consistency of the current base

- [ ] **Validate F4 in a real environment and in the packaged build.** The only open F4 item: the
  E2E of the agentic loop with a real model (`executar_sql` → artifact), the DuckDB binding and the
  `excel` extension in the packaged build — including the actionable error on an offline machine — and
  the behavior with a small model. The code is ready (`analysisEngine.ts`,
  `resources/data-tools/*.mjs`, `@duckdb/node-api` already in `asarUnpack`); the script still has to be
  run. Source: `feature-f4-analise-de-dados.md` §9.
- [ ] **Finish the manual validation of the applet host.** The script in §3 of the spike still has
  all boxes unchecked: theme, Node isolation, network blocking,
  traversal/`file://`, own resources and `context.get()`. Record PASS/FAIL in the
  document. Source: `spike-f13-applet-host.md`.
- [x] **Reconcile the Harness base documentation with the implemented state.**
  *(Closed on 2026-07-25.)* v3b now declares itself **canonical**; v1, v2 and v3 are
  marked as historical; the runtime memo went from `for decision` to
  **decided — Option B (Node/TS + Electron)**. Sources:
  `desktop-harness-requirements-v3b.md`
  and `desktop-harness-runtime-decision.md`.
- [x] **Eliminate the duplicate of the embedded Pi spec.** *(Closed on 2026-07-25.)* The copy
  in `docs/` was a strict subset of the other (0 exclusive lines, 97 lines fewer) and
  became a redirect; the one in `pleiades-harness/docs/` is canonical and records the
  implementation. Sources: [`docs/embedded-pi-spec.md`](embedded-pi-spec.md) and
  `pleiades-harness/docs/embedded-pi-spec.md`.
- [ ] **Close the remaining Harness MVP items.** Two remain: validate
  packaging/installers on the pilot platforms (mac/win/linux already declared in
  `electron-builder.yml`) and advance the OS sandbox. *(The translation of Pi's
  structured events/RPC is delivered, and the status table in
  `pleiades-harness/README.md` was already corrected on 2026-07-25.
  The OpenShift AI contract left the list on 2026-08-06: the route was removed from the product, and
  such an endpoint is reached as an institutional `openai_compat` provider.)*

## P1 — ready specifications or direct continuations

- [x] **F9 — Resource bundle, Phases 2–4.** *(Delivered on 2026-07-25.)*
  Export and import of a mixed kit (personas + prompts + skills + tools)
  as a folder or `.zip`, with preview, per-item conflict resolution (skip/replace/
  duplicate), "apply to all" and aggregated audit. Zip implemented on `node:zlib`,
  with no new dependency. **Unblocks F10 and Phase 4 of F13.** Notes and divergences in §11 of the
  spec. Source:
  `feature-f9-exportacao-importacao-de-recursos.md`.
- [ ] **F2 — Phases 3 and 4.** Phases 1+2 delivered. Still missing: the deep link
  `pleiades://template/<id>?field=value` (protocol registration in Electron, `open-url` /
  `second-instance`, never sends automatically) and the CAPTEI/CO-STAR creation
  assistant based on meta-prompting. Source:
  `feature-f2-biblioteca-de-prompts.md` §6–§7.
- [ ] **F7 — Resolve `python3` on Windows (portability of Python tools).** All
  example manifests declare `"binaries": ["python3"]` and run
  `command: ["python3", "run.py"]`. On Windows that name only exists in the
  Microsoft Store installation; the python.org installer creates `python.exe` and `py.exe`. The diagnostic
  in `tool-requirements.ts:21`
  already covers the `.exe/.cmd/.bat` extensions and the App Execution Aliases, but the **execution**
  fails the same way. Scope: resolve the interpreter per platform at spawn (accept
  `python3` → `python` → `py -3`), or allow a per-platform command in the manifest —
  and add `ffmpeg` to `INSTALL_HINTS`, which currently has no entry (it falls back to the generic hint).
  It affects **all** example Python tools, not one in particular; raised while
  implementing `transcrever_audio`, which documents the limitation in its README and fails with
  an explicit message on Windows.
- [ ] **F7 — Tools, Phase 4 (library).** There are 12 example tools in
  `pleiades-harness/docs/examples/tools/`, but none is **distributed** with the app: it is still necessary to
  decide the composition of the first wave and how it reaches the user (bundled,
  installable, via F9 bundle). Include the `imagem_converter` tool — batch image
  conversion, spec ready and **not implemented** (the existing `gerar_imagem` is something else:
  text→image via OpenRouter). Sources:
  `feature-f7-ferramentas.md` and
  `tool-imagem-converter-spec.md`.
- [ ] **F13 — Governed applets, Phases 4–5 and Phase 3 debts.** Distribution through
  F9/F10/DomainPack, a "how to write an applet" guide and a live example; then AI-assisted
  creation. Debts recorded in §17 of the spec itself: `infer` always resolves a
  local route (institutional/Pi routes depend on exposing the RF-017 policy as a single
  service in main), the write gate shows the diff *stat* and not the full diff, system
  applets not delivered (only `spike-teste` ships) and there is no UI to edit
  `project.default_tool_ids` — today only by editing `~/.pleiades/store.json`. Source:
  `feature-f13-applets-governados.md`.
- [ ] **F8 — Prompt injection, beyond Phase 1.** Phase 1 is delivered and enabled by
  default. Re-evaluate the spec to record the real state and decide what comes next
  (coverage of new surfaces as F3/F12 advance, calibration of the heuristics with
  real use). Source: `feature-f8-prompt-injection.md`.

## P2 — next capabilities, after detailing or dependencies

- [ ] **F3 — Local OKF knowledge, Phases 2+.** Phase 1 (consumption of a project wiki)
  is delivered. Still missing: ingestion/enrichment ("Save to wiki" from the conversation),
  global wikis and composition, linter/quality and the optional embeddings phase. Before
  broad implementation, close the decisions on distribution, expert vocabulary, PDF
  extraction, scale, viewer license and `llm-wiki-okf` integration. Source:
  `feature-f3-conhecimento-local-okf.md`.
- [ ] **F6 — Routines, Phases 2 and 3.** Phases 0 and 1 confirmed by code audit
  (immediate trigger, one-off scheduling `kind: 'at'`, `run_on_next_launch` policy,
  stop/resume). Phase 2 (recurrence) remains conditioned on real demand. Phase 3 — quality
  of life — is entirely open: **there is not a single call to `Notification` in the
  main process**, and the weekly report does not exist. Source:
  `feature-f6-automacoes.md` §8.
- [ ] **F10 — Team resource registry.** **Unblocked** — the payload format that
  was missing is the F9 `ResourceBundleManifest`, now implemented. Detail the
  team unit, UI position, payload limit and versioning; then implement server,
  client, UI and unpublishing. Source:
  `feature-f10-registro-de-recursos.md`.
- [ ] **F12 — CLI import, Phases 1–4.** Phase 0 (read-only Obsidian spike)
  delivered; there is no CLI import contract in the code. Contracts/executor without
  shell, management, gates and sharing; first close the decisions on the public contract,
  UI, discovery by help, GUI readiness, isolation, limits and external roots. Source:
  `feature-f12-importacao-de-clis.md`.
- [ ] **F15 — Neuron Skills, Phases 1–3.** Phase 0 delivered as a live example (two-sided
  package with `neuron_sync` in `.eml` mode). Decide OAuth/vault, export to F2,
  URL opening, Markdown representation and the collection workspace; then implement incremental
  Gmail and the translation/export. Source:
  `feature-f15-applet-neuron-skills.md`.
- [x] **F17 — Project export/import, Phases 0–3.** *(Delivered on 2026-08-05.)*
  Carries a whole case between installations — settings, instructions, conversations, audit and
  F3/F4/F6 metadata, optionally with the workspace files — as a folder or `.zip`,
  reusing the F9 manifest, zip and conflict vocabulary, with an embedded F9 bundle of the
  referenced resources. Re-importing updates instead of duplicating; local governance is only
  replaced by an explicit act. Export/import screens in the Sidebar. 18 round-trip
  tests between two machines. Notes in §14–§16 of the spec. **Remaining**: offering a
  `.gitignore` when importing into a repository (§8.6) and the optional Phase 4 (hash chaining in
  the audit). Source:
  `feature-f17-exportacao-importacao-de-projeto.md`.
- [ ] **Fix the harness `npm run typecheck`.** The script is `tsc -b`, which looks for
  `pleiades-harness/tsconfig.json` — a file that does not exist and was never in Git (only
  `tsconfig.base.json` and `apps/desktop/tsconfig.json`). That is, the project's typecheck command
  fails before checking anything. What actually covers the whole tree,
  including `packages/*/src`, is `npx tsc -p apps/desktop/tsconfig.json --noEmit`. Fix the
  script or create the solution file at the root. Small scope; found during F17 Phase 0.
- [ ] **Git integration — remote writes.** The write foundation is delivered
  (`gitInit`, `gitCommit`, `changedFiles`, `hasChanges`). Remaining: remotes with ephemeral
  credentials and assisted push. The institutional automatic-commit policy is still not
  fixed in the canonical specification. Source:
  `feature-git-integration.md`.
- [ ] **Publish the documentation on GitHub Pages.** The site is already generated by MkDocs Material
  from `docs/diataxis/` (`npm run docs:build` → `dist-docs/`), and the build is portable
  — `use_directory_urls: false`, relative links, no absolute paths — so it **works
  on GitHub Pages without changes**. Only the Actions workflow is missing: install
  `requirements-docs.txt`, run `docs:build` and publish `dist-docs/`. Small scope.
  *Real dependency, and the reason it is in P2:* decide whether this documentation should be
  **public**. Today the repository is not (`github.com/agnoldo/pleiades-v0` returns 404 without
  authentication) and the pages describe product surface,
  internal contracts and inference paths; publishing is a product decision, not an
  infrastructure one. Alternative if the answer is no: private Pages (requires a paid plan) or
  internal hosting. The local targets and the help embedded in Electron are already delivered.
  Source: `pleiades-harness/README.md` §Documentation and
  `pleiades-harness/mkdocs.yml`.

## Decisions needed — do not start in full

- [ ] **Metadata inside the project (`.pleiades/meta/`).** ⬅️ **NEXT ITEM — resumed here.**
  *(Work paused on 2026-08-05 before starting; nothing was begun, no file touched.)*

  **Where the discussion stopped.** This is the sibling mechanism of F17, and the one that actually solves the
  original case: project folders already synchronized between two machines, where the user wants to
  "sit down at the other machine and carry on". F17 (delivered) covers the other side — the standalone folder
  carried once. **The Phase 0 common to both is already done** (atomic writes, cascade of
  `deleteProject`, project/session scope in the audit, `projectSubgraph()`), which was the
  expensive part; and the file layout of the F17 package (`sessions/<id>.json` + `audit.jsonl`,
  one session per file) was designed on purpose to be the same as `meta/`. The
  `adopt*` methods of `JsonStore` are exactly what folder adoption needs.

  **Four pending decisions, from §8 of the analysis** — none of them technical, all of them
  product decisions:
  1. Name: `.pleiades/meta/` (recommended, reuses the F11 directory) or its own artifact.
  2. Do standalone sessions stay global, or does "move conversation to project" come into existence?
  3. Retention of the per-project `audit.jsonl`: no cap (favors the expert-report case) or rotation?
  4. Can the toggle be vetoed by central policy (RF-017) in `institutional_internal`?

  **Read before resuming:** `analise-metadados-no-projeto.md`
  (§5.3 is the non-negotiable risk — `meta/` outside the boundary that Pi reads and writes, otherwise the
  agent edits its own governance) and §15 of the F17 spec, which records what already exists and
  can be reused.

  Source:
  `analise-metadados-no-projeto.md`.
- [ ] **Domain packs and editions.** Detail UI extensibility, dependencies,
  update atomicity, partial acceptance of policies, release channels and the first
  demonstration. Source:
  `pacotes-de-dominio-e-edicoes.md`.
- [ ] **Proposals for public servants.** Select a small slice by impact,
  risk, available data and sponsor; the current document is a brainstorm, not a committed
  backlog. Source:
  `propostas-servidores-publicos.md`.
- [ ] **Governed autoresearch.** Reassess as a demonstration only after F6/F7/F13 and F8;
  define budget, isolation, rollback and a non-sensitive dataset. Source:
  `idea-autoresearch-governado.md`.
- [ ] **Institutional desktop questions.** Classify allowed Pi providers/subscriptions
  and fix the default for automatic commits. *(The OpenShift AI contract left
  here on 2026-08-06 together with the route.)* Source:
  `desktop-harness-requirements-v3b.md`.

## P3 — strategic items explicitly postponed

- [ ] **Progressive auto-update after the Community Preview.** Signed updates, Preview/Stable
  channels, staged rollout and rollback. **Trigger:** a real Preview base, signed installers
  and a stable release pipeline.
- [ ] **Isolated worker for large normative batches.** Recoverable subprocess for the
  `NormativeWorkflowService`. **Trigger:** memory/latency budget exceeded in tests
  with 30/300 pairs or in real use.
- [ ] **Separate publication of PLEIADES Grid.** Own repository, versioned OpenAPI,
  deployment and compatibility with the Harness. **Trigger:** institutional demand and an operating
  partner after the Harness Preview.

## Delivered and verified in the code

Items that the 2026-07-22 inventory listed as pending and that the 2026-07-25
audit found implemented. Where the spec still says otherwise, **the spec is what
needs to be updated**.

| Item (previous state) | Evidence |
|---|---|
| **Consolidate the project UI** (was P1) | `ContextPanel.tsx:24` — `type Tab = 'arquivos' \| 'git' \| 'dados' \| 'recursos'`; `EditProjectModal.tsx:122` — `KnowledgeSection` moved to the project configuration; `Conversation.tsx:519` — `AppletGalleryOverlay` as a launcher. Both specs (`feature-aba-recursos.md`, `feature-conhecimento-config-projeto.md`) are fulfilled. |
| **F8 Phase 1** (was P1) | `main/promptInjectionGuard.ts` + `promptInjectionGuard.test.ts`; `realBackend.ts:655` `preflightAttachments`; block/warning with `AuditEvent` (`realBackend.ts:690,698`); `promptInjectionMode` in settings with default `block_high` and mandatory in `local_strict`; UI control in `Panels.tsx:1500`. |
| **F1 Phases 1–3** (was P1) | `Persona` contract with `secrecy_ceiling`, `enabled_skill_ids`/`enabled_tool_ids` and `origin: 'system'` personas (`contracts/src/index.ts:938`); `AssistantsPanel.tsx` (711 lines); full CRUD in `PleiadesClient`. |
| **F2 Phases 1+2** (was P1) | `PromptTemplate` + `TemplateForm.tsx` + `PromptsPanel.tsx`; `markTemplateUsed`, "Save as template" from the conversation, JSON export/import. |
| **F9 Phase 1** (was P2) | `PERSONA_EXPORT_FORMAT`, `serializePersonas`/`parsePersonasExport` (`contracts/src/index.ts:978`) with tests; export/import buttons in `AssistantsPanel.tsx:68,75`; `importPersonas` in the client. |
| **F6 Phases 0 and 1** (audit requested in P2) | `Routine`/`BatchRun`/`BatchSchedule` in the contracts; one-off scheduling and recovery in `realBackend.ts:1080-1102`; `startBatchRun`/`stopBatchRun`/`resumeBatchRun` in the client. |
| **Pi structured events/RPC** (was P0) | `piHarness.ts:529` — `pi --print --mode json --session-dir <dir>`, with line-by-line parsing and translation in `packages/harness-adapter`. The README still marks this as "⏳ Phase 3". |
| **Pi configuration directory variable** (was P0) | `PI_CODING_AGENT_DIR`, used in the isolated spawn (`piUpdater.ts:105`, `piHarness.ts:624`). |
| **Git — write/commit foundation** (was P2) | `project-store/src/git.ts:141` `commit()`, `initRepo`, `changedFiles`, `hasChanges`; exposed as `gitInit`/`gitCommit` in `PleiadesClient`. |
| **F3 Phase 1 — OKF wiki consumption** (was P2) | `KnowledgeBundle` + `buildOkfNavigationInstructions` in the contracts; `registerKnowledgeBundle` in `realBackend.ts:2055`; tools `obsidian_buscar_notas`, `obsidian_ler_nota`, `obsidian_links_pendentes` and `validar_wiki_okf` in `docs/examples/tools/`. |
| **F12 Phase 0** (was P2) | Read-only Obsidian spike, recorded in §14A of the spec. |
| **F15 Phase 0** (was P2) | `docs/examples/applets/neuron_skills/` — two-sided package (tool `neuron_sync` in `.eml` mode + applet). |

## Outside the active inventory

- F5 (transition summary), F11 (paste image) and `pdf_transformar` are implemented and
  have no mandatory pending phase. Added to them, delivered after the previous review: the
  method annex generator (`project-store/src/method-annex.ts`), the rendering of
  math formulas and the file browser applet.
- The Markdown files in `pleiades-harness/docs/examples/` are examples/domain content; they
  were not interpreted as product specifications, except when an active spec
  references them as a deliverable.
- `ROADMAP.md` describes the broad historical vision; actionable items were represented
  above by the most recent specifications, avoiding duplication.

## Documentation debt — corrected on 2026-07-25

None of these changed the code; all of them made the repository lie about itself. The
status headers were rewritten to reflect the audited state:

- `feature-f8-prompt-injection.md` — from "approved for later implementation" to
  **Phase 1 implemented and enabled by default**.
- `feature-f1-personas.md` — from "ready for implementation" to **Phases 1–3
  implemented**.
- `feature-f2-biblioteca-de-prompts.md` — from "ready for implementation" to **Phases 1+2
  implemented; Phases 3 and 4 pending**.
- `feature-aba-recursos.md` and `feature-conhecimento-config-projeto.md` — from "ready for
  implementation" to **implemented**.
- `pleiades-harness/README.md` — Pi RPC no longer appears as "⏳ Phase 3".
- `docs/desktop-harness-requirements-v3b.md` — from draft to **canonical**; v1/v2/v3
  marked as historical; `desktop-harness-runtime-decision.md` from "for decision" to
  **decided (Option B)**.
- `docs/embedded-pi-spec.md` — outdated duplicate converted into a redirect to the
  canonical copy in `pleiades-harness/docs/`.
