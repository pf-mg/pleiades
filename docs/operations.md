# Operations

How to run Pleiades 1.0.0: start, stop, back up, restore, update and roll back. Variables are in `deploy/.env.example`, the container layout is in [architecture.md](architecture.md) and the compose files are in `deploy/`. All commands run from the repository root. Values in angle brackets are placeholders.

The stack is the compose project `pleiades` with three containers: `pleiades-postgres`, `pleiades-gateway` and `pleiades-proxy`. It has its own network and volumes and shares nothing with other projects on the host.

## Start

```sh
cp deploy/.env.example deploy/.env     # first time only. Fill in the secrets and never commit the file
docker compose -f deploy/docker-compose.yml up -d --build
docker compose -f deploy/docker-compose.yml ps
```

The three containers must reach `healthy`. The gateway has a 90 second start period because it applies the Prisma migrations of the gateway, then the Alembic migrations of Pleiades, before it opens the listeners. The first build compiles the Rust extension and the panel and takes several minutes.

Checks after a start:

```sh
curl -k https://127.0.0.1:4443/health/liveliness                              # panel listener
curl -H "Authorization: Bearer $PLEIADES_MASTER_KEY" http://127.0.0.1:4000/health   # client listener
```

On a shared host set `PLEIADES_BIND` to the server address, so that clients and workers can connect. Ports 80 and 443 are never used.

## Stop

```sh
docker compose -f deploy/docker-compose.yml stop     # stops the containers, keeps them and the volumes
docker compose -f deploy/docker-compose.yml down     # removes the containers, keeps the volumes
```

`down -v` also deletes the database and the CA of the proxy. Never use it on a host that holds data. Stopping the gateway disconnects the workers. They reconnect on their own when it is back, and the jobs that were running are retried by the queue.

## Back up

The database is the only state that matters (the proxy volumes only hold the local CA). A backup is a custom-format dump of the database `pleiades`, which includes the gateway schema (`public`) and the Pleiades schema (`pleiades`).

```sh
docker compose -f deploy/docker-compose.yml exec -T postgres \
  pg_dump -U pleiades -Fc pleiades > backup/pleiades-$(date +%Y%m%d-%H%M).dump
```

- Keep the dumps outside the repository and outside the Docker volumes, with the same access rules as `deploy/.env`.
- Take one before every update and before every change of the image of the database.
- Copy `deploy/.env` too. Without `PLEIADES_MASTER_KEY` and the SSO values a restored stack cannot be administered.
- Prompts and responses are not stored by default (see "Data handling" in the architecture), so a dump holds usage, quotas, the catalog, workers and the audit log.
- Check a backup by restoring it into a throwaway database, as below.

## Restore

Restoring replaces the data, so stop the gateway first.

```sh
docker compose -f deploy/docker-compose.yml stop gateway proxy
docker compose -f deploy/docker-compose.yml exec -T postgres \
  psql -U pleiades -d postgres -c 'DROP DATABASE IF EXISTS pleiades WITH (FORCE)' \
  -c 'CREATE DATABASE pleiades OWNER pleiades'
docker compose -f deploy/docker-compose.yml exec -T postgres \
  pg_restore -U pleiades -d pleiades --no-owner < backup/pleiades-<DATE>.dump
docker compose -f deploy/docker-compose.yml up -d
```

To check a dump without touching the live data, restore it into another database (`CREATE DATABASE pleiades_check`), run a few queries on it and drop it.

When the dump comes from a different version of Pleiades, start the matching gateway image first. The gateway applies the migrations it knows on start and refuses a database that is ahead of it.

## Update

Updates are of three kinds: the Pleiades code, the base images and the LiteLLM base (see [gateway-update.md](gateway-update.md)).

1. Back up the database and copy `deploy/.env`.
2. Keep the current image under a second tag, so that a rollback needs no build:
   ```sh
   docker tag pleiades-gateway:1.0.0 pleiades-gateway:previous
   ```
3. Pull the new code (`git pull origin main`) and read the commits since the last deployment for changes in `deploy/.env.example`. Add new variables to `deploy/.env`.
4. Build and replace:
   ```sh
   docker compose -f deploy/docker-compose.yml build gateway
   docker compose -f deploy/docker-compose.yml up -d
   ```
   Compose recreates only the containers whose image or configuration changed. The migrations run when the new gateway starts.
5. Check `docker compose ps`, the two health calls above, the panel and one chat request.

Base images (`dhi.io/postgres`, `dhi.io/caddy` and the Python and Node images of the gateway build) are pinned by digest in `deploy/docker-compose.yml` and `deploy/Dockerfile.gateway`. To update one, change the digest, rebuild and run the quality gates (see "Quality gates" below). A new major version of Postgres needs a dump and a restore into the new image, never an in-place start.

### Moving from the official Postgres and Caddy images

Until the vulnerability fixes of task 19.1 the stack used the Docker Official Images of Postgres and Caddy. The Docker Hardened Images run as other users and keep their data in other paths, so the compose file now uses new volumes (`pleiades-postgres-17`, `pleiades-caddy-data`, `pleiades-caddy-config`). The old volumes (`pleiades-postgres-data`, `pleiades-proxy-data`, `pleiades-proxy-config`) are not touched. On a host that ran the old stack:

1. With the old stack still running, take the backup above.
2. `git pull origin main`, then `docker compose -f deploy/docker-compose.yml down`.
3. `docker compose -f deploy/docker-compose.yml up -d postgres` and wait for `healthy`. The new volume starts empty.
4. Restore the dump: `docker compose -f deploy/docker-compose.yml exec -T postgres pg_restore -U pleiades -d pleiades --no-owner < backup/pleiades-<DATE>.dump`.
5. `docker compose -f deploy/docker-compose.yml up -d --build`. The proxy creates a new local CA, so browsers must trust the new one.
6. After a few days without problems, remove the old volumes with `docker volume rm`.

To go back, check out the previous `deploy/docker-compose.yml` and run `up -d`. It still finds the old volumes with the data they had before step 2.

## Roll back

A rollback goes back to the previous image and, only when the update changed the schema, to the previous data.

1. Stop the gateway: `docker compose -f deploy/docker-compose.yml stop gateway`.
2. Point the compose file at the old image. Either set `PLEIADES_VERSION=previous` in `deploy/.env`, or check out the previous commit (`git checkout <COMMIT> -- deploy/ server/ gateway/`) and rebuild.
3. Start it: `docker compose -f deploy/docker-compose.yml up -d gateway`.

The Pleiades migrations are additive in normal use, so the previous gateway usually opens a database that is one version ahead and ignores what it does not know. When a migration removed or changed something the previous code needs, restore the dump taken before the update instead (see "Restore"). The Alembic `downgrade` functions drop tables, so do not run them on a database that holds data.

## Rotate credentials

[credential-rotation.md](credential-rotation.md) describes how to rotate the master key, the database password, the service key of Rocket Web and the worker tokens, and `scripts/rotate-credentials.py` automates the local parts.

## Quality gates

Run before a release and after every update of a dependency or a base image. Reports go to a folder outside the repository (`~/.pleiades-reports/<date>` on the maintainer machine).

| Gate | Command | Passes when |
|---|---|---|
| Python tests, with the property tests | `.venv/bin/python -m pytest` | no failure |
| Panel tests | `npx vitest run` in `gateway/litellm/ui/litellm-dashboard` | no failure (see the notes below) |
| Neutrality | `python scripts/scan-neutrality.py` | no finding |
| Secrets | `python scripts/scan-secrets.py` | no finding |
| Image vulnerabilities | Trivy and Docker Scout on `pleiades-gateway:1.0.0` and on the Postgres and Caddy images | no critical, high or medium finding that has a fix |
| Code | Semgrep (`p/default`, `p/python`, `p/secrets`) on `server/`, `worker/` and `scripts/` | every finding is fixed or listed as reviewed in [security-findings.md](security-findings.md) |
| Dependencies | `pip-audit` on `server/requirements.txt`, `worker/requirements.txt` and the exported gateway lock, `npm audit` in the panel | no critical, high or medium vulnerability that has a fix |

Findings without a fix are not failures. They are listed in [security-findings.md](security-findings.md) with the reason and the date, and are checked again at every run.

Notes on the panel tests:

- They assume the English locale and UTC. `tests/defaultLocale.ts` and `process.env.TZ` in `vitest.config.ts` set both, so a pt-BR machine gives the same result as the CI.
- `skillInstall.test.ts` needs a POSIX system (it uses `pty` and `bash`), so its 3 cases fail on Windows.
- On Windows put Git Bash first in `PATH`, so that the tests that start `bash` do not get the WSL `bash` of `C:\Windows\System32`, and make `python3` resolve to a real Python, not the Microsoft Store alias.
