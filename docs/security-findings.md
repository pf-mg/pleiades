# Security findings

Results of the release quality gates ([operations.md](operations.md#quality-gates)) and every finding that is accepted for now. A release passes when no gate shows a critical, high or medium finding that has a fix. Each run replaces this file. Full reports are kept outside the repository.

Last run: 2026-12-12, task 19.1 of the `pleiades-gateway` spec, on Pleiades 1.0.0.

## Results

| Gate | Tool | Result |
|---|---|---|
| Python tests | pytest, with the Hypothesis property tests | 634 passed, 7 skipped (6 need the gateway package in the Python environment and are covered by the gateway image checks, 1 needs `shellcheck`) |
| Panel tests | vitest 4.1, 1137 files | 16,307 passed, 9 expected failures, 3 failed in `skillInstall.test.ts` on Windows, see below |
| Neutrality | `scripts/scan-neutrality.py` | 0 findings |
| Secrets | `scripts/scan-secrets.py` | 0 findings |
| Images | Trivy (latest DB) and Docker Scout | 0 critical, high or medium findings with a fix in `pleiades-gateway:1.0.0`, `dhi.io/postgres:17` and `dhi.io/caddy:2` |
| Code | Semgrep (`p/default`, `p/python`, `p/secrets`) on `server/`, `worker/`, `scripts/` | 27 findings: 3 fixed, 24 reviewed as false positives |
| Python dependencies | pip-audit | `server/` 0, `worker/` 0, gateway lock 4 without a fix (`orjson`) |
| Panel dependencies | npm audit | 0 |

## Fixed in this run

| Where | Finding | Fix |
|---|---|---|
| `deploy/docker-compose.yml` | `postgres:17.12` (Docker Official Image) had 1 critical and many high and medium findings with fixes (OpenSSL, glibc, zstd, Go standard library in `gosu`). | Moved to `dhi.io/postgres:17`, pinned by digest (ADR 14). |
| `deploy/docker-compose.yml` | `caddy:2.11.9-alpine` had high and medium findings with fixes (BusyBox, OpenSSL, zlib, `klauspost/compress`, `golang.org/x/net`, OpenTelemetry, Go standard library). No newer tag existed. | Moved to `dhi.io/caddy:2`, pinned by digest. The generator script became a static Caddyfile because the image has no shell. |
| `deploy/Dockerfile.gateway` | npm bundled with Node had high and medium findings (`tar`, `glob`, `minimatch`). | npm is no longer copied into the runtime image. Only the `node` binary is, for the Prisma CLI. |
| `deploy/Dockerfile.gateway` | glibc in the pinned `dhi.io/python:3.13` (CVE-2026-136270, CVE-2026-84243, high), reported by Docker Scout. | Base digests updated to the current DHI build. |
| `gateway/uv.lock` | `filelock` 4.2.4, 30 advisories, medium. | 4.4.1. |
| Panel `package.json` | `cross-spawn` 7.0.6 (critical), `ws` 8.21.0 and `minimatch` 11.0.2 (high). | Overrides to 7.1.2, 8.23.1 and 11.0.10. |
| `worker/Dockerfile` | Semgrep `missing-user`, and an unpinned base image. | DHI images pinned by digest, runtime as user 65532. |
| `server/pyproject.toml`, `worker/pyproject.toml` | Semgrep `uv-missing-dependency-cooldown`. | `exclude-newer = "7 days"` under `[tool.uv]`. |

## Accepted findings without a fix

These have no fixed version published by the distribution or the package. They are checked again at every run.

### `pleiades-gateway:1.0.0` (runtime base `dhi.io/python:3.13`, Debian 13)

| Package | Findings | Note |
|---|---|---|
| libexpat1 | High: CVE-2026-113351, CVE-2026-115506, CVE-2026-117610, CVE-2026-118370, CVE-2026-137992. Medium: CVE-2025-66382 (fix deferred), CVE-2026-124317, CVE-2026-128241, CVE-2026-134703, CVE-2026-139881, CVE-2026-141595, CVE-2026-141596 | XML parser of the Python standard library. The gateway does not parse XML from clients. |
| libsqlite3-0 | High: CVE-2026-119373, CVE-2026-119374, CVE-2026-119379. Medium: CVE-2026-119371, CVE-2026-119372, CVE-2026-119375, CVE-2026-119376, CVE-2026-119378, CVE-2026-119591, CVE-2026-145576, CVE-2026-145577, CVE-2026-50812, CVE-2026-50813 | Linked by Python. The gateway uses PostgreSQL only. |
| libuuid1 | High: CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410. Medium: CVE-2026-3184 | |
| ncurses (libncursesw6, libtinfo6, ncurses-base, ncurses-bin) | High: CVE-2025-69720 | No terminal in the container. |
| gcc-14 runtime (gcc-14-base, libgcc-s1, libstdc++6) | Medium: CVE-2026-102010, CVE-2026-114690, CVE-2026-114691, CVE-2026-115455, CVE-2026-125709, CVE-2026-95619 | |
| libbz2-1.0 | Medium: CVE-2026-42250 | |
| OpenSSL (libssl3t64, openssl, openssl-provider-legacy) | Medium: CVE-2026-95690 (fix deferred) | |
| orjson 3.13.0 (Python) | PYSEC-2026-4403, PYSEC-2026-4404, PYSEC-2026-4405 (CVE-2026-111189), PYSEC-2026-4406 | Reported by pip-audit with no fixed version. 3.13.0 is the latest release. |

### `dhi.io/postgres:17`

| Package | Findings |
|---|---|
| libxml2 | Critical: CVE-2026-6653. High: CVE-2026-74860, CVE-2026-86138, CVE-2026-86140, CVE-2026-86142, CVE-2026-86143, CVE-2026-86144. Medium: CVE-2026-137067, CVE-2026-137068, CVE-2026-137069, CVE-2026-137072, CVE-2026-137073, CVE-2026-137074, CVE-2026-137075, CVE-2026-137082, CVE-2026-76781 |
| libuuid1 | High: CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410. Medium: CVE-2026-3184 |
| libsystemd0 | High: CVE-2026-16742. Medium: CVE-2026-15059 |
| libacl1, libattr1 | High: CVE-2026-54369. Medium: CVE-2026-54370, CVE-2026-54371 |
| libtinfo6 | High: CVE-2025-69720 |
| Kerberos (libgssapi-krb5-2, libk5crypto3, libkrb5-3, libkrb5support0) | Medium: CVE-2026-107708, CVE-2026-107778 |
| libsasl2 | Medium: CVE-2026-107161 |
| libxslt1.1 | Medium: CVE-2025-10911 |
| libpam0g | Medium: CVE-2026-54411 |
| gcc-14 runtime | Medium: CVE-2026-102010, CVE-2026-114690, CVE-2026-114691, CVE-2026-115455, CVE-2026-125709, CVE-2026-95619 |
| OpenSSL | Medium: CVE-2026-95690 (fix deferred) |

The database is reachable only from the compose network and from 127.0.0.1 on the host. The libxml2 finding is the only critical one. PostgreSQL uses libxml2 for its XML type and functions, which Pleiades and the gateway do not call. It is listed as affected with no fixed package in Debian 13 or in the hardened image.

### `dhi.io/caddy:2`

| Package | Findings |
|---|---|
| caddy | Medium: CVE-2026-77281, no fixed release yet |

## Reviewed as false positives

| Tool | Finding | Why it is not a vulnerability |
|---|---|---|
| Docker Scout | setuptools 70.3.0 (CVE-2025-47273 high, CVE-2026-59890 medium) in the gateway image | The version is only named in `pip/_vendor/bom.cdx.json`, the bill of materials pip ships with its vendored packages. The installed setuptools is 84.2.1. |
| Semgrep | `avoid-sqlalchemy-text` (19), `sqlalchemy-execute-raw-query` (3), `formatted-sql-query` (3) in `server/` and `scripts/` | Every interpolated part is a constant: table and column lists defined in the module, `WHERE` clauses joined from fixed strings, and table names from literal tuples in the migrations and e2e scripts. Every value from a request is a bound parameter. |
| Semgrep | `directly-returned-format-string` in `server/auth/sso.py` | The rule is for Flask responses. The string is the OIDC redirect URI sent to the identity provider, which accepts only the registered URI. Set `PLEIADES_SSO_REDIRECT_URI` in production so the URI never comes from the `Host` header. |

## Test failures that depend on the environment

`src/components/claude_code_plugins/skillInstall.test.ts` runs a Python fixture that imports `pty`, which exists only on POSIX systems. Its 3 cases fail on Windows (`No module named 'termios'`). The upstream CI runs them on Linux. They were not run on Linux in this pass. The test covers the shell command the panel shows for installing a skill, and nothing else in the panel depends on it.

## Other notes

- Caddy warns that on-demand TLS has no `ask` endpoint. This is the same configuration as before the move to the hardened image. The internal CA signs a certificate for any name a client sends to the TLS listeners, which costs only CPU and storage on the proxy. Restricting it with an `ask` endpoint is a follow-up in the roadmap.
- Docker Scout and Trivy disagree on some Debian findings because they read different advisory databases. Both must pass.
