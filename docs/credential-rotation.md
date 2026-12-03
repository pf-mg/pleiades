# Credential rotation

This document describes how to rotate the Pleiades Worker token (`PLEIADES_WORKER_TOKEN`) and the Admin API key (`PLEIADES_ADMIN_API_KEY`) on the production server, and how to update the Pleiades Worker on the workstation afterwards.

The Worker token variable has a new name and a legacy name:

| Name | Status |
|---|---|
| `PLEIADES_WORKER_TOKEN` | Current name. |
| `PLEIADES_NODE_TOKEN` | Legacy alias, still read during the Transition_Period. Older servers only know this name. |

`scripts/rotate-credentials.py` detects which of the two names the server `.env` uses and writes that same name on the server and in the local `.env`. If the server `.env` defines neither, it uses `PLEIADES_WORKER_TOKEN`. It works against both server versions.

No credential value appears in this document. Placeholders used: `<SERVER_IP>`, `<WORKSTATION_IP>`, `<WORKER_TOKEN>`.

## 1. Rotating on the server with `scripts/rotate-credentials.py`

### Prerequisites

- The local `.env` (not versioned) defines `PLEIADES_SERVER_IP`, `PLEIADES_SSH_USER` and `PLEIADES_SSH_PASSWORD`. The script never prints these values.
- The tool dependencies are installed in the uv virtual environment:

```powershell
uv pip install -r scripts/requirements-tools.txt
```

Run every command below with the uv `.venv` interpreter:

```powershell
.\.venv\Scripts\python.exe scripts\rotate-credentials.py <subcommand>
```

### Step 1: `discover` (read-only)

```powershell
.\.venv\Scripts\python.exe scripts\rotate-credentials.py discover
```

Connects by SSH to `<SERVER_IP>` and inspects `/home/vps/pleiades-v0`: directory listing, environment variable names (reported only as `set` or `empty`, never the value), `docker-compose.yml`, start/stop scripts, systemd units, running containers and the `/health` response. It ends by printing the restart command it inferred. It writes nothing on the server. Review this output before applying.

### Step 2: `apply`

Preview the plan without changing anything:

```powershell
.\.venv\Scripts\python.exe scripts\rotate-credentials.py apply --dry-run
```

Run the rotation:

```powershell
.\.venv\Scripts\python.exe scripts\rotate-credentials.py apply
```

The script prints the plan and waits for you to type `yes`. Any other answer, or no interactive terminal, leaves the server unchanged. `--yes` skips the prompt and should only be used deliberately.

What `apply` does:

1. Generates a new Worker token and a new admin key (32 random bytes each, hex encoded).
2. Creates a backup of the server env file: `/home/vps/pleiades-v0/.env.bak.<timestamp>`.
3. Rewrites only `PLEIADES_ADMIN_API_KEY` and the Worker token variable the server already uses (`PLEIADES_WORKER_TOKEN` or `PLEIADES_NODE_TOKEN`) in `/home/vps/pleiades-v0/.env`. All other lines are preserved.
4. Recreates the server container so it re-reads the env file: `docker compose up -d --force-recreate --no-deps pleiades-server`.
5. Polls `GET /health` until it returns HTTP 200.
6. Verifies that the new admin key is accepted on an admin endpoint and that the old admin key is rejected (HTTP 401 or 403). Only HTTP status codes are printed.
7. Writes the same variables to the local `.env`.
8. Prints only placeholders such as `Worker_Token rotated (hidden)` and `Admin_Key rotated (hidden)`.

Rollback: if any step after the backup fails, the script restores the backup into `.env`, recreates the container again and reports the failure. If the restore itself fails, it prints the backup path so you can restore it manually.

After a successful run the old Worker token no longer authenticates, so the workstation Worker must be updated (next section) before it can register or send heartbeats again.

## 2. Updating the Pleiades Worker on the workstation (manual)

The new token is already in the local `.env` after `apply`. Read it from there so it is never typed or pasted into the shell history.

1. Stop the running Worker (close the PowerShell window running `python -m app.headless`, or press `Ctrl+C` in it).
2. In a new PowerShell session, from the repository root, load the token from `.env` into the process environment:

```powershell
$line = Select-String -Path .env -Pattern '^\s*PLEIADES_WORKER_TOKEN=' | Select-Object -First 1
$env:PLEIADES_WORKER_TOKEN = ($line.Line -split '=', 2)[1].Trim().Trim('"').Trim("'")
Remove-Variable line
```

The value stays in the session environment only. Do not run `echo $env:PLEIADES_WORKER_TOKEN` and do not pass the token as a command-line argument.

3. Set the other Worker settings and start the headless Worker:

```powershell
$env:PLEIADES_API_URL = "http://<SERVER_IP>:8000"
$env:PLEIADES_LOCAL_API_URL = "http://<WORKSTATION_IP>:7842"
Set-Location pleiades-worker
python -m app.headless
```

Set `PLEIADES_ALLOWED_MODELS`, `PLEIADES_LOCAL_API_BIND` and `PLEIADES_LOCAL_API_PORT` as you did before the rotation.

If your `.env` still holds the legacy `PLEIADES_NODE_TOKEN`, load that name instead. The Worker accepts it as a deprecated alias and logs a deprecation warning that never includes the value. The rotation keeps the name already in use, so rename the variable yourself when you are ready to drop the legacy name.

4. Confirm in the Worker output that registration succeeded and heartbeats are accepted. An HTTP 401 means the token loaded is not the rotated one. Check the local `.env`.
5. When finished, close the session so the variable is discarded. If you use another shell profile or a service wrapper that stores the token, update it there too.

## 3. Git history is out of scope

The previous Worker token and admin key (`demo-*` values) are present in the Git history. Rewriting the history (for example with `git filter-repo`) is out of scope for this work. The rotation is what makes the exposed values harmless: once `apply` succeeds, the Worker token found in the history is no longer accepted by the server, and the old admin key is rejected as well. Do not reuse any value that appeared in the history.

## 4. Security findings recorded during discovery

- **Redis is published on `0.0.0.0:6379`** on the server. Anyone who can reach the host on that port can reach Redis.
- **The server API is published on `0.0.0.0:8000`**.
- Recommendation: bind both ports to the internal interface only (`eth1`), by setting the host address in the compose `ports:` mapping (for example `<INTERNAL_IP>:6379:6379`), and restrict access with a firewall. This change is outside this spec and was not applied.
- **Not rotated by the script:** `PLEIADES_SERVER_SECRET` and other keys (credentials of connected systems, the demo application API key). The script only touches `PLEIADES_ADMIN_API_KEY` and the Worker token variable. Consider rotating the others by hand, or extending the script, if they were exposed or still use default values.
