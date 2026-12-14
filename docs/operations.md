# Operations

How to deploy and run Pleiades 1.0.0 and connect Rocket Web and the workers to it. The layout is in [architecture.md](architecture.md). All commands run from the repository root; values in angle brackets are placeholders.

## Deploy the gateway

The stack is the compose project `pleiades` (`pleiades-postgres`, `pleiades-gateway`, `pleiades-proxy`) with its own network and volumes.

```sh
cp deploy/.env.example deploy/.env      # first time only; fill in the secrets, never commit it
docker compose -f deploy/docker-compose.yml up -d --build
docker compose -f deploy/docker-compose.yml ps
curl -k https://127.0.0.1:4443/health/liveliness
curl http://127.0.0.1:4000/health
```

- The first build compiles the Rust extension and the panel and takes several minutes. The gateway applies the Prisma migrations (schema `public`) and then the Alembic migrations (`server/migrations/`, schema `pleiades`) on every start.
- `PLEIADES_BIND` is the address the three ports are published on (the server address in production). Ports 80 and 443 are never used.
- `PLEIADES_SUBNET` and `PLEIADES_PROXY_ADDRESS` are required. The gateway trusts `X-Forwarded-For` only from the proxy address. Pick a subnet that does not overlap another Docker network (`docker network ls`).
- `PLEIADES_ADMIN_TLS` sets the panel listener: `internal` (default, local CA in the `pleiades-caddy-data` volume, so browsers warn until it is trusted), `acme` (needs `PLEIADES_ADMIN_HOST`) or `off`. `PLEIADES_TLS=true` adds TLS to ports 4000 and 4001.
- Without the Docker Hardened Images login (`docker login dhi.io`) on the server, build on a maintainer machine and copy the image: `docker save pleiades-gateway:1.0.0 | gzip > gw.tgz`, then `gunzip -c gw.tgz | docker load` and `up -d --no-build`.

### Panel sign-in

The panel (`https://<SERVER_HOST>:4443/ui`) has no user name and password. Set `PLEIADES_SSO_ISSUER`, `PLEIADES_SSO_CLIENT_ID`, `PLEIADES_SSO_CLIENT_SECRET`, `PLEIADES_ADMIN_EMAILS` and optionally `PLEIADES_SSO_REQUIRED_ROLE` in `deploy/.env`. At the provider, register a confidential client with S256 PKCE and the redirect URI `https://<SERVER_HOST>:4443/pleiades/sso/callback`. Only the listed e-mails (with the role, when set) get in, and only from the admin IP allowlist (bootstrap: `PLEIADES_ADMIN_BOOTSTRAP_RANGES`, then the panel). `PLEIADES_MASTER_KEY` stays valid as a bearer key for command-line maintenance.

Moving from the temporary Keycloak to the institutional provider changes only these variables. Recreate the gateway container to apply them.

## Connect Rocket Web

Rocket Web calls port 4000 with one service key and forwards the signed-in user's e-mail. Generate the key once (`python -c "import secrets; print(secrets.token_urlsafe(32))"`) and keep it only in the two `.env` files.

| Rocket Web `.env` | Value |
|---|---|
| `OPENAI_API_BASE_URL` | `http://<SERVER_HOST>:4000/v1` |
| `OPENAI_API_KEY` | the service key |
| `ENABLE_FORWARD_USER_INFO_HEADERS` | `true` (without it the service key gets `403 forbidden_origin`) |
| `DEFAULT_MODELS` | `auto` |
| `BYPASS_MODEL_ACCESS_CONTROL` | `true` (Pleiades decides who may use which model; otherwise a regular user sees an empty selector) |

| Pleiades `deploy/.env` | Value |
|---|---|
| `PLEIADES_ROCKET_WEB_SERVICE_KEY` | the same service key |
| `PLEIADES_ROCKET_WEB_ADDRESSES` | IPs or CIDRs Rocket Web connects from, as the gateway sees them |
| `PLEIADES_ROCKET_WEB_URL` | base URL of Rocket Web, used for `GET /api/v1/rocket/key-status` |

- When both run on the same host, the gateway sees Rocket Web as the host side of the `pleiades` network (the first address of `PLEIADES_SUBNET`, see `docker network inspect pleiades`). Anything on that host reaches the gateway from the same address, so keep the service key secret there.
- `OPENAI_API_BASE_URL`, `OPENAI_API_KEY` and `DEFAULT_MODELS` are persistent settings in Open WebUI: after the first start the database wins, unless Rocket Web runs with `ENABLE_PERSISTENT_CONFIG=false`.
- Check from the Rocket Web host: `curl -s http://<SERVER_HOST>:4000/v1/models -H "Authorization: Bearer $KEY" -H "X-OpenWebUI-User-Email: <user-email>"` answers 200 with `auto` first.

## Workers

A worker needs a runtime on loopback (Ollama on 11434 or vLLM on 8001) and a one-time registration code. Create it in the panel (Worker codes screen); such a code has no owner and gives a shared worker. For a person's own GPU, the person asks for a code with their personal key at `POST /v1/pleiades/workers/registration-code` on port 4000.

### Windows (Ollama)

```powershell
uv sync --project worker          # once, creates the repository .venv
.\worker\install\pleiades-worker-start.ps1 -Server http://<SERVER_HOST>:4001 `
  -Code pld_rc_<CODE> -Models <MODEL_NAME>[,<MODEL_NAME>] [-Sharing shared]
```

- Creates the scheduled task `pleiades-worker`, which runs one `pleiades-worker.exe`. Run it again without `-Code` to change the models; `-Remove` deletes the task (the registration stays).
- On a single-GPU machine set `OLLAMA_MAX_LOADED_MODELS=1` (user environment variable, then restart Ollama), so Ollama unloads one model before loading the next instead of spilling into RAM.
- Only models in `-Models` are shared. Never list cloud models (`*:cloud`): they send the prompt outside the network.

### Linux (Ollama or vLLM)

```sh
sudo worker/install/install.sh --server http://<SERVER_HOST>:4001 --code pld_rc_<CODE> \
  --runtime auto --models <MODEL_NAME>
```

Creates the service user and the systemd unit `pleiades-worker`, with the code in `/opt/pleiades-worker`, the state in `/var/lib/pleiades-worker` and the settings in `/etc/pleiades-worker/worker.env`. `--uninstall` removes the service.

### Multi-GPU server with vLLM

1. Install vLLM in its own environment: `sudo uv venv --python 3.12 /opt/vllm/venv && sudo uv pip install --python /opt/vllm/venv/bin/python vllm --torch-backend=auto`.
2. Install the worker with `--runtime vllm`, then add to `worker.env`: `PLEIADES_VLLM_COMMAND=/opt/vllm/venv/bin/vllm`, `PLEIADES_MODEL_SOURCES=huggingface.co`, `PLEIADES_VLLM_START_TIMEOUT=1800`, `PLEIADES_MAX_CONCURRENCY=32`, and restart the unit.
3. For each model, write its profile in the panel (Catalog) before allocating it: `vram_gb` `{"vllm": <GB>}`, `vllm_args` such as `{"tensor_parallel_size": 4, "gpu_memory_utilization": 0.9, "max_model_len": 32768}`, `context_window`, capabilities, a provisional level and multiplier 1.
4. Allocate it to the worker (Allocations screen). A refused allocation shows the required and the free VRAM. The worker starts one `vllm serve` per model on 127.0.0.1 with a random key.
5. Run the benchmark (Benchmarks screen, or `python -m cli benchmark <MODEL> --levels 1,4,16,32` as the service user), set `PLEIADES_MODEL_CONCURRENCY` to the highest level with an acceptable time to first token, and approve the model (`available`).

Managed vLLM processes see every GPU, so two models share the GPUs through `gpu_memory_utilization` (for example 0.45 each). Pinning a model to some GPUs is an open item.

### Worker commands

Run from `worker/` with the repository Python: `python -m cli status | pause | resume | sharing <private|shared> | allocation [show|accept] | benchmark <model> | unregister`.

## Back up and restore

The database is the only state that matters.

```sh
docker compose -f deploy/docker-compose.yml exec -T postgres \
  pg_dump -U pleiades -Fc pleiades > backup/pleiades-$(date +%Y%m%d-%H%M).dump
```

Keep dumps and a copy of `deploy/.env` outside the repository. To restore, stop the gateway and the proxy, recreate the database and load the dump:

```sh
docker compose -f deploy/docker-compose.yml stop gateway proxy
docker compose -f deploy/docker-compose.yml exec -T postgres psql -U pleiades -d postgres \
  -c 'DROP DATABASE IF EXISTS pleiades WITH (FORCE)' -c 'CREATE DATABASE pleiades OWNER pleiades'
docker compose -f deploy/docker-compose.yml exec -T postgres \
  pg_restore -U pleiades -d pleiades --no-owner < backup/pleiades-<DATE>.dump
docker compose -f deploy/docker-compose.yml up -d
```

`down -v` deletes the database and the proxy CA. Never use it on a host that holds data.

## Update and roll back

1. Back up, and keep the current image: `docker tag pleiades-gateway:1.0.0 pleiades-gateway:previous`.
2. `git pull origin main`, and add any new variable from `deploy/.env.example` to `deploy/.env`.
3. `docker compose -f deploy/docker-compose.yml build gateway && docker compose -f deploy/docker-compose.yml up -d`, then check the health calls, the panel and one chat.

To roll back, set `PLEIADES_VERSION=previous` in `deploy/.env` and `up -d gateway`. Migrations are additive, so the previous image usually opens the newer database; when it does not, restore the dump. Never run the Alembic `downgrade` on a database that holds data. Base images are pinned by digest in `deploy/`; a new Postgres major version needs a dump and a restore.

## Update the LiteLLM base

`gateway/` is a `git subtree --squash` of LiteLLM, and `gateway/UPSTREAM.md` records every import and every change to an upstream file. Check for a new stable tag weekly, and the same day for a security advisory.

```sh
python scripts/update-gateway --check                     # exit 10 when a newer stable tag exists
python scripts/update-gateway vX.Y.Z --dry-run            # rehearse, changes nothing
python scripts/update-gateway vX.Y.Z --image pleiades-gateway:1.0.0
```

The script pulls the tag, deletes `litellm/enterprise/` without reading it, re-applies the `pyproject.toml` change, records the import, commits locally and runs the gateway tests, `tests/`, both scanners and an image scan. It never pushes. Then re-apply by hand any other change listed in `UPSTREAM.md`, add new non-MIT files to `NOTICE`, run `scripts/rebrand-panel.py` and `scripts/localize-panel-links.py`, and push. On a merge conflict, resolve it in `gateway/` keeping the recorded changes, or `git merge --abort`.

## Development and tests

```sh
uv venv --allow-existing
uv pip install -r server/requirements.txt -r worker/requirements.txt \
  --group server/pyproject.toml:dev --group worker/pyproject.toml:dev -r scripts/requirements-tools.txt
uv run pytest                          # unit, property, integration and worker tests
uv run python scripts/scan-neutrality.py
uv run python scripts/scan-secrets.py
```

The integration tests use a throwaway database on the local `pleiades-postgres` and skip themselves when it is not running. The end-to-end checks drive a local stack like Rocket Web and a worker do:

```sh
docker compose -f deploy/docker-compose.yml up -d      # local stack
uv run --no-project python scripts/e2e-stack.py up     # gateway with a generated service key
uv run --no-project python scripts/e2e-fake-worker.py  # also e2e-auto, e2e-quota-admission, e2e-preemption, …
uv run --no-project python scripts/e2e-stack.py down
```

`scripts/e2e-rocket-clients.py` starts a throwaway Rocket Web against the local gateway and the Keycloak. Use the e2e override only on a development machine.

## Quality gates

Run before a release and after every dependency or base image update. Results go to [security.md](security.md#latest-results).

| Gate | Passes when |
|---|---|
| `pytest` (with the property tests) | no failure |
| Panel tests (`npx vitest run` in `gateway/litellm/ui/litellm-dashboard`) | no failure; `skillInstall.test.ts` needs a POSIX system |
| `scripts/scan-neutrality.py`, `scripts/scan-secrets.py` | no finding |
| Trivy and Docker Scout on the three images | no critical, high or medium finding that has a fix |
| Semgrep (`p/default`, `p/python`, `p/secrets`) on `server/`, `worker/`, `scripts/` | each finding fixed or reviewed |
| `pip-audit` (server, worker, gateway lock) and `npm audit` (panel) | no critical, high or medium finding that has a fix |
