# Pleiades deployment

Compose project `pleiades`: `pleiades-gateway`, `pleiades-postgres` and `pleiades-proxy`.
It has its own network and volumes and shares nothing with other compose projects.

| Port (host) | Service | Purpose |
| --- | --- | --- |
| `PLEIADES_PORT` (4000) | proxy to gateway | Client API (Rocket Web, Rocket Desktop) |
| `PLEIADES_WORKER_PORT` (4001) | proxy to gateway | Workers (WebSocket opened by each worker) |
| `PLEIADES_ADMIN_PORT` (4443) | proxy to gateway | Panel and administration, TLS by default |
| `PLEIADES_POSTGRES_PORT` (4002) | postgres | Maintenance, bound to `127.0.0.1` only |

Ports 80 and 443 are never used. The gateway container publishes no port.

## Start

```sh
cp deploy/.env.example deploy/.env      # fill in the secrets, never commit this file
docker compose -f deploy/docker-compose.yml up -d --build
curl -k https://127.0.0.1:4443/health/liveliness
curl -H "Authorization: Bearer $PLEIADES_MASTER_KEY" http://127.0.0.1:4000/health
```

The first build compiles the Rust extension and the panel, and takes several minutes.
Later builds reuse the layer cache.

## Panel sign-in

The panel (`https://<server>:4443/ui`) has no user name and password. Administrators sign in
through an OpenID Connect provider (`/pleiades/sso/login`). Set `PLEIADES_SSO_ISSUER`,
`PLEIADES_SSO_CLIENT_ID`, `PLEIADES_SSO_CLIENT_SECRET` and `PLEIADES_ADMIN_EMAILS` in
`deploy/.env`, and optionally `PLEIADES_SSO_REQUIRED_ROLE`. At the provider, register a
confidential client with S256 PKCE and the redirect URI `https://<server>:4443/pleiades/sso/callback`.
Only the listed e-mails (with the role, when set) get in. The gateway routes `/login`,
`/v2/login`, `/v3/login`, `/fallback/login` and the upstream `/sso/...` routes answer 404.
`PLEIADES_MASTER_KEY` stays valid as a bearer key for command-line maintenance.

Changing the provider (for example, from the development Keycloak to the institution's
provider) only changes these variables. Restart the gateway container to apply them.

## Rocket clients

Rocket Web calls port 4000 with the service key and the user's e-mail header, and Rocket Desktop with
the user's personal key. The variables of both sides are in `docs/rocket-web-setup.md`, and the routes
and error codes in `docs/rocket-api-contract.md`.

## Stop, back up, restore

```sh
docker compose -f deploy/docker-compose.yml down            # keeps the volumes
docker compose -f deploy/docker-compose.yml exec postgres \
  pg_dump -U pleiades -Fc pleiades > pleiades.dump          # backup
docker compose -f deploy/docker-compose.yml exec -T postgres \
  pg_restore -U pleiades -d pleiades --clean --if-exists < pleiades.dump   # restore
```

`down -v` deletes the volumes (database and proxy CA). Do not use it on a server that holds data.

## Database

PostgreSQL holds two schemas. The gateway (Prisma) owns `public`. Pleiades owns `pleiades`,
created and changed only by the Alembic migrations in `server/migrations/`. Both are applied
by the gateway container on every start (`python -m server.boot`), Prisma first.

## TLS

`PLEIADES_ADMIN_TLS` sets the panel listener: `internal` (default, the proxy's local CA, so
browsers show a warning until the CA in the `pleiades-proxy-data` volume is trusted), `acme`
(needs `PLEIADES_ADMIN_HOST` and a name that public ACME servers can validate) or `off`.
`PLEIADES_TLS=true` serves ports 4000 and 4001 with TLS as well.

## Network and forwarded addresses

The proxy has a fixed address (`PLEIADES_PROXY_ADDRESS`) in `PLEIADES_SUBNET`. The gateway
trusts `X-Forwarded-For` only from that address. Both variables are required. Pick a private subnet that does not overlap another Docker\nnetwork on the host (see `docker network ls`) and keep the two values consistent.

## End-to-end checks

The scripts `scripts/e2e-*.py` drive the local stack the way Rocket Web and a worker do. The checks that call the
client API need the gateway to accept a service key from this machine. `scripts/e2e-stack.py` sets that up with
`deploy/docker-compose.e2e.yml` added to `deploy/docker-compose.yml`. It generates a new key on every run, finds
the address the gateway sees for requests from the host (the gateway of the `pleiades` network), keeps both in
`deploy/.env.e2e` (ignored by Git) and rebuilds and recreates only the gateway container. The scripts read the key
from `PLEIADES_E2E_SERVICE_KEY` or from that file.

```sh
uv run --no-project python scripts/e2e-stack.py up       # gateway with the generated key
uv run --no-project python scripts/e2e-fake-worker.py    # provider, streaming, usage and weights
uv run --no-project python scripts/e2e-worker-cli.py     # worker CLI with a fake runtime
uv run --no-project python scripts/e2e-provider-errors.py  # provider error codes and statuses
uv run --no-project python scripts/e2e-stack.py down     # gateway back to deploy/.env only
```

`e2e-provider-errors.py` checks `job_timed_out` only when the gateway was started with a short
`PLEIADES_E2E_JOB_TIMEOUT_SECONDS` and the script runs with the same value in `E2E_JOB_TIMEOUT_SECONDS`.
`e2e-worker-allocation.py` and `e2e-worker-benchmark.py` also need a local Ollama with the models listed in each
script. Run `down` when you finish, so the gateway stops accepting the generated key. Use the override only on a
development machine, never on a server that holds data.
