# Security

Security model, licensing, repository neutrality and the latest quality gate results. To report a vulnerability, see [SECURITY.md](../SECURITY.md).

## Security model

- **No content stored by default.** No prompt or response in the spend logs, the queue payload cleared after `PLEIADES_PAYLOAD_TTL_HOURS`, and a log filter that removes keys, tokens and message contents.
- **Separate credentials.** Personal keys, the Rocket Web service key, worker tokens, the master key and the panel session never stand in for one another (see [architecture.md](architecture.md#credentials)). The service key is accepted only from `PLEIADES_ROCKET_WEB_ADDRESSES` and with the user's e-mail header.
- **Panel.** OIDC sign-in only, for the e-mails in `PLEIADES_ADMIN_EMAILS`, from the admin IP allowlist, over TLS. Every administrative action goes to the append-only `pleiades.audit_log`.
- **Ports.** Each listener serves only its own routes. The database listens on 127.0.0.1 only.
- **Workers.** One outbound WebSocket, no inbound port. The token is stored in a file readable only by the service user and never printed.
- **Runtimes.** For Ollama (`OLLAMA_URL`) and vLLM (`PLEIADES_VLLM_URL`) the worker accepts only `127.0.0.1` or `::1`, ignores proxy settings (`trust_env=False`), checks that the port listens only on loopback and reports the result per runtime. In strict mode an unsafe runtime announces no model; the server dispatches only to safe runtimes. vLLM without `PLEIADES_VLLM_API_KEY` reports `vllm_no_api_key` and is blocked in strict mode.
- **Eligibility is an allow-list.** A worker serves a cluster job only when sharing is `shared`, availability is `active`, no pause is active, the time is inside the schedule and the model is `authorized` for it. A value the code does not know makes the worker ineligible. A `private` worker serves only its owner. See [architecture.md](architecture.md#worker-states).
- **Llama.cpp runtime.** The Worker downloads only the pinned tag and checks the SHA-256 of each asset before extracting it. Each `llama-server` binds to loopback with a random port and a random key, and the key is not written to logs. Models run only on the GPU.
- **Token rotation.** A rotated worker token overlaps the old one for a bounded time (`PLEIADES_TOKEN_ROTATION_OVERLAP_HOURS`), then only the new hash is valid. Revoking a worker closes its connection and clears the token.
- **Local_API.** A named pipe (Windows, current user and SYSTEM) or a Unix socket (Linux, owner only in user mode, group `pleiades-worker` in system mode). It opens no TCP port.
- **External_Backend.** The gateway calls it; it never calls the gateway. The API key is stored encrypted and sent in `x-api-key`. Every request passes authentication, admission and metering first, with the same quota as worker models. Input limits are checked before the call, and a circuit breaker stops traffic to a failing instance. Audio is streamed and never written to disk.
- **Unencrypted channel.** In this phase the External_Backend is reached over plain `http`: the prompt, the audio and the API key cross the network unencrypted. Use it only on a network you control, and enable HTTPS on the instances as soon as the organization allows. The panel shows a warning for every `http` instance.
- **No outbound connections** without an explicit setting (see [architecture.md](architecture.md#data-handling-and-outbound-connections)).

These measures reduce accidental exposure. They do not protect against a full compromise of a worker machine.

## Licensing

Analysis of LiteLLM v1.113.2 made on 2026-12-11. **It is not legal advice and must be reviewed by legal counsel before Pleiades is published to users.**

| Part of LiteLLM | License | What Pleiades does |
|---|---|---|
| Everything outside `litellm/enterprise/` | MIT, Copyright (c) 2023 Berri AI | Forks it and keeps the notice and the license text |
| `litellm/enterprise/` | "BerriAI Enterprise", commercial | Deleted in the import commit, never read or copied; the `litellm-enterprise` dependency is removed |
| Files with another SPDX header | As stated in each file (one Apache-2.0 file from NVIDIA) | Keeps the header and credits the file in `NOTICE` |
| Features gated by `premium_user` checks in MIT files | MIT code, feature sold as Enterprise | Never bypassed; Pleiades builds what it needs in `server/` |

Obligations: keep the MIT text and notice in the repository and the images, credit LiteLLM and the Apache-2.0 files in `NOTICE`, keep upstream license headers, show the LiteLLM name only in notices and the About screen, and repeat this check at every import. `tests/unit/test_license_boundaries.py` fails when an enterprise file returns, a non-MIT SPDX header is missing from `NOTICE`, or a `premium_user` line changes without a record in `gateway/UPSTREAM.md`.

## Neutrality

The repository is meant to be published, so no tracked file, path or commit message may contain institutional terms: names, acronyms, domains, real addresses, realms, tenant or client IDs, secrets or institutional e-mails. Documents use placeholders, reserved example domains and documentation addresses.

- The list of terms lives outside Git, in `NEUTRALITY_TERMS_FILE` or `~/.neutrality/terms.txt` (one literal term per line, `#` for comments; matching ignores case and accents). The format is shown in `scripts/neutrality-terms.example.txt`.
- `python scripts/scan-neutrality.py` checks every tracked file and path against the list and always runs the generic checks (private IPv4, `.gov` domains, e-mail addresses). Upstream code in `gateway/` gets only the term check, as whole words. The output names file and line, never the term. Exit codes: 0 clean, 1 findings, 2 configuration error.
- `python scripts/scan-secrets.py` fails on credential-like values and real addresses.
- Removing a term from the tree does not remove it from Git history.

## Latest results

Run on 2026-12-12 on Pleiades 1.0.0.

| Gate | Result |
|---|---|
| pytest | 634 passed, 7 skipped (6 need the gateway package, covered by the image checks; 1 needs `shellcheck`) |
| Panel tests | 16,307 passed; 3 cases of `skillInstall.test.ts` fail on Windows (need `pty`) |
| Neutrality and secrets scans | 0 findings |
| Trivy and Docker Scout | 0 critical, high or medium findings with a fix in `pleiades-gateway:1.0.0`, `dhi.io/postgres:17` and `dhi.io/caddy:2` |
| Semgrep | 27 findings: 3 fixed, 24 false positives (below) |
| pip-audit and npm audit | 0 with a fix; `orjson` 3.13.0 (latest release) has 4 advisories without a fix |

Fixed in that run: Postgres and Caddy moved to Docker Hardened Images (ADR 14), npm removed from the gateway image, DHI Python digests updated for glibc, `filelock` 4.4.1, panel overrides for `cross-spawn`, `ws` and `minimatch`, the worker image runs non-root, and `exclude-newer = "7 days"` in the uv projects.

### Accepted findings without a fix

No fixed version was published for these; they are checked again at every run.

| Image | Packages | Note |
|---|---|---|
| `pleiades-gateway:1.0.0` (Debian 13) | libexpat1, libsqlite3-0, libuuid1, ncurses, gcc-14 runtime, libbz2, OpenSSL (medium, fix deferred) | The gateway parses no XML from clients and uses PostgreSQL only |
| `dhi.io/postgres:17` | libxml2 (one critical), libuuid1, libsystemd0, libacl1/libattr1, libtinfo6, Kerberos, libsasl2, libxslt, libpam, gcc-14 runtime, OpenSSL | Reachable only from the compose network and 127.0.0.1; Pleiades does not use the XML functions |
| `dhi.io/caddy:2` | caddy (one medium) | No fixed release yet |

### Reviewed as false positives

| Finding | Why |
|---|---|
| setuptools 70.3.0 in the gateway image (Docker Scout) | Named only in pip's vendored bill of materials; the installed version is 84.2.1 |
| Semgrep SQL rules in `server/` and `scripts/` (25) | Every interpolated part is a module constant; request values are bound parameters |
| Semgrep `directly-returned-format-string` in `server/auth/sso.py` | The string is the OIDC redirect URI; set `PLEIADES_SSO_REDIRECT_URI` in production |

The proxy's internal CA signs on-demand certificates without an `ask` endpoint; restricting it is an open item in [TODO.md](TODO.md).
