# Upstream record

This directory is a fork of [LiteLLM](https://github.com/BerriAI/litellm) (MIT License, Berri AI), imported with `git subtree`. The Python package keeps the internal name `litellm` so upstream updates stay possible.

## Imports

| Date | Upstream tag | Upstream commit | Notes |
| --- | --- | --- | --- |
| 2026-12-10 | `v1.113.2` | `ef776b97d4c4ceca1b03216800cffe9f94bb18a3` | Initial import (`git subtree add --prefix=gateway --squash`). Latest stable release at the time; `v1.113.1` was superseded. |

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
| Prisma | `prisma generate` runs in the build stage with Node.js copied from the official `node` image. The Prisma CLI and engines are stored in `/opt/prisma` and Node.js in `/opt/node` of the runtime image. Migrations run at start (`server/boot.py`, the same call as `litellm/runtime/migrations/run.py`). | Prisma needs Node.js at runtime to run `migrate deploy`. The DHI runtime image has none. |
| Admin panel | Built from `litellm/ui/litellm-dashboard/` with `npm ci` and `npm run build` in the official `node` image, replacing the committed bundle in `litellm/proxy/_experimental/out/`. | The bundle must match the source in this repository. |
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
| `src/app/layout.tsx` | Title, description and favicon (SVG, dark and light) of Pleiades; `next/font/google` replaced by the local fonts; starts in dark mode. | Requirements 4.2 and 4.4. |
| `src/app/globals.css` | One block appended at the end: brand colors for `:root` and `.dark`, font variables, `h1`/`h2` in Fraunces. | Requirement 4.1. Overrides the upstream values by order. |
| `src/app/favicon.ico` | Deleted. | It was the upstream favicon. |
| `src/components/publicModelHub/fonts.ts` | `next/font/google` replaced by `next/font/local` with the brand fonts. | Requirement 4.4. |
| `src/components/publicModelHub/CatalogNavbar.tsx`, `images/litellm-primary-blue.svg` | Pleiades logos instead of the upstream one; the image is deleted. | Requirement 4.1. |
| `src/components/shared/SidebarBrand.tsx` | Logos from `public/assets/pleiades` instead of `/get_image`; Pleiades version; the badge no longer links to the upstream release notes. | Requirement 4.1. |
| `src/components/navbar.tsx` | Same logos and version; the badge links to the About screen; documentation, blog and community links removed. | Requirement 4.1. The blog and the community buttons call the upstream services. |
| `src/components/DashboardHeader.tsx` | The Slack, Discord and GitHub community links are removed. | They point to the upstream project. |
| `src/app/login/LoginPage.tsx` | Pleiades logos. | Requirement 4.1. |
| `src/i18n/untranslated/productNames.ts` | Product names are Pleiades. | Requirement 4.1. |
| `src/i18n/locales/en.json`, `zh-CN.json` | Product name rewritten by `scripts/rebrand-panel.py`; `about.*`, `shell.nav.items.about` and `shell.pageDescriptions.about` added to `en.json`. | Requirement 4.1. |
| `src/components/LeftNav.tsx`, `src/app/(dashboard)/layout.tsx`, `src/components/page_metadata.ts` | Menu item, page layout and description of the About screen. | Requirement 4.5. |
| `src/lib/logoTreatments.ts`, `src/components/provider_info_helpers.tsx`, `src/app/(dashboard)/guardrails/_components/guardrail_info_helpers.tsx`, `src/app/(dashboard)/usage/_components/components/overview/agentCatalog.ts` | The upstream monogram imports point to the Pleiades symbol. | Requirement 4.1. |
| `public/assets/logos/litellm*.{png,jpg,svg}` | Deleted. | Upstream logos. |
| `src/app/(dashboard)/guardrails/_components/guardrail_garden_data.ts`, `guardrail_info_helpers.tsx`, `src/app/(dashboard)/guardrails-monitor/_components/GuardrailsOverview.tsx`, `src/components/AIHub/modelUsageExample.ts`, `claude_code_plugins/skillInstall.ts`, `GuardrailsMonitor/usageUnits.ts`, `liteadmin/agent.ts`, `shared/CreatedKeyDisplay.tsx`, `vector_store_providers.tsx`, `src/i18n/untranslated/modelText.ts` | Hard-coded product name in texts and labels replaced. | Requirement 4.1. |
| `litellm/types/proxy/guardrails/guardrail_hooks/litellm_content_filter.py` | `ui_friendly_name` is "Pleiades Content Filter" (the dashboard matches the same text). | The label is shown in the panel. |
| `litellm/proxy/logo.png`, `logo_dark.png`, `logo_monogram.png`, `logo_monogram_dark.png` | Deleted. | Upstream logos served by `/get_image`. |
| `litellm/proxy/proxy_server.py` | `/get_image` answers 404 when no custom logo is configured (it returned the deleted `logo.png`). | The panel serves its own logos from `/ui/assets/pleiades`. |
| `litellm/proxy/public_endpoints/provider_create_fields.json` | Product name rewritten by `scripts/rebrand-panel.py` ("Pleiades Gateway" provider label). | The panel shows these texts. |
| `src/components/Navbar/NotificationsBell/NotificationsBell.tsx` | The upgrade notice from the upstream release feed is not shown; the current version is the Pleiades one. | The upstream release number is not a Pleiades release. |
| Tests next to the files above (`navbar`, `LeftNav`, `NotificationsBell`, `CreatedKeyDisplay`, `provider_info_helpers`, `ModelHubTable`, guardrail and `SearchSelect` tests, and others) | Expected texts and logo paths follow the new identity. | Keep the existing test suite green. |

The Pleiades title and description of the OpenAPI documentation are set outside the upstream files, in `server/branding.py`. The bundle committed at `litellm/proxy/_experimental/out/` is the upstream build and is still branded as the upstream; the image build replaces it (`deploy/Dockerfile.gateway`), so it is never served.

## Notes

- The dashboard lives at `litellm/ui/litellm-dashboard/` (not `ui/` at the root).
- `uv.lock` still references `litellm-enterprise`; regenerate it when the gateway dependencies are next locked.
- Other `pyproject.toml` exclude lists still mention `litellm/enterprise`. They are harmless and kept to minimize the diff.
- Upstream symbolic links are stored as links in Git. On Windows without symlink support they check out as plain files (for example `litellm/scripts/trace_codegen/templates/pydantic_v2/types.jinja2`).
