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

## Notes

- The dashboard lives at `litellm/ui/litellm-dashboard/` (not `ui/` at the root).
- `uv.lock` still references `litellm-enterprise`; regenerate it when the gateway dependencies are next locked.
- Other `pyproject.toml` exclude lists still mention `litellm/enterprise`. They are harmless and kept to minimize the diff.
- Upstream symbolic links are stored as links in Git. On Windows without symlink support they check out as plain files (for example `litellm/scripts/trace_codegen/templates/pydantic_v2/types.jinja2`).
