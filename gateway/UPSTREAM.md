# Upstream record

This directory is a fork of [LiteLLM](https://github.com/BerriAI/litellm) (MIT License, Berri AI), imported by copying the upstream tree. The Python package keeps the internal name `litellm` so upstream updates stay possible.

## Imports

| Date | Upstream tag | Upstream commit | Notes |
| --- | --- | --- | --- |
| 2026-12-10 | `v1.113.2` | `ef776b97d4c4ceca1b03216800cffe9f94bb18a3` | Initial import of the upstream tree into `gateway/`. Latest stable release at the time; `v1.113.1` was superseded. |

## Removed paths

| Path (relative to `gateway/`) | Reason |
| --- | --- |
| `litellm/enterprise/` | Licensed under the commercial "BerriAI Enterprise" license, not MIT. Must never be present in this repository. |
| `litellm/proxy/enterprise` | Symbolic link to `../enterprise`, which no longer exists. |

## Changes to upstream files

| File | Change | Reason |
| --- | --- | --- |
| `pyproject.toml` | Removed the `litellm-enterprise` dependency, its `[tool.uv.sources]` entry, and `litellm/enterprise` from `[tool.uv.workspace].members`. | The enterprise code is not part of the fork. The imports in the proxy are optional (inside `try`). |

## Container image

The image `pleiades-gateway:1.0.0` is built by `deploy/Dockerfile.gateway` (build context: the repository root). The upstream Dockerfile (`litellm/deploy/docker/Dockerfile`) is not used and stays untouched. Decisions:

| Topic | Decision | Reason |
| --- | --- | --- |
| Base images | Runtime: `dhi.io/python:3.13` (no shell, non-root `65532`). Build: `dhi.io/python:3.13-dev`. Panel: `node` (Docker Official Image). Rust toolchain: `rust` (Docker Official Image). All pinned by digest. | Only Docker Official Images and Docker Hardened Images are allowed. The upstream Wolfi/Chainguard base is not. Python 3.13 is the version the upstream image and `uv.lock` are tested with. |
| Python dependencies | `uv sync --frozen` from `gateway/uv.lock`, extras `proxy` and `extra_proxy` only. | Reproducible and hash-checked. The other extras (`proxy-runtime`, `saml`, `semantic-router`, `bedrock-realtime`) and the `admin-mcp` group are not needed by Pleiades. |
| `uv.lock` | Regenerated with `uv 0.11.23` after `litellm-enterprise` left the workspace (`uv lock` removed only that package and re-pinned markers). | The old lock listed `litellm-enterprise` as a workspace member that no longer exists, so `uv sync --frozen` could not run. |
| Rust extension | Built from source in the image: `uv sync` runs `maturin` (`gateway/.github/packaging/build_backend.py`) with `MATURIN_PEP517_ARGS=--locked`, so `litellm/rust/Cargo.lock` is authoritative. The toolchain (`1.98.0`, as in `rust-toolchain.toml`) is copied from the official `rust` image. `RUSTUP_TOOLCHAIN` overrides the toolchain file so rustfmt and clippy are not downloaded. | The `litellm` project itself is a maturin package, and the native module `litellm.rust_bridge._native` serves several routes. |
| Rust HTTP forwarder | `litellm-proxy` (the optional Rust `litellm-gateway` binary) is not installed. | Pleiades serves its own listeners (`server/app.py`). |
| Prisma | `prisma generate` runs in the build stage with Node.js copied from the official `node` image. The Prisma CLI and engines are stored in `/opt/prisma` and only the `node` binary in `/opt/node/bin` of the runtime image (npm is not shipped, since task 19.1). Migrations run at start (`server/boot.py`, the same call as `litellm/runtime/migrations/run.py`). | Prisma needs Node.js at runtime to run `migrate deploy`. The DHI runtime image has none. |
| Admin panel | Built from `litellm/ui/litellm-dashboard/` with `npm ci` and `npm run build` in the official `node` image, replacing the committed bundle in `litellm/proxy/_experimental/out/`. | The bundle must match the source in this repository. |
| Build cache layout | `gateway/` is copied without `litellm/ui`, `litellm/vscode-extension` and the committed `litellm/proxy/_experimental/out` (`COPY --exclude`, Dockerfile syntax 1.19). The wheel and the Rust extension are built from that, and the compiled panel is copied into the installed `site-packages/litellm/proxy/_experimental/out` afterwards, where the brand and egress scans run. | A panel change rebuilds only the panel and the layers after it, not `uv sync` and the Rust compile (about 24 min). |
| `polars` | `polars` and `polars-runtime-32` are uninstalled in the build stage (`uv pip uninstall`), `uv.lock` and `pyproject.toml` stay as upstream. | Only the optional cost export integrations (`cloudzero`, `focus`, `ternary`, `vantage`, `mavvrik`) import it, lazily. None is configured by Pleiades, and `litellm.proxy.proxy_server` imports without it (checked in the build). Enabling one of them needs polars installed again. 172 MB. |
| Image trimming | Query engines and caches for musl and OpenSSL 1.1 are deleted from `/opt/prisma`, third-party `tests` directories (not `litellm`) and `*.pyi` files are deleted from the venv. `__pycache__` stays. | The runtime is Debian with OpenSSL 3. The runtime file system is read-only with `PYTHONDONTWRITEBYTECODE=1`, so removing the bytecode would only slow the start. |
| Runtime binaries | `/usr/bin/env` and `/usr/bin/cat` are copied from the build stage into the runtime image. | The Prisma CLI uses the `#!/usr/bin/env node` interpreter line and the Prisma Python client starts the engine through `cat`. The DHI runtime has neither. |
| `pyproject.toml` | Added `authlib>=1.9.11,<2.0` to the `proxy` extra (and `uv.lock` re-locked with `uv 0.11.23`, which only added `authlib` and `joserfc`). | The Pleiades panel sign-in (`server/auth/sso.py`) uses it. |
| `litellm/proxy/discovery_endpoints/ui_discovery_endpoints.py` | `/.well-known/litellm-ui-config` reports SSO as configured and redirects the login page to SSO automatically when `PLEIADES_SSO_ISSUER` is set. | The dashboard then sends the browser to `/sso/key/generate`, which the Pleiades server redirects to `/pleiades/sso/login`. The upstream SSO of the panel (Enterprise) is not used. |
| Not copied | `docker-entrypoint.sh` (needs `sh`), nginx, PgBouncer, the custom OpenSSL build for Prisma and `litellm-admin-agent`. | Not needed. The runtime image has no shell, and Debian's OpenSSL 3 serves the Prisma engine. |

## Panel identity (task 16.1)

The panel is the upstream Next.js dashboard (`litellm/ui/litellm-dashboard/`). The identity is concentrated in new files and in one block at the end of `globals.css`; the other edits are small. The upstream name and logo stay only in the About screen and in `public/licenses/NOTICE.txt` (credit and MIT text). `scripts/scan-panel-brand.py` fails when they appear anywhere else in the served files; it runs in `tests/unit/test_panel_brand.py` and as a step of `deploy/Dockerfile.gateway`, which fails the image build.

After each upstream update:

1. Run `python scripts/rebrand-panel.py` (rewrites the product name in `src/i18n/locales/*.json`; idempotent).
2. Run `python scripts/scan-panel-brand.py` on a build (`npm run build` in the dashboard directory) and fix what it reports, usually a new logo file or a hard-coded text.
3. Re-check the files listed below.

New files (no upstream counterpart), all under `litellm/ui/litellm-dashboard/` unless noted:

| File | Purpose |
| --- | --- |
| `public/assets/pleiades/*.svg` | Copies of `docs/brand/assets` (logos, symbols, favicons). `tests/unit/test_panel_brand.py` checks they are identical. |
| `src/app/fonts/*.woff2`, `src/app/fonts/LICENSES.md` | Copies of `docs/brand/assets/fonts` (OFL-1.1), loaded with `next/font/local`. |
| `src/app/fonts.ts` | The three Pleiades font families. |
| `src/lib/pleiadesBrand.ts` | Panel version and the logo paths. |
| `src/app/(dashboard)/about/page.tsx` | The "About" screen. It reads the credit from `public/licenses/NOTICE.txt`. |
| `public/licenses/NOTICE.txt` | Credit to the upstream project and its MIT license text. |

Changes to upstream files:

| File | Change | Reason |
| --- | --- | --- |
| `src/app/layout.tsx` | Title, description and favicon (SVG, dark and light) of Pleiades; `next/font/google` replaced by the local fonts; starts in dark mode. | Pleiades branding and language. |
| `src/app/globals.css` | One block appended at the end: brand colors for `:root` and `.dark`, font variables, `h1`/`h2` in Fraunces. | Overrides the upstream values by order. |
| `src/app/favicon.ico` | Deleted. | It was the upstream favicon. |
| `src/components/publicModelHub/fonts.ts` | `next/font/google` replaced by `next/font/local` with the brand fonts. | Pleiades branding and language. |
| `src/components/publicModelHub/CatalogNavbar.tsx`, `images/litellm-primary-blue.svg` | Pleiades logos instead of the upstream one; the image is deleted. | Pleiades branding and language. |
| `src/components/shared/SidebarBrand.tsx` | Logos from `public/assets/pleiades` instead of `/get_image`; Pleiades version; the badge no longer links to the upstream release notes. | Pleiades branding and language. |
| `src/components/navbar.tsx` | Same logos and version; the badge links to the About screen; documentation, blog and community links removed. | The blog and the community buttons call the upstream services. |
| `src/components/DashboardHeader.tsx` | The Slack, Discord and GitHub community links are removed. | They point to the upstream project. |
| `src/app/login/LoginPage.tsx` | Pleiades logos. | Pleiades branding and language. |
| `src/i18n/untranslated/productNames.ts` | Product names are Pleiades. | Pleiades branding and language. |
| `src/i18n/locales/en.json`, `pt-BR.json` | Product name rewritten by `scripts/rebrand-panel.py`; `about.*`, `shell.nav.items.about` and `shell.pageDescriptions.about` added to `en.json`. | Pleiades branding and language. |
| `src/components/LeftNav.tsx`, `src/app/(dashboard)/layout.tsx`, `src/components/page_metadata.ts` | Menu item, page layout and description of the About screen. | Pleiades branding and language. |
| `src/lib/logoTreatments.ts`, `src/components/provider_info_helpers.tsx`, `src/app/(dashboard)/guardrails/_components/guardrail_info_helpers.tsx`, `src/app/(dashboard)/usage/_components/components/overview/agentCatalog.ts` | The upstream monogram imports point to the Pleiades symbol. | Pleiades branding and language. |
| `public/assets/logos/litellm*.{png,jpg,svg}` | Deleted. | Upstream logos. |
| `src/app/(dashboard)/guardrails/_components/guardrail_garden_data.ts`, `guardrail_info_helpers.tsx`, `src/app/(dashboard)/guardrails-monitor/_components/GuardrailsOverview.tsx`, `src/components/AIHub/modelUsageExample.ts`, `claude_code_plugins/skillInstall.ts`, `GuardrailsMonitor/usageUnits.ts`, `liteadmin/agent.ts`, `shared/CreatedKeyDisplay.tsx`, `vector_store_providers.tsx`, `src/i18n/untranslated/modelText.ts` | Hard-coded product name in texts and labels replaced. | Pleiades branding and language. |
| `litellm/types/proxy/guardrails/guardrail_hooks/litellm_content_filter.py` | `ui_friendly_name` is "Pleiades Content Filter" (the dashboard matches the same text). | The label is shown in the panel. |
| `litellm/proxy/logo.png`, `logo_dark.png`, `logo_monogram.png`, `logo_monogram_dark.png` | Deleted. | Upstream logos served by `/get_image`. |
| `litellm/proxy/proxy_server.py` | `/get_image` answers 404 when no custom logo is configured (it returned the deleted `logo.png`). | The panel serves its own logos from `/ui/assets/pleiades`. |
| `litellm/proxy/public_endpoints/provider_create_fields.json` | Product name rewritten by `scripts/rebrand-panel.py` ("Pleiades Gateway" provider label). | The panel shows these texts. |
| `src/components/Navbar/NotificationsBell/NotificationsBell.tsx` | The upgrade notice from the upstream release feed is not shown; the current version is the Pleiades one. | The upstream release number is not a Pleiades release. |
| Tests next to the files above (`navbar`, `LeftNav`, `NotificationsBell`, `CreatedKeyDisplay`, `provider_info_helpers`, `ModelHubTable`, guardrail and `SearchSelect` tests, and others) | Expected texts and logo paths follow the new identity. | Keep the existing test suite green. |

The Pleiades title and description of the OpenAPI documentation are set outside the upstream files, in `server/branding.py`. The bundle committed at `litellm/proxy/_experimental/out/` is the upstream build and is still branded as the upstream; the image build replaces it (`deploy/Dockerfile.gateway`), so it is never served.

## Panel languages and theme (spec language-theme-standardization)

This supersedes the language rules of "Panel languages (task 16.2)" above. The Panel offers four languages, `en-US`, `pt-BR`, `es-ES` and `zh-CN`, with `en-US` as the fallback. The first language comes from the browser list, and a choice is stored in `localStorage` (`pleiades_language`) only when it differs from the browser language. The light and dark switch follows the system and stores `theme` with the same rule. `es-ES.json` and `zh-CN.json` are machine translations (see `docs/translation-review.md`).

| File | Change | Why |
|---|---|---|
| `src/i18n/resolve.ts`, `resolve.test.ts` | New. Pure resolvers for language and theme. | Rules of Requirements 2, 3 and 6. |
| `src/i18n/languages.ts`, `defaultLanguage.ts`, `I18nProvider.tsx`, `i18n.ts`, `displayDate.ts` | Registry of four languages, language controller, `useLanguage`, `en-US` as the fallback and bundled language, English dates in `en-US`. | Four languages. |
| `src/i18n/locales/es-ES.json`, `zh-CN.json`, `pt-BR.json` | New and completed files. | Every language holds every key of `en.json`. |
| `src/i18n/locales/parity.test.ts`, `pleiades.test.ts`, `pleiadesCompleteness.test.ts`, `pt-BR.test.ts` | Parity, extra-locale scan and Error_Code texts in the four languages. | Requirement 9. |
| `src/components/common/LanguageBadge.tsx`, `LanguageSelector.tsx`, `ThemeSwitch.tsx` and tests | New. | Header controls. |
| `src/components/DashboardHeader.tsx`, `SidebarAccountMenu/LanguageField.tsx` | Mount the switch and selector; the account menu field uses the same controller. | One language store. |
| `src/theme/ThemeProvider.tsx`, `themeScript.ts`, `src/app/layout.tsx` | Provider on top of `next-themes`, inline pre-paint script, `<html lang="en-US">`. | No flash, store only a difference. |
| `src/lib/pleiades/modelLabel.ts` and the Auto, Quotas, Catalog and Measurements screens | The model `auto` reads "Auto". | Requirement 7. |
| `public/flags/*.svg` | Four hand-drawn flags. | Flags are images, not emoji. |

## Panel languages (task 16.2)

The dashboard already ships an i18next provider (`src/i18n/`). Pleiades makes Brazilian Portuguese (`pt-BR`) the default and English the second language. The choice is stored in `localStorage` (`pleiades_language`) only when the administrator picks a language in the account menu. Texts without a Portuguese translation fall back to English. The Panel has two Locale_Files only, `en.json` and `pt-BR.json`. The upstream Chinese locale (`zh-CN.json`), its test and every Chinese case of the Panel tests were deleted (spec `worker-model-push-and-panel`, task 32), and the tests of other languages (`de`, `ja`, `fr`, `en-GB`, `es`) now use `pt-BR`.

New files, under `litellm/ui/litellm-dashboard/`:

| File | Purpose |
| --- | --- |
| `src/i18n/locales/pt-BR.json` | Portuguese texts: navigation, account menu, sign-in, home, About, Documentation, common dialogs and toasts. |
| `src/i18n/locales/pt-BR.test.ts` | Keys and placeholders follow `en.json`, the default and the fallback, and the screens an administrator sees first are translated. |
| `src/app/(dashboard)/documentation/page.tsx` | Local Documentation screen (`/ui/documentation`): where the documents of the installation are, and how to help with translations. |

Changes to upstream files:

| File | Change | Reason |
| --- | --- | --- |
| `src/i18n/defaultLanguage.ts` | `DEFAULT_LANGUAGE` is `pt-BR`; new `FALLBACK_LANGUAGE` (`en`). | Pleiades branding and language. |
| `src/i18n/languages.ts` | Registry offers `pt-BR` and `en`; storage key `pleiades_language`; English always available as the fallback. | Pleiades branding and language. |
| `src/i18n/I18nProvider.tsx`, `src/i18n/formats.ts` | English is the language loaded before the stored or default one resolves, and the formatter fallback. | `en.json` is the bundled resource. |
| `src/app/layout.tsx` | `<html lang="pt-BR">`. | Matches the default language before the provider runs. |
| `src/components/SidebarAccountMenu/LanguageField.tsx` | The "Help translate" link opens the local Documentation screen; the English name is shown next to every language except English. | No link to the upstream repository. |
| `src/i18n/locales/en.json` | `documentation.*`, `shell.nav.items.documentation`, `shell.pageDescriptions.documentation`. | Documentation screen. |
| `src/components/LeftNav.tsx`, `src/components/page_metadata.ts`, `src/app/(dashboard)/layout.tsx` | Documentation menu item and page; Telemetry item, page and banner removed. | See "Outbound connections" below. |
| Tests: `src/i18n/languages.test.ts`, `I18nProvider.test.tsx`, `src/components/SidebarAccountMenu/LanguageField.test.tsx` (the selector lists exactly English and Portuguese) | Follow the new default and registry. | Keep the suite green. |

## Outbound connections (task 16.2)

Pleiades opens no connection to the internet unless the administrator configures it. The findings and the switches are in `docs/architecture.md`. In short, the proxy fetches the price map and other catalogs from the upstream repository, reads the upstream blog and release feed, checks passwords against a breach API, downloads tokenizers and can send telemetry. `server/egress.py` (called by `server/boot.py`) sets the upstream offline and telemetry switches before the gateway is imported, keeping any value the administrator sets. No upstream Python file is changed for this.

In the panel:

| File | Change | Reason |
| --- | --- | --- |
| `src/app/(dashboard)/telemetry/`, `src/app/(dashboard)/hooks/telemetry/` | Deleted (Telemetry page, its hook and the environment banner). | Telemetry is vetoed and has nothing to configure. |
| `src/app/(dashboard)/home/_components/HomePage.tsx`, `UpdatesFeed.tsx` | The "What's new" card and the update feed are removed; `UpdatesFeed.tsx` is deleted. | They showed and linked the upstream blog. |
| `src/components/Navbar/DashboardResources.tsx` | Only a link to the local Documentation screen; the upstream posts, release notes, blog and community links are removed. | Upstream services. |
| `src/components/Navbar/BlogDropdown/`, `src/components/Navbar/CommunityEngagementButtons/` | Deleted. | Upstream blog and community. |
| Every file under `src/` with a link to the upstream documentation, website, model catalog, repositories, community chat, scheduling or forms (about 100 files, including `en.json`), and `litellm/proxy/public_endpoints/provider_create_fields.json` | The URL is rewritten to `/ui/documentation` by `scripts/localize-panel-links.py`. Tests that asserted the old URLs follow. | No external documentation links. |
| `src/lib/decisionModels.ts`, `src/components/GuardrailsMonitor/usageUnits.ts` | Fragment and query suffixes of the rewritten links adjusted. | They were appended to the upstream URLs. |
| `src/components/DashboardHeader.integration.test.tsx`, `src/app/(dashboard)/home/_components/HomePage.integration.test.tsx` | Assert that no upstream post, blog or community link is shown or requested. | Regression tests. |

After each upstream update, run `python scripts/localize-panel-links.py` and `python scripts/scan-panel-egress.py` on a build. The scan also runs in `tests/unit/test_panel_egress.py` and as a step of `deploy/Dockerfile.gateway`.

## Pleiades screens (task 16.3)

The panel has a "PLEIADES" menu group with seven pages: cluster, workers, model catalog, quotas, Auto choices, IP allowlist and audit log (the measurements, allocations and worker codes menus were absorbed by the workers page, see the section "Cluster, Workers and Worker detail pages" below). They read and write the `/pleiades/admin/*` routes of `server/` on the admin port, with the session token of the panel. No upstream route or premium check is involved.

New files, under `litellm/ui/litellm-dashboard/`:

| File | Purpose |
| --- | --- |
| `src/app/(dashboard)/pleiades-*/page.tsx` | One route per screen (`/ui/pleiades-cluster`, `/ui/pleiades-models` and so on). |
| `src/components/pleiades/*.tsx` | The screens and their shared parts (`PleiadesShared.tsx`), with integration tests for the IP allowlist confirmation and the refused allocation. |
| `src/components/PleiadesNav.tsx` | The Pleiades menu group, and the customer portal group moved out of `LeftNav.tsx`. |
| `src/lib/http/pleiadesFetch.ts` | JSON requests to the Pleiades routes with the session token, keeping the error code and details of the flat error body. |
| `src/lib/pleiades/api.ts`, `types.ts`, `logic.ts`, `logic.test.ts` | Query hooks, response types and the logic the screens use (VRAM sums, benchmark comparison, audit filters). |
| `src/i18n/locales/pleiades.test.ts` | Every `pleiades.*` text exists in English and in Portuguese, and every key the screens use exists. |

Changes to upstream files:

| File | Change | Reason |
| --- | --- | --- |
| `src/components/LeftNav.tsx` | Adds the Pleiades group; `customerPortalGroups` now comes from `PleiadesNav.tsx`. | New screens, and the file was over the 800-line ESLint limit. |
| `src/components/page_metadata.ts`, `src/app/(dashboard)/legacyPageRoutes.ts` | Entries for the new pages (and for About and Documentation, which were missing). | The sync tests require one per sidebar page. |
| `src/i18n/locales/en.json`, `pt-BR.json` | `pleiades.*` texts. | Pleiades branding and language. |
| Tests that expected the upstream product name or documentation URL (`advanced_settings`, `PremiumLoggingSettings`, `DeploymentWarningContent`, `DeploymentHealth`, `SidebarAccountMenu`, `OrganizationsPanel`, `ProjectsPage`, `AddModelForm`, `AddModelPanel`, `CredentialModal`, `LogDetailContent`, `VectorStoreForm`, `logoTreatments`) | Expected texts follow the identity of task 16.1 and the local documentation links of task 16.2. The case for the deleted upstream monogram is removed. | Keep the suite green. |

## Cluster, Workers and Worker detail pages (spec worker-model-push-and-panel)

The Cluster page (`pleiades-cluster`) answers whether the fleet is healthy. The Workers page (`pleiades-fleet`) lists the workers and, with the query parameter `worker=<id>`, shows one worker (header, and the tabs Models, Measurements, Activity and Settings). The menus Cluster, Measurements, Allocations and Worker codes were replaced by these two pages. The keys `pleiades-workers`, `pleiades-allocations` and `pleiades-benchmarks` are removed with no redirect, and `pleiades-workers` had no page at all.

New files, under `litellm/ui/litellm-dashboard/` (no upstream counterpart):

| File | Purpose |
| --- | --- |
| `src/app/(dashboard)/pleiades-fleet/page.tsx` | Route of the Workers page. |
| `src/components/pleiades/ClusterScreen.tsx`, `ClusterCards.tsx`, `ClusterCharts.tsx` | Summary cards, alerts, four `recharts` charts and the collapsible topology and jobs. |
| `src/components/pleiades/WorkersScreen.tsx`, `AddWorkerDialog.tsx`, `InstallWorkerCard.tsx`, `workerListSelectors.ts` | Worker list with search, filters and sort kept in the URL, quick actions, and the add worker dialog. |
| `src/components/pleiades/FleetScreen.tsx` | Chooses the list or the detail from the `worker` query parameter. |
| `src/components/pleiades/WorkerDetailScreen.tsx`, `WorkerModelsTab.tsx`, `WorkerMeasurementsTab.tsx`, `WorkerActivityTab.tsx`, `WorkerSettingsTab.tsx` | The Worker detail header and its four tabs, including the Admin allocation, model removal, pause and worker removal. |
| `src/components/pleiades/AddModelPanel.tsx`, `PushBanner.tsx` | Model picker, fit preview, override confirmation, progress and cancel of a model push. |
| `src/components/pleiades/MeasurementTables.tsx`, `WorkerParts.tsx`, `FitStatusBadge.tsx`, `workerModelsJoin.ts` | Shared parts of the pages. |
| `src/components/pleiades/PauseIndicator.tsx` | The icon, the text and the counting-down remaining time of a paused worker, in the list row, the detail header and the Settings tab. |
| `src/components/pleiades/WorkerErrorNote.tsx`, `workerErrorMessage.ts` | Show every Error_Code of the Gateway through `pleiades.errors.<code>`, with a generic localized text for an unknown code. |
| `src/lib/pleiades/workerDetailLogic.ts` | Pure functions: model reference check, suggestions, allocation draft, measurement summary, route paths. |
| `src/components/pleiades/*.test.ts(x)`, `src/components/PleiadesNav.test.ts`, `src/lib/pleiades/workerDetailLogic.test.ts` | Unit and integration tests of the pages and of the navigation. |
| `src/i18n/locales/pleiadesCompleteness.test.ts` | Key, placeholder and plural parity between English and Portuguese, and the Error_Code texts. |
| `tests/unit/test_panel_error_keys.py` (repository root) | Every Error_Code of `server/admin/error_codes.py` has a text in both Locale_Files. |
| `src/components/pleiades/pleiadesConformance.test.ts` | No color literal and no foreign letter in the remaining new files, and the contrast of every Theme_Token the components use, in both themes. |
| `src/components/pleiades/PleiadesThemes.integration.test.tsx` | The Workers, Worker detail, Add model and Cluster screens show each Update_State, Fit_Status, severity and pause as text, in both themes. |
| `src/components/pleiades/WorkerParts.tsx` | The `disabled` Update_State has an icon and a text. |

Changes to upstream files:

| File | Change | Reason |
| --- | --- | --- |
| `src/components/PleiadesNav.tsx` | The menu entries Measurements, Allocations and Worker codes are removed and `pleiades-fleet` is added. | Two pages replace five menus. |
| `src/components/page_metadata.ts`, `src/app/(dashboard)/legacyPageRoutes.ts` | The entries of `pleiades-workers`, `pleiades-allocations` and `pleiades-benchmarks` are deleted, and `pleiades-fleet` is added. | Removed keys, with no redirect. |
| `src/components/pleiades/ModelsScreen.tsx` | Each Catalog row links to the workers where the model is installed and where it fits, and shows a measurement summary. | The measurements menu is gone. |
| `src/lib/pleiades/api.ts`, `types.ts`, `logic.ts` | Hooks, types and helpers of the Worker detail and the overview. | New pages. |
| `src/i18n/locales/en.json`, `pt-BR.json` | `pleiades.detail.*`, `pleiades.errors.*`, `pleiades.opState.*` and the other texts of the pages; the keys of the removed menus are deleted. | New pages. |
| `src/components/pleiades/fleetTheme.test.ts` | Also scans the new files for color literals and checks the contrast of the tokens they use. | Light and dark theme. |
| Deleted: `AllocationsScreen.tsx`, `BenchmarksScreen.tsx` and their pages `src/app/(dashboard)/pleiades-allocations`, `pleiades-benchmarks`, with the test of the allocations screen. | Absorbed by the Worker detail and the Catalog rows. | Two pages replace five menus. |

## Quality gates (task 19.1)

The gates and their results are in `docs/security.md` and `docs/operations.md`.

| File | Change | Reason |
| --- | --- | --- |
| `uv.lock` | `filelock` 4.2.4 to 4.4.1 (`uv lock --upgrade-package filelock`). | Medium vulnerabilities fixed in 4.3.0. |
| `litellm/ui/litellm-dashboard/package.json`, `package-lock.json` | Overrides `ws` 8.23.1, `minimatch` 11.0.10 and `cross-spawn` 7.1.2. | `npm audit` found fixes for one critical and two high vulnerabilities. The versions are the newest older than the 3-day `min-release-age` of `.npmrc`. |
| `litellm/ui/litellm-dashboard/tests/defaultLocale.ts` (new), `tests/setupTests.ts`, `tests/setup.unit.ts`, `vitest.config.ts` | The tests format numbers and dates in `en-US` and run in UTC, and `next/font/local` is replaced by a stub. | The upstream tests assume English and UTC, and Node takes its locale from the operating system. The Pleiades fonts (task 16.1) load through `next/font/local`, which only works inside Next.js. |
| Tests that expected the upstream product name (`cache_control_settings`, `conditional_public_model_name`, `litellm_model_name`, `MoyaiConnected`, `MCPPermissionManagement`, `mcp_connect`, `mcp_server_edit`, `TruePassthroughWarning`, `UsagePageView`, `EntityUsage`, `add_pass_through`, `model_info_view`, `pass_through_info`, `chat/layout`, `PublicAiHub`, `add_agent_form`, `agent_info`, `PromptCachingRequestsTable`, `CreateMCPServer`, `CreateMCPServer.permissions`, `add_plugin_form`, `ClaudeCodePluginsPanel`) | Expected texts follow the identity of task 16.1. | Keep the suite green. |
| `src/app/layout.integration.test.tsx`, `src/app/chat/layout.integration.test.tsx`, `GuardrailsOverview.test.tsx`, `GuardrailUsageBreakdown.test.tsx` | The dark theme is the default with no system theme (task 16.1), the bundled logo is the Pleiades logo, and the pricing link is local (task 16.2), so its URL is resolved against a base. | Behavior changed on purpose by earlier tasks. |
## Notes

- The dashboard lives at `litellm/ui/litellm-dashboard/` (not `ui/` at the root).
- `uv.lock` still references `litellm-enterprise`; regenerate it when the gateway dependencies are next locked.
- Other `pyproject.toml` exclude lists still mention `litellm/enterprise`. They are harmless and kept to minimize the diff.
- Upstream symbolic links are stored as links in Git. On Windows without symlink support they check out as plain files (for example `litellm/scripts/trace_codegen/templates/pydantic_v2/types.jinja2`).
