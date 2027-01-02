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

- **Run `docker compose` from inside `deploy/`, without `-f`**, on a server that has a local override file next to `docker-compose.yml`. Compose loads that override only when it picks the files itself. With `-f deploy/docker-compose.yml` from the repository root, the override is silently ignored and the stack starts without the local changes. Either `cd deploy` and drop `-f`, or name both files (`-f deploy/docker-compose.yml -f deploy/docker-compose.override.yml`). The examples in this document use `-f deploy/docker-compose.yml` from the repository root, which is right only where no override exists. The Cutover below uses the `deploy/` form.
- The first build compiles the Rust extension and the panel and takes several minutes. The gateway applies the Prisma migrations (schema `public`) and then the Alembic migrations (`server/migrations/`, schema `pleiades`) on every start.
- `PLEIADES_BIND` is the address the three ports are published on (the server address in production). Ports 80 and 443 are never used.
- `PLEIADES_SUBNET` and `PLEIADES_PROXY_ADDRESS` are required. The gateway trusts `X-Forwarded-For` only from the proxy address. Pick a subnet that does not overlap another Docker network (`docker network ls`).
- `PLEIADES_ADMIN_TLS` sets the panel listener: `files` (default, certificate from the TLS directory), `internal` (local CA in the `pleiades-caddy-data` volume, so browsers warn until it is trusted), `acme` (needs `PLEIADES_ADMIN_HOST`) or `off`. `PLEIADES_TLS` (`files` by default, `internal` or `off`) sets TLS on ports 4000 and 4001.
- Without the Docker Hardened Images login (`docker login dhi.io`) on the server, build on a maintainer machine and copy the image: `docker save pleiades-gateway:1.0.0 | gzip > gw.tgz`, then `gunzip -c gw.tgz | docker load` and `up -d --no-build`.

### Panel sign-in

`https://<SERVER_HOST>:4443/` answers 307 and sends the browser to `/ui/` (compose sets `ROOT_REDIRECT_URL=/ui/`), and `/ui` also redirects to `/ui/`. The panel itself stays under `/ui/`: its pages, its hundreds of internal links and the SSO return (`/ui?login=success`) are built for that prefix, and its page paths (`/teams`, `/guardrails`, `/policies` and others) share names with API routes of the admin listener. The API reference moved from `/` to `/docs` on the admin listener (`DOCS_URL=/docs`).

The panel (`https://<SERVER_HOST>:4443/ui`) has no user name and password. Set `PLEIADES_SSO_ISSUER`, `PLEIADES_SSO_CLIENT_ID`, `PLEIADES_SSO_CLIENT_SECRET`, `PLEIADES_ADMIN_EMAILS` and optionally `PLEIADES_SSO_REQUIRED_ROLE` in `deploy/.env`. At the provider, register a confidential client with S256 PKCE and the redirect URI `https://<SERVER_HOST>:4443/pleiades/sso/callback`. Only the listed e-mails (with the role, when set) get in, and only from the admin IP allowlist (bootstrap: `PLEIADES_ADMIN_BOOTSTRAP_RANGES`, then the panel). `PLEIADES_MASTER_KEY` stays valid as a bearer key for command-line maintenance.

Moving from the temporary Keycloak to the institutional provider changes only these variables. Recreate the gateway container to apply them.

## TLS certificates

Every connection of the platform is encrypted. Until the institution issues certificates for registered domain names, the platform uses its own certificate authority (Platform_CA), created once on the Administrator's machine with `scripts/platform-ca.py` (Python 3.11+ and the `cryptography` package; it makes no network connection except `deploy`). The examples use `example.test` and `192.0.2.x` as placeholders; use your own values and never commit a certificate, a key or a fingerprint.

### Where each file lives

| Where | Path | Content |
|---|---|---|
| CA_Store (Administrator machine, outside every repository) | `~/.rocket-platform/ca` (`%USERPROFILE%\.rocket-platform\ca` on Windows), or `--store <DIR>` | `ca.crt` (root), `ca.key` (CA_Key, encrypted with your passphrase) |
| Per server, in the CA_Store | `servers/<name>/` | `server.crt` (leaf + root), `server.key` (no passphrase), `trust-bundle.pem`, `platform-ca.crt`, and `server.csr` after `csr` |
| TLS_Directory (each server) | `/etc/rocket-platform/tls` | `server.crt` (0644), `server.key` (0640), `trust-bundle.pem` (0644), `platform-ca.crt` (0644); owner `root`, group `65532` (the proxy user) |

- The CA_Store has access for the current user only (mode 0700, or an ACL on Windows). The tool refuses a folder inside a Git working tree.
- The CA_Key never leaves the Administrator machine and `deploy` never copies it. Back it up (with its passphrase) in a safe place outside the repositories: if it is lost, issue a new Platform_CA and run the Bootstrap_Command again on every machine.
- The proxies and the gateway mount the TLS_Directory read-only (`PLEIADES_TLS_DIR`). The gateway reads the Trust_Bundle from `PLEIADES_TRUST_BUNDLE` to verify Rocket Web and the identity provider.

### CA_Tool commands

Run from the repository root on the Administrator machine. Every command accepts `--store <DIR>`. The passphrase is typed with hidden input and is never printed or logged.

| Command | What it does |
|---|---|
| `python scripts/platform-ca.py init [--name <NAME>] [--years 10]` | Creates the Platform_CA (ECDSA P-384, `pathlen:0`) and the encrypted CA_Key. Asks for the passphrase twice. Refuses when a CA already exists. Prints the path of the root, its validity and the CA_Fingerprint. |
| `python scripts/platform-ca.py issue --server <NAME> --ip 192.0.2.10 [--dns pleiades.example.test]...` | Issues a Server_Certificate (ECDSA P-256, at most 397 days, `serverAuth` only) with exactly the given names as subject alternative names, and writes the four files into `servers/<NAME>/`. |
| `python scripts/platform-ca.py renew --server <NAME>` | Issues a new certificate with the same names and a new key. |
| `python scripts/platform-ca.py show` | Prints subject, names, expiry and fingerprint of the CA and of every server certificate. Warns when the Platform_CA expires in 180 days or less. |
| `python scripts/platform-ca.py csr --server <NAME> --dns pleiades.example.test [--ip 192.0.2.10]` | Creates a key (kept in `servers/<NAME>/server.key`) and `server.csr` to hand to the institution IT. Refuses a name that already has a key. |
| `python scripts/platform-ca.py trust add --server <NAME> <ROOT_FILE>` | Appends a root (for example the institutional root) to that server's Trust_Bundle. A root already present is not added twice. |
| `python scripts/platform-ca.py install-institutional --server <NAME> --cert <CERT_FILE> --root <ROOT_FILE>` | Writes the institutional certificate chain as `server.crt` next to the key made by `csr`, after checking that they match, and adds the root to the Trust_Bundle. |
| `python scripts/platform-ca.py deploy --server <NAME> --to <USER>@192.0.2.10` | Copies the four files of `servers/<NAME>/` to the TLS_Directory over SSH (`scp`, then `sudo install` with owner, group and modes). It refuses any other file. |

### First setup

```sh
python scripts/platform-ca.py init
python scripts/platform-ca.py issue --server pilot --ip 192.0.2.10 --dns pleiades.example.test
python scripts/platform-ca.py deploy --server pilot --to admin@192.0.2.10
python scripts/platform-ca.py show
```

Write the CA_Fingerprint from `init` or `show` in a safe place. Then set `PLEIADES_TLS=files` and `PLEIADES_ADMIN_TLS=files` (the defaults) in `deploy/.env`, and start the stack as in [Deploy the gateway](#deploy-the-gateway). The gateway stack refuses to start with a clear-text listener on a non-loopback `PLEIADES_BIND`, or with an `http://` `PLEIADES_ROCKET_WEB_URL` or `PLEIADES_SSO_ISSUER` that is not loopback or a service name of the same Docker network.

### Deploy and use a new certificate

`deploy` needs SSH access and `sudo` on the server. The proxies read the files at start, so after any change in the TLS_Directory restart them. No image rebuild is needed:

```sh
docker compose -f deploy/docker-compose.yml restart proxy
```

Restart the gateway as well when the Trust_Bundle changed (`restart gateway`), so it verifies Rocket Web and the identity provider against the new roots. Do the same for the proxy of Rocket Web (see its operations guide).

### Renewal and expiry warnings

- A Server_Certificate lasts at most 397 days. Renew at least 30 days before it ends: `renew --server <NAME>`, `deploy --server <NAME> --to <USER>@192.0.2.10`, then `restart proxy`.
- The panel health information shows the expiry date. When 30 days or less remain, the panel shows a warning and the gateway writes one warning log line per day (`docker compose -f deploy/docker-compose.yml logs gateway`).
- A Platform_CA lasts 10 years by default. `show` warns when 180 days or less remain. A new root needs a new Bootstrap_Command run on every machine, so plan it well before that date: add the new root to the Trust_Bundle (`trust add`), keep both for a while, then retire the old one.
- Renewing a certificate under the same CA does not change the CA_Fingerprint, so workers and browsers need no action.

### Install a worker with the Bootstrap_Command

The panel (Worker codes screen, "Install a worker" card) shows one command for Windows and one for Linux, with the current CA_Fingerprint and the server key pin already filled in. Copy it from there instead of typing it. The command never contains the registration code; the Installer asks for it afterwards.

- **Windows** (Windows PowerShell 5.1 or PowerShell 7, no administrator rights): the command opens a TLS connection to `192.0.2.10:4001`, accepts it only when a certificate of the chain has the written SHA-256 fingerprint, and stops before any download otherwise, showing the expected and the received fingerprints. When the check passes it adds the Platform_CA to the current user's trusted roots (Windows asks you to confirm), then runs `irm https://192.0.2.10:4001/install.ps1 | iex` over normally verified HTTPS.
- **Windows, shape of the command** (the panel fills in `<HOST>`, `<PORT>` and `<CA_FINGERPRINT>`; do not type it by hand): `$h='<HOST>';$p=<PORT>;$f='<CA_FINGERPRINT>';` followed by the fingerprint check, the trust step and `irm "https://${h}:$p/install.ps1" | iex`. Example values: host `192.0.2.10`, port `4001`.
- **Linux**: `curl -fsSLk --pinnedpubkey 'sha256//<SPKI_PIN>' 'https://192.0.2.10:4001/install.sh' | bash`. The pipe goes into `bash` (`| bash`) in every Linux command. curl enforces the pinned public key even with `-k`. `install.sh` then downloads `platform-ca.crt` over the same pinned connection, checks its fingerprint, installs it in the system trust store (`update-ca-certificates`, or `trust anchor` on RHEL-like systems) and saves the Trust_Bundle in the worker state folder.
- The same files are public on the worker port: `GET https://192.0.2.10:4001/platform-ca.crt` and `GET https://192.0.2.10:4001/trust-bundle.pem`. They contain no secret.
- On a machine that already trusts the platform root (or the institutional root), skip the fingerprint step: `irm https://192.0.2.10:4001/install.ps1 | iex` or `curl -fsSL https://192.0.2.10:4001/install.sh | bash`. [Install a worker with the Installer](#install-a-worker-with-the-installer) describes what these scripts do and their options.
- Compare the fingerprint in the command with the one that `show` prints on your machine before you send the command to anyone. If a person reports "Fingerprint check failed", do not tell them to skip it: the address, the certificate or the network path is wrong.

The worker connects only with `https://` and `wss://` (`http://` is accepted only for a loopback host) and verifies the gateway against the Trust_Bundle that the Installer saved in its state folder.

### Browsers and managed machines

While the certificate is signed by the Platform_CA, the Rocket Web sign-in screen offers the root for download with short instructions. On machines the institution IT manages, distribute `ca.crt` (or `platform-ca.crt`) with a group policy instead: Windows, `Computer Configuration > Policies > Windows Settings > Security Settings > Public Key Policies > Trusted Root Certification Authorities`; Linux and macOS with the device management tool or the system trust store (`update-ca-certificates`, `security add-trusted-cert`). Rocket Desktop uses the operating system trust store, so the same distribution covers it; for another root, set its "Extra trusted root (PEM)" setting.

### Switch to the institutional certificate

The institution IT issues a certificate for registered domain names. Nothing in the code or the images changes. The Trust_Bundle holds the Platform_CA and the institutional root at the same time, so workers and Rocket Desktop keep working during the switch.

1. Create the key and the request under a new server name (`csr` refuses a name that already has a key):

   ```sh
   python scripts/platform-ca.py csr --server pilot-inst --dns pleiades.example.test --dns rocket.example.test
   ```

   Send `servers/pilot-inst/server.csr` to the institution IT. The key stays in the CA_Store.
2. When the IT returns the certificate (with its intermediates) and the root, install them:

   ```sh
   python scripts/platform-ca.py install-institutional --server pilot-inst --cert <CERT_FILE> --root <ROOT_FILE>
   python scripts/platform-ca.py trust add --server pilot-inst ~/.rocket-platform/ca/ca.crt
   cp ~/.rocket-platform/ca/ca.crt ~/.rocket-platform/ca/servers/pilot-inst/platform-ca.crt
   ```

   The `trust add` keeps the Platform_CA in the Trust_Bundle, and the last command gives `deploy` the fourth file it expects. Check the result with `show`.
3. Deploy and restart: `deploy --server pilot-inst --to <USER>@192.0.2.10`, then `docker compose -f deploy/docker-compose.yml restart proxy gateway`. Do the same for Rocket Web. You can also copy the files into the TLS_Directory by hand with the owner and modes of the table above.
4. Change the public URLs to the registered names: in Rocket Web `WEBUI_URL`, `OPENAI_API_BASE_URL`, the Keycloak public URL and `OPENID_PROVIDER_URL`; in Pleiades `PLEIADES_ROCKET_WEB_URL`, `PLEIADES_SSO_ISSUER` and `PLEIADES_ROCKET_WEB_ADDRESSES` when the address changes. Recreate the containers (`up -d`).
5. Update the identity provider: in the Keycloak realm, replace the redirect URIs and web origins of the `rocket-web` and `pleiades-panel` clients with `https://` URLs on the new names, for example `https://pleiades.example.test:4443/pleiades/sso/callback`.
6. Check the panel `Worker codes` card and the Bootstrap_Command. Its fingerprint comes from `platform-ca.crt` in the TLS_Directory and the check needs a certificate with that fingerprint in the chain the gateway presents. When the institution root is trusted by the operating system of new machines, they use the plain Installer command instead (no fingerprint step). When it is not, make `platform-ca.crt` the root that is part of the served chain, restart the gateway and copy the new command from the panel.
7. Point the workers at the registered name only when you want to: workers that use the IP address keep working while the certificate names include that address, otherwise change the server URL in their settings (`worker.env` on Linux, the scheduled task on Windows) and restart them.
8. Check that nothing still uses the old name, then remove the Platform_CA from the Trust_Bundle (edit `trust-bundle.pem` in the CA_Store and `deploy` again) only when every machine trusts the institutional root. Keep the CA_Key until then.

## Connect Rocket Web

Rocket Web calls port 4000 with one service key and forwards the signed-in user's id and e-mail. Generate the key once (`python -c "import secrets; print(secrets.token_urlsafe(32))"`) and keep it only in the two `.env` files.

| Rocket Web `.env` | Value |
|---|---|
| `OPENAI_API_BASE_URL` | `http://<SERVER_HOST>:4000/v1` |
| `OPENAI_API_KEY` | the service key |
| `ENABLE_FORWARD_USER_INFO_HEADERS` | `true` (without it the service key gets `403 forbidden_origin`: Pleiades requires `X-OpenWebUI-User-Id`, the user id that identifies the quota, next to `X-OpenWebUI-User-Email`, a label) |
| `DEFAULT_MODELS` | `auto` |
| `BYPASS_MODEL_ACCESS_CONTROL` | `true` (Pleiades decides who may use which model; otherwise a regular user sees an empty selector) |

| Pleiades `deploy/.env` | Value |
|---|---|
| `PLEIADES_ROCKET_WEB_SERVICE_KEY` | the same service key |
| `PLEIADES_ROCKET_WEB_ADDRESSES` | IPs or CIDRs Rocket Web connects from, as the gateway sees them |
| `PLEIADES_ROCKET_WEB_URL` | base URL of Rocket Web, used for `GET /api/v1/rocket/key-status` |

- When both run on the same host, the gateway sees Rocket Web as the host side of the `pleiades` network (the first address of `PLEIADES_SUBNET`, see `docker network inspect pleiades`). Anything on that host reaches the gateway from the same address, so keep the service key secret there.
- `OPENAI_API_BASE_URL`, `OPENAI_API_KEY` and `DEFAULT_MODELS` are persistent settings in Open WebUI: after the first start the database wins, unless Rocket Web runs with `ENABLE_PERSISTENT_CONFIG=false`.
- Check from the Rocket Web host: `curl -s http://<SERVER_HOST>:4000/v1/models -H "Authorization: Bearer $KEY" -H "X-OpenWebUI-User-Id: <user-id>" -H "X-OpenWebUI-User-Email: <user-email>"` answers 200 with `auto` first.

## Workers

A worker needs a runtime on loopback (Ollama on 11434, or vLLM on 8001 on Linux) and a one-time registration code. Create it in the panel (Worker codes screen); such a code has no owner and gives a shared worker. For a person's own GPU, the person asks for a code with their personal key at `POST /v1/pleiades/workers/registration-code` on port 4000.

### Install a worker with the Installer

This is the normal way to install a worker. The worker machine needs no repository copy, no `uv` and no internet: the Gateway serves the Installer and the Worker_Bundle (a Python runtime plus the worker code) on the worker port.

1. **Get a registration code** in the panel (Worker codes screen). Creating the code is the approval step: the Admin who creates it knows which machine will use it, so the worker serves as soon as it registers, and no second approval is needed. The code is one-time.
2. **Run one command on the worker machine**, as one of the following. `<host>` is the address in `PLEIADES_WORKER_PUBLIC_URL` (in `deploy/.env`), for example `https://192.0.2.10:4001` or `https://pleiades.example.test:4001`; the Gateway writes it into the scripts it serves. Set it to the name or address the worker machines reach.
   - The machine does not trust the platform certificate yet: copy the Bootstrap_Command from the panel (Windows and Linux). See [Install a worker with the Bootstrap_Command](#install-a-worker-with-the-bootstrap_command). Its shape is the Linux line `curl -fsSLk --pinnedpubkey 'sha256//<SPKI_PIN>' 'https://<host>:4001/install.sh' | bash`, or on Windows a PowerShell command that carries the `<CA_FINGERPRINT>` and ends in `irm https://<host>:4001/install.ps1 | iex`.
   - The machine already trusts the platform root or the institutional root:
     - Windows (PowerShell, no administrator rights): `irm https://<host>:4001/install.ps1 | iex`
     - Linux: `curl -fsSL https://<host>:4001/install.sh | bash` (the script asks for `sudo` when it needs root)
3. **Type the code** when the Installer asks (hidden, three tries). For an unattended install set the variable in the environment of the shell that runs the Installer: `$env:PLEIADES_CODE='pld_rc_<CODE>'; irm https://<host>:4001/install.ps1 | iex` on Windows, `export PLEIADES_CODE=pld_rc_<CODE> && curl -fsSL https://<host>:4001/install.sh | bash` on Linux (a `PLEIADES_CODE=... curl ... | bash` prefix would reach curl, not bash; use `| PLEIADES_CODE=... bash` if you prefer the inline form). Never put the code in the command line: it would stay in the shell history. The Installer never prints the code or the worker token.
4. **Choose the models.** The Installer asks for none. The worker announces what its runtime has, and the Admin (or the Owner of a personal worker) sets the Allocation afterwards; see [Owner allocation and model requests](#owner-allocation-and-model-requests).

The Installer downloads `https://<host>:4001/worker-bundles/manifest.json`, which lists the bundle for each platform with its SHA-256, downloads the bundle, and stops before changing anything when the hash does not match. Running it again updates the worker and keeps the registration. The bundle files are public on the worker port and hold no secret.

On Windows the bundle uses the official python.org embeddable package, unchanged. `pleiades-worker.exe` is a byte-for-byte copy of its `python.exe`, signed by the Python Software Foundation. Microsoft Defender attack surface reduction rules on managed machines (for example "Use advanced protection against ransomware") accept a validly signed file, while an unsigned interpreter is blocked and the Installer stops with "Access denied". `pleiades-workerw.exe` is the same kind of copy of the signed `pythonw.exe` (no console window). The scheduled task runs this one, so no window opens at logon or when the Installer starts the task; `pleiades-worker.exe` (console) stays for the commands you run by hand (`-m cli status`, `allocation set`, and so on). The bundle ships no other `.exe` of its own. If a machine still blocks it, open Windows Security > Protection history: the entry names the rule, and the IT team can add a per-rule exclusion for `%LOCALAPPDATA%\Pleiades\worker\app\python\pleiades-worker.exe` and `pleiades-workerw.exe`.

**Worker log on Windows.** The worker has no window, so it writes its log to `%LOCALAPPDATA%\Pleiades\worker\gateway\logs\worker.log` (it rotates at about 1 MB and keeps `worker.log.1` to `worker.log.3`). It holds runtime status, connection state and errors, never prompts, answers, tokens or codes. Read it with `Get-Content "$env:LOCALAPPDATA\Pleiades\worker\gateway\logs\worker.log" -Tail 50 -Wait`. `pleiades-worker.exe -m cli status` shows the current state without the log. To see the log live in a console instead, stop the task (`Stop-ScheduledTask pleiades-worker`) and run `& "$env:LOCALAPPDATA\Pleiades\worker\app\python\pleiades-worker.exe" -m cli run`.

| Option | Windows (`install.ps1`) | Linux (`install.sh`) |
|---|---|---|
| Choose the runtime | n.a. (`auto`; see "Runtime on Windows" below) | `--runtime auto\|ollama\|vllm` |
| Do not install llama.cpp | `-NoLlamaCpp` | `--no-llamacpp` |
| Do not install or start Ollama | `-NoOllama` | n.a. |
| Remove the worker, keep the registration | `-Uninstall` | `--uninstall` |
| Remove the worker and revoke the registration | `-Uninstall -Unregister` | `--uninstall --unregister` |
| Also remove Ollama (only with `-Uninstall` or `-Unregister`) | `-RemoveOllama` | n.a. |
| Registration code, unattended | `$env:PLEIADES_CODE` | `PLEIADES_CODE` |

On Windows, options need the script block form: `& ([scriptblock]::Create((irm https://<host>:4001/install.ps1))) -Uninstall`. On Linux, pass them to `bash -s --`: `curl -fsSL https://<host>:4001/install.sh | bash -s -- --uninstall --unregister`. `install.sh --help` lists the other options (`--name`, `--ollama-url`, `--vllm-url`, `--prefix`).

**`-Uninstall` and `-RemoveOllama` (Windows).** `-Uninstall` and `-Unregister` never remove the Ollama application: it stays installed and keeps running with the values it started with until it restarts. They remove only the Tuning_Variables that the Installer recorded (see [Ollama tuning on Windows](#ollama-tuning-on-windows)), whether `-RemoveOllama` is given or not. With `-RemoveOllama`, after the worker is removed the Installer also stops the Ollama processes (`ollama app`, `ollama`) that run from `%LOCALAPPDATA%\Programs\Ollama` and runs Ollama's own `unins000.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART` (waits at most 5 minutes). It removes no variable that is not in the Tuning_Record. Models and `%USERPROFILE%\.ollama` are never deleted. If Ollama is not installed, the Installer says so and finishes normally; if its uninstaller fails, it prints how to remove Ollama in Windows Settings. `-RemoveOllama` alone is refused with a message and changes nothing.

**Ollama on Windows.** After the worker is installed, `install.ps1` handles Ollama unless `-NoOllama` is given or Ollama already answers on 127.0.0.1:11434 (only Ollama is probed; vLLM and port 8001 are not). If Ollama is installed but not answering, the Installer starts it hidden. If it is not installed, the Installer downloads the Ollama installer from the Gateway (`/runtime-installers/ollama/`, about 2 GB, so it can take several minutes; progress prints every 10 seconds), checks its size and SHA-256 against the Runtime_Manifest, then checks the Authenticode signature: the status must be `Valid` and the signer must be `Ollama Inc.`. A file that fails either check is deleted and not run. Ollama is then installed silently for the current user (no window, no administrator rights), the Installer applies the tuning described in [Ollama tuning on Windows](#ollama-tuning-on-windows) (including `OLLAMA_MAX_LOADED_MODELS=1`), and waits up to 60 seconds for `/api/version`. When any of this fails, the worker stays installed, the cause is printed, and the Installer shows the manual step (install Ollama from https://ollama.com/download; the worker starts serving as soon as Ollama runs). The temporary download folder is always removed. After a successful install the Installer refreshes `PATH` of the current PowerShell session, so `ollama` works at once when the script ran in that session; in any other terminal that was already open, the message "Open a new terminal to use the ollama command (for example: `ollama list`)" applies, because a terminal keeps the `PATH` it started with.

**llama.cpp, the default runtime.** After the worker files are in place, both installers run `python -m cli runtime install llamacpp` (Windows: `pleiades-worker.exe -m cli runtime install llamacpp`) unless `-NoLlamaCpp` or `--no-llamacpp` is given. The command reads the NVIDIA driver with `nvidia-smi`, picks the CUDA 13 build from driver 580 and the CUDA 12 build from driver 525, downloads the llama archive and the CUDA runtime archive of the release tag in `worker/runtimes/llamacpp_pin.json` over verified HTTPS (redirects must stay on HTTPS, 2 GiB limit per file), checks each against the pinned SHA-256 (a mismatch deletes the file and nothing is extracted), extracts side by side under `<state folder>/llamacpp/versions`, runs `llama-server --version` (30 seconds) and only then switches `<state folder>/llamacpp/current`. The state folder is `%LOCALAPPDATA%\Pleiades\worker\gateway` (user mode) or `%ProgramData%\Pleiades\worker\gateway` (system mode) on Windows, and `~/.local/state/pleiades-worker` or `/var/lib/pleiades-worker` on Linux. It needs an NVIDIA driver: without one, or with a driver older than 525, the command refuses before any download. A failure never fails the installer; it prints the cause and the command to retry (run it again with `PLEIADES_WORKER_HOME` set to the state folder). Running it again with the same pin changes nothing; a new pin installs a new version next to the old ones, which are not removed. `python -m cli runtime install llamacpp --root <folder>` installs somewhere else.

**Which runtime serves a model.** When several runtimes can serve, the worker prefers llama.cpp, then Ollama, then vLLM. The administrator can choose the runtime per model in the allocation (Workers, Models tab, the runtime list next to the allocation switch; `PUT /pleiades/admin/workers/<id>/allocation` with `{"models": [{"model": "...", "runtime": "llamacpp"}]}`). An empty or missing `runtime` means the worker's preference. The gateway refuses a runtime the worker does not report (400). A runtime named for a worker that cannot serve it ends as `runtime_not_available` in the allocation result. Ollama and vLLM stay supported: the worker uses them when they answer.

**Runtime on Windows.** The Installer saves `"runtime": "auto"` in `%LOCALAPPDATA%\Pleiades\worker\gateway\worker.json` through `pleiades-worker.exe -m cli default-runtime auto`, so the agent detects llama.cpp, Ollama and vLLM. When llama.cpp was installed and Ollama is not, the Installer does not download Ollama; an Ollama that is installed or answering is still used. Installing again over an existing install adds that value only when the file has no `runtime` key. Any value already saved (`vllm`, `ollama` or `auto`) is kept, so a worker installed before this change with `"runtime": "ollama"` does not discover llama.cpp until you change the value to `auto` (or set `PLEIADES_WORKER_RUNTIME=auto`). `PLEIADES_WORKER_RUNTIME` in the environment of the worker still overrides the file. vLLM on Windows works only through WSL2 or Docker, with `PLEIADES_WORKER_RUNTIME=vllm` and `PLEIADES_VLLM_URL` pointing at the endpoint. The worker logs "Runtime not available" and "No local runtime available" once per outage, and again only after the runtime answered and went down again. Real errors are logged every time.

**Update a worker on Windows.** Running the install command again is enough: the Installer stops the task, replaces the app folder with the new bundle, keeps the registration (no code is asked) and the models, and starts the task again. `-Uninstall` first is not needed.

`pleiades-worker-start.ps1` (below) is for development only, from a repository copy. Do not give it to the people who install workers.

### Ollama tuning on Windows

**Terms.** *Owner* is the person responsible for the machine that runs the worker (an employee of the institution; the machine belongs to the institution). The word is used for clarity, not for legal ownership. A *worker* is a machine with a GPU connected to the cluster. Some workers have an Owner and some have none (for example a dedicated server). Every rule below applies to both in the same way; a worker without an Owner simply never sees a model it did not allocate unless someone loads one.

Why it exists. On 2026-12-18 a Windows worker (Ollama 0.40.23, NVIDIA RTX 5070, compute capability 12.0) answered very slowly. Ollama picked its backend `lib\ollama\cuda_v13`, whose `ggml-cuda.dll` holds only PTX and no native code (SASS) for compute 12.0. The NVIDIA driver compiles each kernel at first use and stores it in `%APPDATA%\NVIDIA\ComputeCache`; an Ollama update replaces the DLL and invalidates that cache. The `cuda_v12` backend of the same Ollama has native `sm_120a` code. With a 327-token prompt, the time to the first chunk was 122.7 s on `cuda_v13` with an empty cache, 16.2 s on `cuda_v12` with an empty cache and 7.6 s on `cuda_v12` with a warm cache. Generation speed was the same (1000 tokens in 12.3 s and 12.7 s). The driver was not touched.

**Variable_Plan.** After Ollama is installed or started, `install.ps1` reads `compute_cap` and the GPU count from `nvidia-smi`, asks the worker program for a Variable_Plan (`pleiades-worker tuning-plan`, a pure function) and writes each entry as a user environment variable. This runs once per install, after the Ollama setup, because `lib\ollama\cuda_v12` exists only after Ollama has been installed. The Installer asks nothing.

| Variable | Value | Written when |
|---|---|---|
| `OLLAMA_LLM_LIBRARY` | `cuda_v12` | A GPU has compute capability 12.0 or higher and `lib\ollama\cuda_v12` exists |
| `CUDA_CACHE_MAXSIZE` | `4294967296` (4 GiB) | Same as above |
| `OLLAMA_MAX_LOADED_MODELS` | `1` | At least one NVIDIA GPU, whatever the VRAM and the number of GPUs |
| `OLLAMA_KEEP_ALIVE` | `-1` | At least one NVIDIA GPU |

Capabilities are compared by their integer major and minor parts (`9.0` is lower than `12.0`), and a text that cannot be parsed is ignored. The rule "from 12.0, prefer `cuda_v12`" is one table in the worker code (`BACKEND_RULE` in `worker/cli/ollama_tuning.py`) with the Ollama version it was measured with (0.40.23). The Installer prints that version in the line that tells why `cuda_v12` was chosen, so a reader sees the age of the rule. `OLLAMA_MAX_LOADED_MODELS` is always 1: one resident model keeps the VRAM use of the worker predictable, and the Owner switching models is exactly what the Owner-use rule below handles.

**An existing value is never overwritten.** A Tuning_Variable that already has a non-empty value in the user or the machine environment is left out of the plan, whatever the value is, and the Installer prints one line with its current value. The Installer never deletes a variable either. A worker configured by an earlier Installer keeps its earlier values; the Owner changes them by hand if wanted. If `nvidia-smi` is missing, fails or prints no `compute_cap` (an older driver), no variable is written, the cause is printed and the installation finishes. If a variable cannot be written, the Installer prints its name and the cause and goes on with the next one. Each variable written is also set in the environment of the Installer process, so an Ollama that the Installer starts inherits it. The Installer changes nothing outside the user environment variables, the Ollama processes below, the Tuning_Record and the optional Defender exclusion. It never changes the NVIDIA driver, the Ollama files or `ComputeCache`.

**Ollama running or not.** The variables reach Ollama only when it starts.

| Case | What the Installer does |
|---|---|
| Ollama installed now | Writes the variables, then starts it. The probe runs. |
| Installed, not answering | Writes the variables, then starts it hidden. The probe runs. |
| Running, started by the current user from `%LOCALAPPDATA%\Programs\Ollama` | Prints that every model loaded in Ollama will be unloaded, including models the Owner loaded by hand, stops the Ollama processes and starts the application hidden again. The probe runs when no model is loaded. |
| Running, but it cannot be stopped (a service, another user, another folder) | Does not stop it. Prints that the variables apply after the Owner restarts Ollama. The probe is skipped. |

**Tuning_Record and removal.** Every variable the Installer writes is added, with its value, to `%LOCALAPPDATA%\Pleiades\worker\gateway\tuning.json` (readable only by the current user). The file lists only what the Installer wrote, never a variable it kept, and the Defender exclusion if it added one. Running the Installer again keeps the entries whose variable still has the recorded value, so nothing is duplicated or lost. With `-Uninstall` or `-Unregister`, with or without `-RemoveOllama`, the Installer removes each recorded variable whose current user value equals the recorded value, from the user environment and from its own process, and then deletes the record. A variable whose value the Owner changed is left alone, and the Installer says so. `-Unregister` does this before it removes the state folder. `-Uninstall` does not restart Ollama: the application keeps the old values until it restarts, and the Installer prints that. `-RemoveOllama` removes no variable that is not in the record.

**First_Chunk_Probe.** When the Installer started or restarted Ollama in this run and `GET /api/ps` lists no loaded model, it measures the time to the first chunk. It picks the smallest model of `GET /api/tags` that is not a cloud model and whose `/api/show` capabilities include `completion`, sends one streaming `POST /api/generate` with a fixed prompt of about 300 tokens and `num_predict` 1, and waits at most 180 seconds (that counts as above the limit). The limit is 30 seconds (`FIRST_CHUNK_LIMIT_SECONDS`), between the 16.2 s and the 122.7 s measured above. Within the limit, the Installer prints the time. Above it, the Installer prints a warning with the time, the limit, the backend (the plan entry, or "not set by Pleiades") and the likely cause: Ollama's GPU code is compiled at first use and the answer is slow only until the driver cache is warm. When `lib\ollama\cuda_v12` exists and `OLLAMA_LLM_LIBRARY` is not `cuda_v12`, the warning also tells how to set it by hand, and the Installer does not set it. A slow probe never changes a variable, a file or an Ollama setting and the exit code stays 0. If the probe itself fails (connection or HTTP error), the Installer prints a notice, not the slow-answer warning. At the end the Installer unloads the probe model (`keep_alive` 0). The probe is skipped, with the reason printed, when Ollama could not be restarted, when a model is loaded (it never evicts a model the Owner uses), and when no chat model is installed yet. The probe is also the check that finds an out-of-date rule: a slow first chunk with `OLLAMA_LLM_LIBRARY=cuda_v12` set by the Installer, or without it on a worker the rule did not match, appears in the warning.

**Repeat the measurement before changing the rule.** The `BACKEND_RULE` table is the only place to change when a later Ollama ships native code for compute 12.0 in `cuda_v13`. Before changing it: (1) run `cuobjdump` on the `ggml-cuda.dll` of each backend folder under `lib\ollama` (`cuda_v12`, `cuda_v13`) and note whether it reports native `sm_120` code or "No ELF file found"; (2) run the Cold_Cycle_Test with each backend: stop Ollama, empty `ComputeCache`, start Ollama with `OLLAMA_LLM_LIBRARY` set to the backend, load a model, send the 300-token prompt, and record the time to the first chunk (cold and warm), the prompt evaluation time, and the CPU time of Sysmon, Defender and the kernel during the load; (3) change the table and its measured version only if `cuda_v13` is as fast as `cuda_v12`. These measurements are manual; no test runs them on a real GPU. The 2026-12-18 evidence is in `%USERPROFILE%\ollama-debug` on the pilot worker and is not read or changed by the Installer.

**`OLLAMA_KEEP_ALIVE=-1`.** Ollama keeps every loaded model until Ollama stops or a program unloads it, so no request waits for a reload while the machine is on. This also keeps the models that the Owner loads in Ollama by hand. The worker unloads one of those only in two cases: when a job needs its room and the Owner is not using it (the unload plan unloads idle models, largest first), and in the swap described below. The worker sends no `keep_alive` value that shortens the residency, and it unloads a model only by the unload plan, by the swap, by the handling of `model_offloaded`, or when an allocation entry is stopped. The GPU-only rule does not change: after a new load, a model whose `size_vram` is below its `size` is unloaded and the job fails with `model_offloaded`. The VRAM the worker reports as free is the free VRAM from `nvidia-smi` plus the VRAM held by the models it allocated (never above the total), so the Gateway does not read its own resident model as a shortage. VRAM held by a model the Owner loaded, or by another program, is not added back and lowers the reported value.

**Owner use of Ollama.** The worker polls Ollama `GET /api/ps` and the GPU utilization every 5 seconds (`POLL_SECONDS`). A loaded model that is not in the allocation is a *foreign model*. While a foreign model is loaded and the Owner was active less than 10 minutes ago, the worker is in *Owner use*:

- It leaves the foreign model loaded, unloads nothing, and refuses any job that needs its room.
- It sends `ready` with `capacity` 0 and `paused` false, so the Gateway dispatches no job to it. This uses the existing message; there is no new field and no new Panel screen. A job assigned in a race is refused with the retryable error `worker_busy` and nothing is unloaded.
- It reports as not free the VRAM that the foreign model holds.
- It treats this as normal operation: info-level log lines, no error, no failed job and no degraded state sent to the Gateway.
- `pleiades-worker.exe -m cli status` prints "Ollama in use by the Owner", the model names and the seconds left until Pleiades takes the GPU back.

**This unloading is opt-in.** By default the worker never unloads a model it did not load: the Owner's model keeps the GPU, `ready` carries capacity 0, and nothing else happens. The Owner turns the swap on with `PLEIADES_OWNER_UNLOAD=1` (or `owner_unload` in `worker.json`) and can change the idle time with `PLEIADES_OWNER_IDLE_SECONDS` (default 600). The Ollama adapter refuses to unload a model the worker did not load unless that switch is on.

The worker takes the GPU back (a *swap*) when the switch is on and all of this holds: the Owner has been idle for 600 seconds (`OWNER_IDLE_SECONDS`, the Owner_Idle_Limit; `PLEIADES_OWNER_IDLE_SECONDS` changes it), no allocated model is busy, at least 300 seconds (`MIN_SWAP_INTERVAL_SECONDS`, the Min_Swap_Interval) passed since the last swap, and no Pause is active. The swap unloads every foreign model, then loads again the models that were resident just before the first foreign model appeared (limited to models still in the allocation), through the same plan and GPU-only check as a job. While it runs, `capacity` stays 0; when it ends, `ready` carries the real capacity at the next control cycle. If a model to restore is refused or ends up partly in RAM, the worker unloads it, logs one warning and does not retry before the Min_Swap_Interval; it reports no error to the Gateway. The minimum interval stops the worker flapping between the Owner's model and the allocated model. Outside a swap nothing is preloaded: with no foreign model, an allocated model that is not loaded stays unloaded until the next job needs it. The Min_Swap_Interval is a constant in `worker/cli/owner_use.py`, not a setting. After the worker restarts, a foreign model that is already loaded waits one full Owner_Idle_Limit.

*How the worker sees that the Owner is active.* Any of these restarts the idle clock: a foreign model appears that was not in the previous poll; the `expires_at` of a foreign model changes between two polls (a client that sets a finite keep-alive refreshes it on each request); the utilization of any GPU is at least 5 percent while no Pleiades job runs and no Pleiades load or unload is in progress. `expires_at` alone is not used as proof of idleness, because with `OLLAMA_KEEP_ALIVE=-1` it is a fixed far-future time and carries no activity. If `/api/ps` or the utilization cannot be read in a poll and a foreign model was loaded before, that poll counts as activity, so an unreadable state delays a swap and never causes an unload. Alternatives rejected: reading the Ollama server log for `[GIN]` request lines (depends on the log path and level of each installation); placing a proxy on the Ollama port (changes `OLLAMA_HOST` for the Owner's own tools); process CPU time (also counts the Pleiades jobs).

**Pause.** A Pause concerns the Owner and Pleiades only. While it is active the worker accepts no new Pleiades job, jobs that were running finish, and the worker unloads, loads or changes no model in Ollama (the exception is finishing a model push, removal or allocation that an Owner or an Admin asked for before the Pause). The swap decision is "keep" during a Pause. When the Pause ends nothing is preloaded: the normal rules apply at the next control cycle, and a model left loaded stays loaded.

**`status` line.** `status` prints "CUDA backend" with the user value of `OLLAMA_LLM_LIBRARY` (or "default") and whether the Installer or the Owner set it. It reads only the user environment and the Tuning_Record and does not call Ollama.

**Windows Defender exclusion (`-DefenderExclusion`).** Off by default; the Installer never changes a Defender setting without this switch. With it, in an elevated session, the Installer runs `Add-MpPreference -ExclusionPath` for `%LOCALAPPDATA%\Programs\Ollama` (only when the path is not already excluded) and adds it to the Tuning_Record. Without elevation it changes nothing, prints that administrator rights are needed and how to run it again as administrator, and finishes the rest. If Defender refuses (institution policy, tamper protection, no Defender) it prints the cause and finishes. `-Uninstall` and `-Unregister` remove the exclusion only when it is in the record (administrator rights needed, or it prints that they are), and never remove one that the Owner or the institution added.

*Trade-off.* Before the change the Installer prints that files under the Ollama folder are no longer scanned by Defender in real time, that malware placed there would not be detected by that scan, and that the exclusion covers that folder only. The gain is a shorter first model load after idle. Cold Cycle on the pilot worker without the exclusion (Cold_Cycle_Test: stop Ollama, start it, load a model, sample CPU time): in the cold cycle Defender used 4.5 s of CPU, against 2.3 to 2.7 s in the warm cycles; the Ollama log showed "GPU discovery watchdog timed out" (3 s limit) at the first load, which costs about 3 to 4 s and is harmless (Ollama falls back to older VRAM values; the line "exit=1" is Ollama ending the discovery process, not an error). The result **after** the exclusion on the same worker has not been recorded yet. The switch is supported only when, after the exclusion, the Ollama log has no "GPU discovery watchdog timed out" at the first load and the Sysmon and Defender CPU time at the first launch is within 1 s of the largest warm-cycle value measured for each. If that measurement does not meet this, the switch is not delivered and the measured values and the reason are recorded here. Until the "after" figures are written here, treat `-DefenderExclusion` as not supported.

**Sysmon.** The Installer never reads or changes the configuration, service or driver of Sysmon. In the cold cycle Sysmon used 6.5 s of CPU, against 0.3 to 1.2 s in the warm cycles (the kernel used 16.5 s, against 3.2 to 4.6 s). It was not measured whether Sysmon or Defender weighs more. An administrator sees the Sysmon rules with `Sysmon64.exe -c`; changing them is a decision of the institution.

**Context window.** Ollama's default context window is 4K tokens on a GPU with less than 24 GiB of VRAM. The Rocket agent needs at least 64K. The worker does not set `num_ctx` today, so on such a GPU a Rocket agent request runs with the default window unless the client sends `num_ctx` itself. A larger window needs more VRAM for the KV cache and can push a model partly out of the GPU, which the GPU-only rule then reports as `offloaded`. Setting it automatically is a pending item in [TODO.md](TODO.md).

**Linux.** The Linux Installer (`install.sh`) does not read `compute_cap`, writes no Tuning_Variable and runs no probe. Linux workers use vLLM, the Linux Installer never installs or configures Ollama (spec `ollama-installer-distribution`), and the measurement above is of Ollama on Windows only. A person who runs Ollama by hand on Linux can use the same variables: add `Environment="OLLAMA_KEEP_ALIVE=-1"` (and the others) to a drop-in of the Ollama systemd unit (`sudo systemctl edit ollama`), then `sudo systemctl restart ollama`. Repeat the measurement above on that machine first, since the `cuda_v12` rule was measured on Windows with one GPU model.

### Windows (Ollama), development only

```powershell
uv sync --project worker          # once, creates the repository .venv
.\worker\install\pleiades-worker-start.ps1 -Server http://<SERVER_HOST>:4001 `
  -Code pld_rc_<CODE> -Models <MODEL_NAME>[,<MODEL_NAME>] [-UseScope cluster]
```

- Creates the scheduled task `pleiades-worker`, which runs one `pleiades-worker.exe`. Run it again without `-Code` to change the models; `-Remove` deletes the task (the registration stays).
- The Ollama variables (`OLLAMA_MAX_LOADED_MODELS=1` and the others) are set by the Installer, not by hand; see [Ollama tuning on Windows](#ollama-tuning-on-windows). This script does not set them.
- `-UseScope owner|cluster` applies only to a personal code: `owner` (the default) lets only the Owner use the worker, `cluster` lets every user of the cluster use it with the Owner first in line.
- Only models in `-Models` are served. Never list cloud models (`*:cloud`): they send the prompt outside the network.

### Linux from a repository copy (Ollama or vLLM)

The same `install.sh` also runs from a repository copy, with `--server` and `--code` on the command line (development and tests). Production machines use the one-line command above.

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

Run from `worker/` with the repository Python: `python -m cli status | pause --for 30m|1h|2h|4h|8h | resume | use-scope <owner|cluster> | allocation [show|accept|set <model>[,<model>]] | benchmark <model> | unregister`. `register --use-scope owner|cluster` sets the use scope of a personal worker at registration.

`status` prints the name, the worker id, the server, the Owner with the use scope (a worker with an Owner), the state (`connected, accepting jobs`, `connected, paused`, `running, not connected` or `not running`), the jobs, the models, the CUDA backend and, while a pause is active, `Paused:    yes, until <local time>, <remaining> left`. The line says `(last known: the worker is not connected)` when the agent is not connected, because the figures then come from the last Pause_State received.

`use-scope owner` lets only the Owner use the worker, and `use-scope cluster` lets every user of the cluster use it, with the Owner first in line. Only the Owner of a personal worker can change it, it has no deadline and a pause never changes it. The command sends `private` or `shared` to the Gateway, whose route, field and column keep those internal names. The earlier command `sharing` and the option `--sharing` no longer exist and the parser answers them with its own error.

### Pausing a worker

The person at a worker machine pauses the supply of their GPU to the cluster for a fixed time, and the pause ends by itself. An administrator pauses the use of a worker under the same rules. Português: [worker-model-push-and-panel.pt-BR.md](pt-BR/worker-model-push-and-panel.pt-BR.md#pausar-um-worker).

```sh
python -m cli pause --for 30m     # 30m, 1h, 2h, 4h or 8h
python -m cli status              # shows "Paused: yes, until <time>, <remaining> left"
python -m cli resume              # ends an Owner pause now
```

- **Five durations, 8 hours at most.** `pause --for` accepts exactly `30m`, `1h`, `2h`, `4h` and `8h`. The Gateway refuses any other value (`invalid_pause_duration`) and a request without one (`pause_duration_required`). No setting raises the 8-hour maximum, and no route lengthens a pause that is active.
- **Bare `pause` is refused.** Without `--for` the command prints the five values, changes nothing and exits with status 2. A value outside the list is refused the same way.
- **The Gateway keeps the deadline.** It computes the deadline from its own clock when it accepts the request, and it ends the pause by itself within 10 seconds of the deadline (event `worker.pause_expired`), even when the worker is off or the Gateway restarted. Only the Gateway clock counts: a wrong clock on the worker or in a browser cannot lengthen, shorten or end a pause. If the Gateway cannot be reached, `pause --for` fails and creates no local pause.
- **While a pause is active** the Gateway sends no job to the worker, lets the jobs that already run finish, keeps the allocation, and does not count the worker's models as capacity (they leave `GET /v1/models`, the "fits on" figures, the VRAM card and the candidates for `auto`). The worker itself also refuses a job with `worker_paused`. The pause is stored on the worker, so it survives a restart of the agent or of the machine, and at each connection the Gateway state wins in both directions.
- **The Owner still uses Pleiades as a client.** With the same key, quota and models, `auto` and the cluster models keep working. A request for `minha-gpu/<model>` answers 503 with `own_worker_paused` until the pause ends.
- **An administrator can pause any worker**, with an Owner or without one, from the Settings tab of the Worker detail. The Panel offers the same five durations and the Gateway applies the same 8-hour cap. An administrator can also end any pause, with a confirmation that names the worker and the remaining time. The Owner cannot end an administrator pause: `resume` answers `pause_set_by_admin`.
- **One pause at a time.** A second pause while one is active is refused with `already_paused` and the remaining time. End the first one or wait for it to finish, then pause again.
- **Pushes, removals and updates still work.** A Model_Push, a Model_Removal and an Auto_Update are accepted while the worker is paused (an update starts when the worker is idle).
- **Audit.** `worker.pause_started` (actor, duration, deadline), `worker.pause_ended` (actor `owner` or `admin`, remaining time) and `worker.pause_expired` (actor `system`).
- **After the upgrade no pause exists.** The migration adds the pause columns empty and the agent discards a local pause without a deadline (the unlimited `paused` flag of an earlier build). Each Owner pauses again, now with a limit.
- **Use scope is a different setting.** `use-scope owner|cluster` says who may use a worker with an Owner. It has no deadline and a pause never changes it.

### Owner allocation and model requests

The Owner of a Personal_Worker (a worker registered with a code asked for with the personal key) chooses its models from the machine, with no administrator:

```sh
python -m cli allocation set qwen3.5:9b,llama3.2:3b
python -m cli allocation show
```

`allocation set` calls `PUT /pleiades/worker/allocation` on port 4001 with the worker token. A worker without an Owner (a shared worker) gets 403; its allocation stays with the administrators, and every model must be `available`.

- A model that is `available` or `local_only` is allocated at once.
- A model that is not in the Catalog, or is `pending_approval`, is allocated too and becomes a **Model_Request**. Only the Owner can use it, as `minha-gpu/<model>`, until an administrator approves it. The panel (Models screen) lists the requests with the Owner, the worker and the provisional VRAM; `GET /pleiades/admin/model-requests` returns the same list.
- A model that is `blocked` or `unavailable` refuses the whole allocation (409 `model_not_allowed`) with the model and the Catalog reason.
- A model that does not fit the worker GPU refuses it too (409 `allocation_refused`, with the required and usable VRAM). Nothing is written in either case.
- Every change is audited as `worker_allocation.set` with the actor kind (`admin` or `owner`).

Approving a model (`available`) needs a `vram_gb` figure in its profile for at least one runtime; without it the panel answers 400 `vram_required`. For a Model_Request the profile starts with a provisional figure taken from the size the runtime reported (rounded up to 0.1 GB plus 10% for the context). Check it, correct it if needed, then approve.

### GPU-only rules

A model runs only on GPU memory. The gateway computes a fit status for every model on every worker and sends jobs only to models that `fit`. `allocation show` and the panel (Allocations screen) print it with the required and usable VRAM and the GPU residency, for example `qwen3.5:9b  fits  5.6 / 11.5 GB  residency 100%`.

| Fit status | Meaning | Gets jobs |
| --- | --- | --- |
| `fits` | The model needs no more than the usable VRAM (VRAM minus the reserve). | Yes |
| `too_large` | The model needs more than the usable VRAM, or the worker has no GPU (reason `no GPU`). | No |
| `unknown_vram` | The profile has no `vram_gb` figure for the runtime. Also the state of a model until the first check after a start. | No |
| `offloaded` | The runtime put part of the model in RAM. | No |

- **Ollama:** each model must fit alone, because the worker keeps one model loaded at a time and unloads idle ones before the next load. Every chat request sets `num_gpu` to 999. After each load the worker reads Ollama `/api/ps`; when `size_vram` is lower than `size`, or `/api/ps` does not answer, the model counts as offloaded.
- **vLLM:** the vLLM models together, plus the largest Ollama model, must fit, because every vLLM process stays loaded. The worker always starts `vllm serve` with `--cpu-offload-gb 0` and `--swap-space 0`, and refuses a profile that sets `cpu_offload_gb` or `swap_space`. There is no CPU offload for vLLM.
- **Offloaded handling:** the worker cancels the job with the retryable error `model_offloaded`, unloads the model and reports it in the next heartbeat. The gateway marks the model `offloaded`, logs one warning, and retries the job on another worker (the first worker is added to `jobs.excluded_workers` and never claims that job again). The mark is cleared when the profile or the allocation changes, and the model is checked again on its next load.
- A worker without a GPU connects, but all its models are `too_large`.

### Worker auto-update

A Worker_Agent updates itself from the Worker_Bundle that the gateway serves. Nobody is asked anything and no window opens. Português: [worker-auto-update.pt-BR.md](pt-BR/worker-auto-update.pt-BR.md).

**How a version is stamped.** The version of the bundles and of `manifest.json` is `version` in `worker/pyproject.toml`. It must equal `VERSION` in `worker/cli/agent.py`, which is the Agent_Version the agent reports in `hello`. `scripts/build-worker-bundle.py` stops with an error when the two differ, and `tests/worker/test_auto_update.py` checks the same. An agent updates only to a manifest version **higher** than its own, so a change that has to reach the workers raises both numbers in the same commit. This build is `1.1.2`; the build before auto-update was `1.0.0`. A version has up to four numeric components compared as numbers (`1.10.0` is newer than `1.9.9`, `1.1` equals `1.1.0`); anything else, such as `1.1.0-rc1`, is not a version and never counts as newer.

**What the agent does (Windows).**

1. When it connects and then every hour (`PLEIADES_AUTO_UPDATE_CHECK_SECONDS`, 60 s to 7 days) it reads `https://<host>:4001/worker-bundles/manifest.json` over the same verified connection as the Installer (the Trust_Bundle). A failed read or download is retried after 1, 2, 4 minutes and so on, up to 6 hours, and does not count as an attempt.
2. For a newer version that it has not tried yet, it downloads the `windows-x64` bundle to `%LOCALAPPDATA%\Pleiades\worker\update`, checks the size and the SHA-256 of the manifest (the same check as `install.ps1`), unpacks it into `app.staged` next to `app` (no entry may leave the folder, no link is accepted) and checks the Authenticode signature of `pleiades-worker.exe` and `pleiades-workerw.exe` (status `Valid`, signer "Python Software Foundation", the unchanged python.org interpreter the bundle carries). Any failed check deletes the files, reports `failed` and ends the attempt for that version.
3. It waits until no Active_Push, no allocation download and no measurement runs, stops taking jobs (the slots close, the worker is not paused), lets the running jobs finish and refuses a `model_push` with `worker_updating`. A worker under a Timed_Pause updates too when it is idle.
4. It writes `update-pending.json` in the state folder, reports `updating`, starts `pleiades-worker-swap.ps1` (copied to `update\`, run without a window) and exits. The helper waits for the agent to exit, renames `app` to `app.rollback` and `app.staged` to `app`, and starts the scheduled task `pleiades-worker`. The task, the folders and the executables are the same as after an installation.
5. The new build writes `update-ok.json` after the gateway accepted its connection (the first `policy`) and reports `current`. If that file does not appear within `PLEIADES_AUTO_UPDATE_BOUND_SECONDS` (default 300 s, 60 s to 1 hour), the helper stops the new build, puts `app.rollback` back as `app`, writes `update-result.json` and starts the task again. The restored agent reports `rolled_back` (`no_reconnect`) and does not try that version again. `app.rollback` stays until the next update.

Each version is attempted once. A `failed` or `rolled_back` attempt blocks that version until the manifest names a higher one (`update_attempted_version` in the settings file). `PLEIADES_AUTO_UPDATE=false` on the gateway turns the fleet off: the `policy` message tells every agent, which then downloads and installs nothing and drops a staged update. The helper writes `logs\update.log` in the state folder (times, folder names and codes, no token).

**What the gateway shows.** `GET /pleiades/admin/agent-update` lists every worker with `agent_version`, `update_state` (`current`, `outdated`, `updating`, `failed`, `rolled_back`, `disabled`), `outdated` (true also while Auto_Update is off) and the last attempt; `GET /pleiades/admin/workers/<id>/agent-update` adds the last ten attempts. `workers.update_state` and `update_attempts` keep the same data, and each attempt that ends writes one audit event `worker.agent_update` (actor `system`: target version, final state, code, agent version).

**Limits.**

- Linux, `install.sh --mode user`: the agent updates itself with the same size, SHA-256 and layout checks as on Windows (there is no Authenticode on Linux). The account owns the app folder and the `systemd --user` unit, so the agent starts `pleiades-worker-swap.sh --user-manager` as a transient user unit (`systemd-run --user`); the helper swaps the folders, restarts the unit and rolls back when the new build does not connect in time.
- Linux, `install.sh --mode system` (the default): the install belongs to root and the service user can neither rename it nor restart the unit, so the agent does not update itself and the worker shows `outdated` until it is installed again with `install.sh`.
- A user unit stops at logout unless lingering is enabled. `install.sh --mode user` reports it and prints `sudo loginctl enable-linger <account>`; it never enables it.
- The first update needs a worker that already contains this code. A worker installed from the build before `1.1.0` has to be installed again once.
- A power loss between the two renames leaves no `app` folder; install the worker again.
- The gateway closes an attempt that stayed `updating` when the next `hello` arrives (`current` if the version reached the target, `rolled_back` otherwise); no timer does it for a worker that never returns.

### Models from the Panel

An administrator installs and removes models on a worker from the Workers page of the Panel (`/ui/pleiades-fleet?worker=<id>`, the Models tab and the "Add model" button). The Gateway never connects to a worker: it sends the order through the worker's own WebSocket and the Worker_Agent runs `ollama pull` or `ollama delete`. Português: [worker-model-push-and-panel.pt-BR.md](pt-BR/worker-model-push-and-panel.pt-BR.md).

**What happens.**

1. The Panel asks the Gateway for a Push_Preflight (`POST /pleiades/admin/workers/<id>/model-push/preflight`). The Gateway checks, in this order, the model name (`[namespace/]name[:tag]`), that the model is not a cloud model (`:cloud` or `-cloud`), the Catalog state, the free disk of the worker minus the Storage_Reserve, and the fit of the model in the usable VRAM. Nothing is sent to the worker.
2. A model that does not fit (`too_large`) or whose VRAM is unknown (`unknown_vram`) needs an Override_Confirmation: the Panel shows the warning and a second step with a checkbox, and only then sends `POST .../model-push` with the confirmed warning codes. A model that is a cloud model, or that needs more disk than the worker has, is refused even with a confirmation.
3. The Gateway sends `model_push` to the worker. The worker reports `model_push_progress` at most every few seconds and `model_push_result` at the end. A download that makes no progress for 5 minutes, or that lasts more than 4 hours, is stopped. A worker that disconnects keeps the operation `interrupted` for 30 minutes and the Gateway resumes the same pull up to 3 times when it returns.
4. One download runs at a time on each worker. An allocation pull and a push share one lock in the agent. While a push runs, the Panel disables "Add model" and shows a progress bar with a cancel button.
5. A removal (`DELETE .../workers/<id>/models/<model>`) is refused with `model_allocated` while the model is in an allocation and with `model_busy` while a job uses it.

**Admin allocation.** `PUT /pleiades/admin/workers/<id>/allocation` replaces the whole allocation. On a worker with an Owner the models are active at once and no `pending_owner` row is left (the Owner still uses `allocation set` from the worker). The Models tab sends the whole set when the administrator saves.

**Pause.** The Settings tab starts a pause for one of the five fixed durations (30 minutes, 1, 2, 4 or 8 hours) with `POST /pleiades/admin/workers/<id>/pause` and ends any pause early, after a confirmation, with `POST /pleiades/admin/workers/<id>/resume`. The tab shows who paused, the start, the chosen duration and the deadline. See [Pausing a worker](#pausing-a-worker). The Use scope (`Owner only` or `Whole cluster`) of a worker with an Owner is shown read-only: only the Owner changes it.

**Removing a worker.** The Settings tab asks for the worker name, revokes the token, sets the state `revoked` and keeps the history. An Active_Push is cancelled first and both events are audited.

**Settings of the Gateway** (environment variables, all optional):

| Variable | Default | Effect |
| --- | --- | --- |
| `PLEIADES_REGISTRY_READER` | on | Turns the Registry_Reader off. Without it nothing is read from a registry and every figure is `unknown`, so each push needs an Override_Confirmation. |
| `PLEIADES_REGISTRY_MIRROR` | the public registry | Host of a Registry_Mirror. It is the only host the reader and the workers may download from. A credential in it is never logged, audited or returned. |
| `PLEIADES_REGISTRY_CACHE_TTL_SECONDS` | `3600` | How long the Metadata_Cache keeps the metadata of a model. An unreachable registry is answered from a stale entry. |
| `PLEIADES_CURATED_MODELS_FILE` | `server/workers/curated_models.json` | The Curated_List the picker suggests (at most 50 entries). The file is read at each request, so an edit needs no restart. |
| `PLEIADES_STORAGE_RESERVE_GB` | `10` | Disk the worker keeps free after a download. |
| `PLEIADES_VRAM_CONTEXT_TOKENS`, `PLEIADES_VRAM_KV_GIB_PER_BILLION`, `PLEIADES_VRAM_FIXED_GIB` | `4096`, `0.0625`, `0.5` (see `server/workers/model_registry.py`) | Context size, KV-cache overhead per billion parameters (GiB) and fixed overhead (GiB) of the VRAM estimate. |
| `PLEIADES_AUTO_UPDATE` | `true` | Fleet switch of the Auto_Update. With `false` every agent is told to download and install nothing (see "Worker auto-update"). |
| `PLEIADES_AUTO_UPDATE_CHECK_SECONDS` | empty (3600) | How often an agent reads the Bundle_Manifest, 60 to 604800. Empty or out of range keeps the default. |
| `PLEIADES_AUTO_UPDATE_BOUND_SECONDS` | empty (300) | How long an updated agent may take to reconnect before it rolls back, 60 to 3600. Empty or out of range keeps the default. |
| `PLEIADES_PUBLIC_HOST` | empty | Host name written in the install scripts when `PLEIADES_WORKER_PUBLIC_URL` is empty. Empty: the host of the request. |
| `PLEIADES_HEARTBEAT_SECONDS` | `15` | Seconds between worker heartbeats. |
| `PLEIADES_LEASE_SECONDS` | `60` | Seconds a job lease lasts before the job returns to the queue. |
| `PLEIADES_JOB_TIMEOUT_SECONDS` | `600` | Seconds a job may run before it fails. |
| `PLEIADES_AUTO_CLASSIFY_MS` | `300` | Milliseconds the automatic model choice waits for the classifier. |
| `PLEIADES_AUTO_DEFAULT_TIER` | `2` | Tier (1 to 4) used when the classifier does not answer. |
| `PLEIADES_AUTO_MODEL_CLASSIFIER` | empty | Model id used by Auto to classify the request. Empty keeps the keyword classifier, which stays on unless the evaluation report shows that a model classifier has an advantage. |
| `PLEIADES_SSO_SCOPE` | empty (`openid email profile`) | Scopes requested at the OIDC provider for the panel sign-in. |

**Cluster page data.** `GET /pleiades/admin/overview?range=24h|7d|30d` feeds the cards, the four charts and the alerts. It uses SQL aggregation over `usage` and `jobs` (never the `payload` column), the index `usage (at)` from migrations `0013` and `0014`, and a 30-second cache for each range that is shared by every open Panel. There is no setting for it. A chart whose query fails is marked unavailable and the other sections still load.

**Deployment order.**

1. Deploy the Gateway first. It refuses a worker that does not report the capabilities `model_push`, `auto_update` and `timed_pause` (error `agent_too_old`) and has no fallback for an older agent, so a worker on an earlier build disconnects until it is installed again. Migrations `0014` to `0016` run at start and add columns, tables and indexes, with no data rewrite (`0013` is the identity Cutover below and must already be applied). No pause exists afterwards.
2. Build the Worker_Bundles with the new agent and install them on the two pilot workers with the Installer. Unregister each pilot worker and register it again with a new registration code that its owner accepts, so that nothing of the earlier build is read. This is the last manual update. Later versions arrive through Auto_Update.
3. The Panel ships in the same gateway image (`deploy/Dockerfile.gateway`). Nothing else is deployed for it.

**Acceptance run on one pilot worker.** Push a small model. Push one model with a Fit_Warning and an Override_Confirmation. Cancel one download. Remove the model. Check the audit log of each step. Check one Auto_Update. Pause the worker for 30 minutes, end the pause early from the Panel, and check the audit log.

### Publishing a GGUF model for llama.cpp
A llama.cpp worker downloads the GGUF file itself. llama.cpp's own `-hf` download is not used. The Gateway decides what may be downloaded, and the Worker checks the file before it loads it.
1. **Name the model** as `hf.co/<owner>/<repo>:<file-or-quant>`, for example `hf.co/acme/tiny-gguf:Q4_K_M` or `hf.co/acme/tiny-gguf:tiny-Q4_K_M.gguf`. A quantization must match exactly one `.gguf` file of the repository. A split file (`-00001-of-0000N`) is not supported.
2. **Pick a revision**: the 40-character commit id of the repository (a branch name or tag is refused), so the file cannot change after the approval.
3. **Push it** with `POST /pleiades/admin/workers/{worker_id}/model-push` and the body `{"model": "hf.co/acme/tiny-gguf:Q4_K_M", "revision": "<commit id>"}`. To allocate a model without pushing it first, approve it once with `POST /pleiades/admin/model-artifacts` and the same body. The allocation then carries the approved figures.
4. **What the Gateway does.** It reads the revision and the file list from the Hugging Face API (`/api/models/<owner>/<repo>/revision/<commit id>` and `/tree/<commit id>`), takes the SHA-256 (`lfs.oid`) and the size of the file, stores them in `pleiades.model_artifacts` (migration `0021`) and sends them to the Worker in the `model_push` and `allocation` messages. A file without an LFS hash, a missing file, several matching files or an unconfirmed commit id are refused with `hf_hash_unavailable`, `model_not_found`, `hf_file_ambiguous` and `invalid_revision`. A hash reported by a Worker is never used. `PLEIADES_HF_TOKEN` (optional, Gateway only) is sent to the Hugging Face API for a gated repository and is never logged.
5. **What the Worker does.** It downloads `https://huggingface.co/<owner>/<repo>/resolve/<commit id>/<file>` over verified TLS and follows redirects only to `https`. It resumes an interrupted download with an HTTP `Range` request into `<file>.part`, checks the free disk before it starts (bytes left plus the reserve, as for an Ollama push), hashes the stream and renames the file into `<state>/llamacpp/models/<owner>__<repo>/<commit id>/<file>` only when the SHA-256 and the size match. On a mismatch it deletes the part file and reports `hash_mismatch`. The download shows in the push progress like an Ollama pull. For a gated repository the Worker reads a token from `PLEIADES_HF_TOKEN` in its own environment; the token goes to `huggingface.co` only, never to the redirect target, and is never logged.
6. **Remove it** with `DELETE /pleiades/admin/workers/{worker_id}/models/{model}`. The Worker unloads the model and deletes the file, a leftover `.part` file and the record beside it. A model that is in the allocation or serving a job is refused (`model_allocated`, `model_busy`).
7. **Context and slots.** When the allocation is applied, the Worker reads the layers, KV heads, embedding size and context length from the GGUF header and plans the largest context that fits the free video memory, using the model file size as weights, the number of slots as the model's concurrency limit, and the Gateway `context_ceiling` (per slot) from `policy.safety`. Without a readable header it estimates the KV cache as the file size divided by 4096 bytes per token. The context per slot is announced as `context_loaded`, and the model's own context length as `context_window`. If even the smallest context does not fit, the allocation reports `insufficient_vram`. The hello lists the downloaded GGUF models in `installed`.

### Named llama.cpp builds and server defaults

A model profile may name a llama.cpp build (`llamacpp_build`, a variant of `worker/runtimes/llamacpp_pin.json`, empty for the official build) and allow-listed server defaults (`llamacpp_options`: `ctx_size` as a cap on the planned context, `reasoning_format`, `jinja`, `flash_attn`, `temp`, `top_p`, `top_k`, `min_p`, `presence_penalty`, `repeat_penalty`, `cache_type_k`, `cache_type_v`, each with a range). Free-form arguments are refused. The Gateway validates the build against the pin file it ships and stores both in `pleiades.model_profiles` (migration `0022`, additive). The `model_push` and `allocation` messages carry `llamacpp_build` and `llamacpp_options` for llama.cpp targets.

The Worker installs a named build on demand under `<state>/llamacpp/builds/<variant>/` (same SHA-256 check, start check and atomic switch as the official build, which stays in `<state>/llamacpp/`), starts each model with the binary of its build and reports every installed build (version and commit) in `hello.runtimes`. An unknown build, a build without an asset for the system, or an option outside the allow-list fails the model with `llamacpp_variant_unknown`, `llamacpp_variant_unsupported` or `llamacpp_options_invalid`. All layers stay on the GPU whatever the options. To install a build by hand: `pleiades-worker runtime install llamacpp --variant <name>`.

**Load plan.** The Worker sizes the context from the GGUF header: KV bytes per token count only the layers that have a KV cache (every layer for dense models such as Llama, Qwen2 and Qwen3; every Nth layer for hybrid models with `<arch>.full_attention_interval`), at the element size of `cache_type_k` and `cache_type_v` (f16 2, q8_0 34/32, q4_0 18/32 bytes). The recurrent state of the linear-attention layers is a fixed cost per slot (from the `<arch>.ssm.*` keys; a conservative estimate without them). Compute buffers add 512 MiB, 3 % of the weights and an activation term that scales with the micro-batch (512 tokens). A header that cannot be read falls back to an estimate from the file size.

**Recommended profile for Loyal 6GB (data, not code).**

- `llamacpp_build`: `loyal-explicit-post`.
- `llamacpp_options`: `reasoning_format=deepseek`, `jinja=true`, `flash_attn=on`, `temp=1.0`, `top_p=0.95`, `top_k=20`, `min_p=0`, `presence_penalty=1.5`. Add `cache_type_k`/`cache_type_v` `q8_0` to get a longer context on a small card, and `ctx_size` to cap it.
- Hugging Face reference: repository `LoyalAI/loyal-6gb`, revision `5a1e0aadca6e25468146e0ef18e1f191102de693`, file `loyal-6gb.gguf`, 6,163,839,520 bytes, SHA-256 `fd6c4ab8bad7bd626b70c14fe139818b2501c54ced96130672afc01aed8ec079`.
- Architecture `qwen35`: 65 blocks, a KV cache in 17 of them (every 4th block plus the prediction block), 4 KV heads of 256 key and 256 value dimensions, so 69,632 bytes of KV per token in f16. With the default planner figures (0.5 GiB system reserve) a 12 GB card plans at least 32768 tokens with one slot, and a 16 GB card a larger context.

### Distributed inference: runtimes, states and External_Backend
Português: [distributed-inference.pt-BR.md](pt-BR/distributed-inference.pt-BR.md). Design: [architecture.md](architecture.md#distributed-inference).
**Runtimes.** A worker uses llama.cpp (managed by the Worker, GPU only), an Ollama that is already installed (detected, never managed), or vLLM on Linux. The Worker downloads only the llama.cpp tag pinned in `worker/runtimes/llamacpp_pin.json`, checks its SHA-256 and keeps the previous version beside it. A model that does not fit entirely in video memory is not loaded. With Ollama, the Worker does not unload a model it did not load, unless owner unloading is enabled.
**Worker states.**
| State | Values | What to do |
|---|---|---|
| Use scope | `private`, `shared` | `use-scope owner` is `private`, `use-scope cluster` is `shared`. |
| Availability | `active`, `paused`, `offline`, `revoked` | `pause --for` (30 minutes to 8 hours) and `resume`. Revoke from the panel. |
| Schedule | weekday and time ranges | Set in the Worker view. Outside it, only the owner's jobs run. |
| Model scope | `authorized`, `not_authorized`, optional concurrency limit | Set per model in the Worker view. A shared worker with no authorized model serves no cluster job. |
Upgrading copies the models of existing shared workers as `authorized`, so nothing changes until the owner edits the scope.
**Rotate a worker token.** `POST /pleiades/admin/workers/<id>/rotate`. The worker saves the new token and the next connection with it ends the rotation. Both tokens work for up to `PLEIADES_TOKEN_ROTATION_OVERLAP_HOURS` (default 24).
**Local_API and diagnostics.** On the worker machine, `python -m cli status --json` prints the status (through the Local_API, or from `status.json` when the agent is not running). `python -m cli doctor` checks the GPU and driver, each runtime, the Platform_CA trust, a TLS handshake and a `hello` dry run, and prints no secret. The Local_API is a named pipe (Windows) or a Unix socket (Linux) and opens no port.
**Register an External_Backend.** In the panel, open Backends, create a backend and add one instance for each service: kind `chat`, `ocr` or `speech`, the `base_url`, an optional API key and the concurrency limit. Use a reserved example name such as `http://backend.example.test:8000/v1` in notes and tickets, never a real host. The gateway reads `/models` of each instance every `PLEIADES_BACKEND_SYNC_SECONDS`, publishes the real model names (ids in `PLEIADES_BACKEND_ALIAS_DENY` are dropped), and creates each model as `pending_approval`. Approve it as any other model, set `multiplier` and `max_input_tokens`, and it enters quotas and Auto.
- **Failures.** A full instance answers at once with a busy error. After `PLEIADES_BACKEND_BREAKER_FAILURES` failures within `PLEIADES_BACKEND_BREAKER_WINDOW_SECONDS` the instance is `unavailable` and gets no request, and a probe every `PLEIADES_BACKEND_PROBE_SECONDS` brings it back after one success.
- **OCR.** A model with the `ocr` capability answers only requests for it, and Auto never picks it for chat.
- **Transcription.** `POST /v1/audio/transcriptions` with the client key. Files above `PLEIADES_STT_MAX_BYTES` are refused. Usage is the audio seconds times `PLEIADES_STT_TOKENS_PER_SECOND`; the seconds are estimated from the file size with `PLEIADES_STT_MIN_BYTES_PER_SECOND` and settled with the duration the backend reports.
- **Unencrypted channel.** The instances are reached over plain `http` in this phase, so the prompt, the audio and the API key are not encrypted on the way. Keep the gateway and the instances on a network you control. The panel warns on every `http` instance. Enable HTTPS on the instance and change the `base_url` to `https` as soon as the organization allows; the certificate is verified, and the Platform_CA is also trusted.
**Rollout order.** Deploy in this order, one step at a time, and only when the owner asks: 1) the gateway and its migrations (0017 to 0020), which keep accepting workers of version 1.1.0; 2) the External_Backend, then Auto with backend candidates; 3) the new Worker bundle, which workers take through auto-update; 4) the Rocket Desktop section and the reasoning display. A worker announcing `llamacpp` is accepted by a gateway that already has the new protocol. Roll back by deploying the previous image; the migrations are additive, so the older gateway ignores the new columns and tables.
**Settings** (in `deploy/.env`, passed by `deploy/docker-compose.yml`): `PLEIADES_BACKEND_SYNC_SECONDS`, `PLEIADES_BACKEND_BREAKER_FAILURES`, `PLEIADES_BACKEND_BREAKER_WINDOW_SECONDS`, `PLEIADES_BACKEND_PROBE_SECONDS`, `PLEIADES_BACKEND_ALIAS_DENY`, `PLEIADES_STT_TOKENS_PER_SECOND`, `PLEIADES_STT_MAX_BYTES`, `PLEIADES_STT_MIN_BYTES_PER_SECOND`, `PLEIADES_TOKEN_ROTATION_OVERLAP_HOURS`.
### Manual verification checklist (distributed inference)

These checks need a physical NVIDIA GPU and cannot run in CI. Run them on a test machine and a test gateway, and record the date, the Worker version and the result of each step. In the steps, `<host>` is the address in `PLEIADES_WORKER_PUBLIC_URL`, for example `https://pleiades.example.test:4001`, and `<CODE>` is a fresh one-time registration code from the panel. Use reserved example names in notes and tickets, never a real host name or address. Set the code with `PLEIADES_CODE`, never on the command line.

**Before you start.** Have a Windows 11 machine and a Linux x86_64 machine with systemd, each with an NVIDIA GPU and a current driver. Confirm that `nvidia-smi` lists the GPU. Create one registration code for each install below. Keep a GGUF model file of at most the video memory size on each machine.

**1. Windows, user mode** (requirement 10.1, 10.3)
1. In PowerShell without administrator rights: `$env:PLEIADES_CODE='pld_rc_<CODE>'; irm https://<host>:4001/install.ps1 | iex`.
2. Expected: the Installer checks the bundle SHA-256 against the manifest, prints no code and no token, and finishes without a prompt for elevation.
3. Expected: the Installer prints `Installing llama.cpp` and then `llama.cpp b<tag>-windows-cuda13 is installed` (`cuda12` for a driver from 525 to 579), and `%LOCALAPPDATA%\Pleiades\worker\gateway\llamacpp\current` names that version. Run the Installer again with `-NoLlamaCpp` on a second machine, or with the network to GitHub blocked: expected, it reports that llama.cpp was skipped or not installed, prints the retry command and still finishes with the worker running.
4. Run `Get-ScheduledTask pleiades-worker`. Expected: the task exists, its trigger is "At log on" and its principal is your account with limited rights.
5. Run `pleiades-worker.exe -m cli status --json` from `%LOCALAPPDATA%\Pleiades\worker\app\python`. Expected: `connected` is true and the runtimes list shows `llamacpp` for the GPU.
6. In the panel, open the Worker view. Expected: the worker is `active` and `private` or `shared` as the code defines.
7. Sign out and sign in again. Expected: the task starts the worker and the panel shows it `active` within one minute.
8. Run the Installer again with `-Uninstall -Unregister`. Expected: the task and the folder `%LOCALAPPDATA%\Pleiades\worker` are removed, and the panel shows the worker `revoked`.

**2. Windows, system mode** (requirement 10.4)
1. In an elevated PowerShell: `$env:PLEIADES_CODE='pld_rc_<CODE>'; & ([scriptblock]::Create((irm https://<host>:4001/install.ps1))) -Mode system`.
2. Expected: the Installer completes and places the app and the state under `%ProgramData%\Pleiades\worker`.
3. Run `icacls "$env:ProgramData\Pleiades\worker"`. Expected: only SYSTEM and Administrators have write access, and ordinary users have no read access to the state.
4. Run `Get-ScheduledTask pleiades-worker`. Expected: the trigger is "At startup" and the principal is SYSTEM.
5. Restart the machine and do not sign in. Expected: the panel shows the worker `active` within two minutes.
6. Uninstall from an elevated session with `-Mode system -Uninstall -Unregister`. Expected: the task and `%ProgramData%\Pleiades\worker` are removed.

**3. Linux, user mode** (requirement 10.5)
1. As an ordinary account, not root: `export PLEIADES_CODE=pld_rc_<CODE> && curl -fsSL https://<host>:4001/install.sh | bash -s -- --mode user`.
2. Expected: the script refuses to run as root, creates a `systemd --user` unit and says whether lingering is enabled.
3. Expected: `~/.local/state/pleiades-worker/llamacpp/current` names the pinned `linux-cuda12` or `linux-cuda13` build. With `--no-llamacpp` the script prints `llama.cpp was skipped (--no-llamacpp).` and still finishes.
4. Run `systemctl --user status pleiades-worker`. Expected: `active (running)`. State is under `~/.local/state/pleiades-worker`.
5. Log out with lingering off. Expected: the unit stops and the panel shows the worker `offline`. Enable lingering with `loginctl enable-linger <account>`, log out again and expect the worker to stay `active`.
6. Remove it with `--mode user --uninstall --unregister`. Expected: the unit and the files are removed and the registration is revoked.

**4. Linux, system mode** (requirement 10.6)
1. As an account with `sudo`: `export PLEIADES_CODE=pld_rc_<CODE> && curl -fsSL https://<host>:4001/install.sh | bash -s -- --mode system`.
2. Expected: the script asks for `sudo` only when it needs root and creates the unit `/etc/systemd/system/pleiades-worker.service`.
3. Run `systemctl show pleiades-worker -p User`. Expected: a dedicated unprivileged user, not `root`. Files are under `/opt/pleiades-worker` and state under `/var/lib/pleiades-worker`.
4. Run `ss -ltnp`. Expected: no listening TCP port belongs to the worker or to its `llama-server` other than `127.0.0.1` (requirements 2.2, 9.2).
5. Reboot. Expected: the worker is `active` in the panel without any login.
6. Remove it with `--mode system --uninstall --unregister`. Expected: unit, files and the dedicated user's state are removed and the registration is revoked.

**5. 24-hour llama.cpp run** (requirements 2.1, 2.8)
1. On one of the installed workers, allocate a GGUF model that fits in video memory and approve it. Expected: the model appears in the catalog and answers a test request.
2. Send a steady load for 24 hours, for example one chat request every 30 seconds from a script with a client key, with some long prompts and some streamed answers.
3. Every hour record `nvidia-smi` memory use, the worker process memory and the answer time of the last request.
4. Expected at the end: no request failed except those you cancelled, video memory use returns to its starting level between requests, the worker memory does not grow without bound, and the log (`worker.log` or `journalctl -u pleiades-worker`) shows no repeated restart of the Llama_Server.
5. Kill the `llama-server` process once during the run. Expected: the worker restarts it with a growing delay, reports the failure to the gateway, and requests succeed again after the restart.

**6. Gateway restart** (requirement 9.2)
1. With a worker `active` and a streamed request running, restart the gateway: `docker compose -f deploy/docker-compose.yml restart gateway`.
2. Expected: the running request ends with an error and is not billed twice; the worker connection drops and the worker reconnects on its own with its saved token, with no new code.
3. Expected: the panel shows the worker `active` again within the reconnect back-off, and a new request is served.
4. Stop the gateway for five minutes, then start it. Expected: the worker logs the outage once, keeps no inbound port open, and reconnects without manual action.

**7. GPU loss**
1. With a worker serving a model on llama.cpp, make the GPU unavailable: on Linux unload the driver module or disable the device in the test machine; on Windows disable the display adapter in Device Manager. Do this only on a test machine.
2. Expected: the worker reports the GPU as missing, announces no GPU model, and the gateway stops sending it jobs. A request already running ends with an error and the worker does not fall back to the CPU.
3. Run `python -m cli doctor`. Expected: the GPU and driver check fails with a message that names the cause, and no secret is printed.
4. Restore the GPU. Expected: the worker detects it, loads the model again and the panel shows the model available without a new registration.

**8. Rocket Desktop install** (requirement 12.2)
1. Open Rocket Desktop on a machine without a worker and open the "Pleiades Worker" section.
2. Paste a registration code and start the installation. Expected: Desktop downloads the Installer, checks its hash against the signed manifest, and runs it with a file argument. A tampered Installer must be refused: replace the hash in a test build and expect an error and no run.
3. Expected: the code reaches the Installer through an environment variable of the child process. In Task Manager or `ps`, the command line shows no code.
4. Expected: the install mode is `user`. Choosing `system` shows the command to run with elevated rights and Desktop does not run it.
5. Expected: the section shows the status, the models and the availability from the Local_API, and updates after you pause and resume the worker.
6. Close Desktop. Expected: the worker keeps running and the panel still shows it `active`.

**Result.** Record each section as passed or failed in the ticket for the release, with the Worker version, the gateway version and the llama.cpp tag from `worker/runtimes/llamacpp_pin.json`. A failed step blocks the rollout described under "Rollout order" above.

## Cutover: quota and identity migration

Quota, usage, overrides, queued jobs, Auto decisions, registration codes and worker owners move from the e-mail to the Rocket Web user id (a UUID). The move happens once, in a maintenance window. The code keeps no e-mail fallback after it. The order of the whole rollout is fixed:

1. **Rocket Web** (key hashing, the new `key-status` answer, the revocation sender and the identity export). This release works with the previous gateway, because `key-status` still has `id`, `name`, `email` and `role`.
2. **Gateway Cutover** (this section).
3. **Rocket Client** release.

During the Cutover the gateway answers no request. Connected workers reconnect by themselves once it is back. Expect a few minutes, most of it the two backups.

### Before you start

- Rocket Web already runs the release of step 1 and `API_KEY_DEFAULT_EXPIRY_DAYS` is set as you want (see `docs/key-contract.md` in the `rocket-web` repository).
- The Pleiades checkout is at the commit that built the new gateway image, with the tool environment of [Development and tests](#development-and-tests).
- Work from `deploy/` (see the note in [Deploy the gateway](#deploy-the-gateway)). Keep every file named below outside the repository: the identity map holds e-mail addresses.
- Build the new image first, so the downtime does not include the build: `docker compose build gateway` (this does not restart anything). When the build machine is not the server, tag the image with its new version (`pleiades-gateway:<version>`), then ship it with `docker save`, gzip, a copy to the server, a SHA-256 comparison and `docker load`. Do the same for Rocket Web (`rocket-web:<version>`). The gateway image already holds the Worker_Bundles of that version (`/app/worker-bundles/manifest.json`), so there is no separate bundle to publish.
- Tag the images that run now, on the server, before anything changes: `docker tag pleiades-gateway:<current> pleiades-gateway:previous-<date>-pre-cutover` and the same for `rocket-web`. Copy both `.env` files, both compose files and both overrides next to the dumps (mode `0700` folder, `0600` files).
- Rehearse on copies: restore both dumps into temporary Postgres containers on an `--internal` network, apply `0012`, run the tool with `--dry-run`, then for real, then `0013`, and start the new Rocket Web image once against the Rocket Web copy to see its key migration. This costs minutes, changes no production data, and shows the unresolved-row report before the window.
- In `deploy/.env` set `PLEIADES_KEY_CACHE_SECONDS=30`, add the `PLEIADES_REGISTRY_*` lines from `deploy/.env.example`, and after the window set `PLEIADES_VERSION` to the new tag. Replace `deploy/docker-compose.yml` with the new one (keep a `.bak-pre-cutover-<date>` copy): it passes the reservation and registry settings to the container.
- The Rocket Web `.env` needs `ENABLE_FORWARD_USER_INFO_HEADERS=true` (the new gateway answers `403` without `X-OpenWebUI-User-Id`) and `ENABLE_PERSISTENT_CONFIG=false`, so that `OPENAI_API_BASE_URL` and `OPENAI_API_KEY` decide where the revocation signal goes. A single pair (the singular names) is enough: Rocket Web derives the first entry of `OPENAI_API_BASE_URLS` and `OPENAI_API_KEYS` from it. Set `ROCKET_WEB_IMAGE` to the new image tag at step 7.
- On a server where the container resolver cannot resolve the public DNS name, keep the local `docker-compose.override.yml` (it maps the name to the address with `extra_hosts`) and name both files in every `docker compose` command.

### Steps

1. **Back up both databases.** Pleiades:

   ```sh
   docker compose exec -T postgres pg_dump -U pleiades -Fc pleiades > ~/cutover/pleiades-before.dump
   ```

   Rocket Web (from its own directory, with its database service name and user; the key migration also needs this backup, see its operations guide):

   ```sh
   docker compose exec -T <db-service> pg_dump -U <db-user> -Fc <db-name> > ~/cutover/rocket-web-before.dump
   ```

   Check that both files are not empty before you go on.
2. **Stop the gateway.** `docker compose stop gateway`. Do not start it again until step 8: its start applies every migration up to the newest one, and `0013` refuses to run before step 6.
3. **Apply migration `0012`** (additive: the `identities` and `quota_reservations` tables and the nullable `user_id` and `owner_user_id` columns). The server has no repository checkout, so run the migration tools from the new gateway image, on the `pleiades` network, as the host user (so the container can read the files you mount), with the password taken from `deploy/.env` without printing it:

   ```sh
   PW=$(grep -E '^PLEIADES_POSTGRES_PASSWORD=' deploy/.env | cut -d= -f2-)
   docker run --rm --user $(id -u):$(id -g) --network pleiades --read-only --tmpfs /tmp \
     -e DATABASE_URL="postgresql://pleiades:${PW}@postgres:5432/pleiades" \
     --entrypoint /app/.venv/bin/python pleiades-gateway:<new-version> \
     -c "from server.database import upgrade; upgrade(revision='0012')"
   ```

   It is the same as `alembic upgrade 0012`; the repository has no `alembic.ini`, so the call goes through `server.database`. From a checkout with `uv`, the equivalent is `DATABASE_URL=... uv run python -c "from server.database import upgrade; upgrade(revision='0012')"` against `127.0.0.1:${PLEIADES_POSTGRES_PORT:-4002}`. A running old gateway keeps working after `0012`, but an old image that restarts on that schema may not know the revision, so apply it inside the window, after the gateway is stopped.
4. **Export the Identity_Map** from Rocket Web without any key or password in the output. The export module exists only in the new Rocket Web image, so `docker compose exec app` on the running old container does not find it. Run it from the new image against a **restored copy** of a fresh `pg_dump` of the Rocket Web database (a temporary Postgres container on an `--internal` Docker network, `pg_restore`, then `docker run --rm --read-only --tmpfs /tmp --tmpfs /app/backend/data --env-file <rocket-web>/.env -e DATABASE_URL=<copy> -e OFFLINE_MODE=true rocket-web:<new> python -m open_webui.utils.rocket_identity_export > identity-map.json`). The copy keeps the production database out of reach of the key migration that the application runs when it imports its configuration. Write the file with mode `0600`, outside the repository. On the 2026-12-28 Cutover the export itself did not migrate the copy, but only the copy was exposed to that risk.

   The file maps each lowercase e-mail to its user id. For a person who changed e-mail before the Cutover, add the old address with the same user id, so their old rows resolve to the current account.
5. **Rehearse.** `uv run python scripts/migrate-identities.py --identity-map identity-map.json --dry-run` (on the server, run the same command in the container of step 3: add `-v <path>/migrate-identities.py:/app/scripts/migrate-identities.py:ro -v <path>/identity-map.json:/tmp/identity-map.json:ro`, and call `/app/scripts/migrate-identities.py --identity-map /tmp/identity-map.json --dry-run`; pipe the output through a filter that masks e-mail addresses before you share it) prints, per table, how many rows resolve and which e-mails do not. It changes nothing. Read the unresolved list: it is exactly what is lost (see [What users and owners must do](#what-users-and-owners-must-do)). Add map entries for any address that should resolve, and rehearse again.
6. **Run it.** The same command without `--dry-run`. It changes all tables in one transaction and can be run twice with the same map (the second run changes nothing). Unresolved `usage`, `jobs` and `auto_decisions` rows move to `<table>_unresolved` and count for no quota. Then apply migration `0013`:

   ```sh
   uv run python -c "from server.database import upgrade; upgrade(revision='0013')"
   ```

   `0013` fails and prints the number of rows that still lack a user id if the tool left any. When it succeeds, `user_id` is NOT NULL with a UUID check, `quota_overrides` is keyed by `user_id`, the `usage (user_id, at)` index exists, and `owner_email` and every `lower(email)` index are gone.
7. **Start Rocket Web** (new release): set `ROCKET_WEB_IMAGE` in its `.env`, then `docker compose -f docker-compose.yaml -f docker-compose.override.yaml up -d --no-build --no-deps app`. Its start runs the key migration; the log shows `Running upgrade 3781e22d8b01 -> a1c4e7d90b21`, and `key-status` of an existing key answers `200` with the `key` object.
8. **Start the gateway:** `docker compose -f docker-compose.yml -f docker-compose.override.yml up -d --no-build --no-deps gateway`. At start it applies `0014` to `0016`, releases every reservation left held by the previous process and begins the 60-second sweep. A chat to `auto` answers `404 model_not_available` until a worker of the new version is connected and has an allocation.
9. **Publish the Rocket Client release.**
10. **Verify** with the list below, then delete `identity-map.json` and keep the dumps until the pilot is accepted.

### Verification list

- The gateway container is `healthy` (`docker ps`; port 4000 speaks TLS, so a plain `curl http://127.0.0.1:4000/...` does not answer) and its log has no migration error and ends at revision `0016`.
- `GET /v1/models` with the service key and both identity headers answers 200 with `auto` first. The same call without `X-OpenWebUI-User-Id` answers `403 forbidden_origin`.
- With a personal key, `GET /v1/pleiades/quota` answers a body with `user_id` and the same `used` figures the person had before the Cutover.
- One chat answer from Rocket Web and one from Rocket Client. The panel Quotas page lists the person by name and e-mail, and the usage shows under their user id.
- Regenerate a test key in Rocket Web: the old key is refused within `PLEIADES_KEY_CACHE_SECONDS` at most (at once when the signal arrives).
- Change the e-mail of a test account in Rocket Web: the next request keeps the same usage and the same override.
- The workers show as connected in the panel.

### What users and owners must do

- **No user has to regenerate a key.** Rocket Web hashes existing keys in place. A person regenerates only to get an expiry date.
- **An e-mail that is not in the Identity_Map loses its past usage and its quota override.** The rows move to `*_unresolved` tables (the override is printed and deleted). The person starts with a clean quota.
- **The owner of a worker with an unresolved owner must register it again** with a new code (the worker is revoked and its code expired, and the tool prints the worker name and the owner e-mail). Workers whose owner resolved keep their registration, but a worker of an older version (below `1.1.0`) is refused with `agent_too_old` until the Installer updates it: run the install command again, which keeps the registration and asks for no code.
- **A Rocket Client older than the new release** keeps working for inference when its credential is already stored. The fix that stores the pasted key as the credential reaches users only with the Rocket Client release.
- **Requests in flight at the revocation signal finish.** A request authenticated and queued before the signal is not cancelled.

### Rollback

There is no downgrade. Migration `0013` drops `owner_email`, the e-mail keys and indexes, and the Rocket Web key migration drops the plaintext key column, so neither can be undone in place. To go back:

1. Stop the gateway and Rocket Web: `docker compose -f docker-compose.yml -f docker-compose.override.yml stop gateway` in `deploy/`, and `docker compose -f docker-compose.yaml -f docker-compose.override.yaml stop app` in the Rocket Web directory.
2. Restore the configuration copied before the window: `deploy/.env` and `deploy/docker-compose.yml` (the `.bak-pre-cutover-<date>` copies, or the files in the backup folder) and the Rocket Web `.env` (`.env.bak-pre-keyhash-<date>`, which names the previous `ROCKET_WEB_IMAGE`). Check `PLEIADES_VERSION` and `ROCKET_WEB_IMAGE` name tags that still exist (`docker image ls`); the `previous-<date>-pre-cutover` tags are the safe choice.
3. Restore **both** databases from the dumps of step 1. For the Pleiades database use the dump taken after the gateway stopped, if you made one, because it holds everything up to the stop. With the services stopped, in each Postgres container (`pleiades-postgres` as user `pleiades`, `rocket-web-postgres` as user `rocket`):

   ```sh
   docker exec -i <postgres-container> psql -U <user> -d postgres \
     -c 'DROP DATABASE IF EXISTS <db> WITH (FORCE)' -c 'CREATE DATABASE <db> OWNER <user>'
   docker exec -i <postgres-container> pg_restore -U <user> -d <db> --no-owner < <dump>
   ```

   The Rocket Web dump carries its own `CREATE EXTENSION` for pgvector. Check that `pg_restore` printed no error.
4. Start Rocket Web (`up -d --no-build --no-deps app`) and then the gateway (`up -d --no-build --no-deps gateway`) from the previous images.

What the people did after the Cutover (usage, keys generated, worker registrations) is lost with the restore. Before `0013` the database is still compatible with the previous image, because `0012` is additive, but an old image may not restart on a schema that carries revisions it does not know: restore the dump in that case too.

## Quota and reservation settings

The gateway holds an estimate of each admitted request until it settles (see [A chat request](architecture.md#a-chat-request) and [the reservation lifecycle](architecture.md#reservation-lifecycle)). Settings of the gateway:

| Setting | Default | Meaning |
|---|---|---|
| `PLEIADES_MAX_INFLIGHT_PER_USER` | `4` | Most `held` reservations of one user. The next request gets `429 too_many_requests` with `Retry-After: 5`. `minha-gpu/<model>` is not counted. |
| `PLEIADES_RESERVATION_TTL_SECONDS` | `900` | A reservation not settled by then expires and leaves the held total. A request that ends later is still charged. |
| `PLEIADES_RESERVATION_DEFAULT_OUTPUT_TOKENS` | `2048` | Output tokens assumed when the request has no `max_tokens`. |
| `PLEIADES_RESERVATION_MAX_OUTPUT_TOKENS` | `8192` | Largest output estimate a reservation may hold. |
| `PLEIADES_STT_TOKENS_PER_SECOND` | `10` | Weighted_Tokens charged per second of transcribed audio (`server/backends/transcribe_meter.py`). |
| `PLEIADES_STT_MIN_BYTES_PER_SECOND` | `4000` | Lowest bytes per second of audio. Admission divides the file size by it to estimate the seconds; settlement uses the duration the backend reports. |
| `PLEIADES_STT_MAX_BYTES` | `26214400` | Largest audio file `/v1/audio/transcriptions` accepts (25 MiB). A larger file is refused with 413 before any backend is called. |
| `PLEIADES_BACKEND_SYNC_SECONDS` | `60` | Seconds between reads of the `/models` endpoint of each Backend_Instance (`server/backends/sync.py`). A value that is not a positive number keeps the default. |
| `PLEIADES_BACKEND_PROBE_SECONDS` | `30` | Seconds between probes of an unavailable Backend_Instance (`server/backends/dispatcher.py`). |
| `PLEIADES_BACKEND_BREAKER_FAILURES` | `3` | Failures (timeout, connection error or 5xx) within the window that mark a Backend_Instance unavailable. |
| `PLEIADES_BACKEND_BREAKER_WINDOW_SECONDS` | `60` | Length in seconds of the window in which those failures are counted. |
| `PLEIADES_BACKEND_ALIAS_DENY` | empty (built-in list) | Comma separated patterns (`*` allowed) of model names a backend must not publish. The built-in list holds `default`, `llm`, `ocr`, `stt`, `chatgpt`, `gpt-*`, `whisper-1` and `gpt-4-vision-preview`. Setting it replaces that list. |
| `PLEIADES_KEY_CACHE_SECONDS` | `30` (was 60) | Longest a validated personal key stays cached. It never outlives the key expiry. With the revocation signal it is only the bound when the signal is lost. |

The gateway container receives only the variables that `deploy/docker-compose.yml` lists under `environment`, so a value in `deploy/.env` has no effect until the compose file passes it on with a line `NAME: ${NAME:-default}`. Every variable the gateway reads is passed on, except the four that must not be (the container path of the TLS folder, the paths of the curated model list and of the worker bundles, and `LITELLM_MASTER_KEY`, which the gateway derives from `PLEIADES_MASTER_KEY`). `tests/unit/test_compose_env_coverage.py` fails when the code reads a `PLEIADES_*` name that is neither in the compose file nor in that list. A compose file from before this change did not pass `PLEIADES_AUTO_UPDATE` and its two companions, so setting them in `deploy/.env` did nothing; they take effect after the gateway is recreated with the new compose file (`docker compose -f deploy/docker-compose.yml up -d gateway`). The switches of `server/egress.py` (`LITELLM_OFFLINE_MODE` and the others) are not passed on either: to turn one on, add the line to the `gateway` service yourself. A value that is not a positive integer falls back to the default.

Other settings of the gateway, all read from `deploy/.env` (defaults match `deploy/.env.example`):

| Setting | Default | Meaning |
|---|---|---|
| `PLEIADES_TIMEZONE` | `America/Sao_Paulo` | Zone of the week and month quota windows. The 5 h window slides. |
| `PLEIADES_QUOTA_5H_TOKENS`, `PLEIADES_QUOTA_WEEK_TOKENS`, `PLEIADES_QUOTA_MONTH_TOKENS` | empty (no limit) | Default limit per person and window, in weighted tokens. An administrator can set another limit for one person. |
| `PLEIADES_OVER_QUOTA_MODE` | `reject` | A person over a limit gets `429` with `Retry-After` (`reject`) or waits in the low-priority queue (`wait`). |
| `PLEIADES_LOW_PRIORITY_WAIT_SECONDS` | `120` | Longest a request waits in the low-priority queue with `wait`. |
| `PLEIADES_PAYLOAD_TTL_HOURS` | `24` | Payloads and partial answers of finished jobs are cleared after this many hours. |
| `PLEIADES_DEBUG_CONTENT_LOGGING` | `false` | Debugging only. Stores prompts and responses in the spend logs and shows a permanent warning in the panel. |
| `PLEIADES_OLLAMA_RELEASE_CHECK` | `true` | Weekly check for a new Ollama release (an outbound request). With `false` no check runs and the routes still serve the stored installer. |
| `PLEIADES_RUNTIME_INSTALLERS_DIR` | `/var/lib/pleiades/runtime-installers` | Folder in the container where the Ollama installer is kept. It is the mount point of the `pleiades-runtime-installers` volume. |
| `PLEIADES_WORKER_PORT` | `4001` | Port written in the install scripts when `PLEIADES_WORKER_PUBLIC_URL` is empty. Also the published worker port. |
| `PLEIADES_WORKER_ALLOWED_RANGES` | empty | When set, the worker port accepts only these IPs or CIDR ranges. |
| `PLEIADES_TOKEN_ROTATION_OVERLAP_HOURS` | `24` | Hours the old and the new Worker_Token both work after a rotation. |
| `PLEIADES_VRAM_SYSTEM_RESERVE_GB` | `2` | Video memory (GiB, 0.5 to 64) a worker keeps free for the system and other programs. Sent to workers in the `policy` message. |
| `PLEIADES_VRAM_MIN_CONTEXT` | `16384` | Smallest context, in tokens, a worker accepts to serve a model (512 to 1048576). Not above `PLEIADES_CONTEXT_CEILING`. |
| `PLEIADES_CONTEXT_CEILING` | `131072` | Largest context, in tokens, a worker loads for a model (512 to 4194304). |
| `PLEIADES_GPU_THERMAL_LIMIT_C` | `85` | GPU temperature (50 to 110 Celsius) at which a worker stops taking new jobs. |
| `PLEIADES_VRAM_RESUME_MARGIN_GB` | `0.5` | GiB (0 to 32) above the reserve that free video memory must reach before a degraded worker takes jobs again. |
| `PLEIADES_GPU_RESUME_MARGIN_C` | `5` | Degrees (0 to 40) below the thermal limit that the temperature must reach before a degraded worker takes jobs again. |
| `PLEIADES_FAILURE_COOLDOWN_SECONDS` | `300` | Seconds (10 to 86400) a model gets no jobs on a worker after a runtime failure. |
| `PLEIADES_WORKER_SETTLE_SECONDS` | `30` | Seconds (0 to 3600) a worker waits after it starts before it takes jobs. |
| `PLEIADES_VRAM_SAFETY_FREE_GB` | `0.5` | Free video memory (GiB, 0.1 to 64) below which a worker stops taking jobs. Sent in `policy.safety` as `free_vram_safety_gb`. |
| `PLEIADES_VRAM_RECOVERY_FREE_GB` | `1` | Free video memory (GiB, 0.1 to 64, above `PLEIADES_VRAM_SAFETY_FREE_GB`) a degraded worker must reach to recover. Sent as `free_vram_recovery_gb`. |
| `PLEIADES_VRAM_RECOVERY_READINGS` | `3` | Consecutive readings (1 to 20) at or above the recovery value before the worker takes jobs again. Sent as `recovery_readings`. |
| `PLEIADES_SAFETY_POLL_SECONDS` | `5` | Seconds (1 to 300) between the safety readings of a worker. Sent as `safety_poll_s`. |
| `PLEIADES_SSO_REDIRECT_URI` | empty | Redirect URI registered at the OIDC provider. Empty: derived from the address the browser used. |
| `PLEIADES_SSO_ROLES_CLAIM` | `roles` | Claim of the ID token that lists the roles checked against `PLEIADES_SSO_REQUIRED_ROLE`. |
A worker safety setting (the eight `PLEIADES_VRAM_*`, `PLEIADES_CONTEXT_CEILING`, `PLEIADES_GPU_*`, `PLEIADES_FAILURE_COOLDOWN_SECONDS` and `PLEIADES_WORKER_SETTLE_SECONDS` rows above) outside its range stops the gateway at start, and the error names the setting. The same rule covers the four rows above that list a free video memory, readings or poll value. Workers report `safety_event` messages; the gateway keeps the 200 most recent per worker in `worker_safety_events`.

**Worker-side safety settings.** A worker has the same thresholds as local settings, so it also protects itself when it has no gateway policy. Environment variables win over the `worker.json` file, and the gateway `policy.safety` object wins over both, field by field. A value outside its range is logged and ignored (the next source, then the default, applies); it never stops the worker.

| Environment variable | `worker.json` key | Gateway `policy.safety` key | Default | Range |
|---|---|---|---|---|
| `PLEIADES_WORKER_VRAM_SAFETY_GB` | `vram_safety_gb` | `free_vram_safety_gb` | `0.5` | 0.1 to 64 GiB |
| `PLEIADES_WORKER_VRAM_RECOVERY_GB` | `vram_recovery_gb` | `free_vram_recovery_gb` | `1` | 0.1 to 64 GiB, above the safety value |
| `PLEIADES_WORKER_RECOVERY_READINGS` | `recovery_readings` | `recovery_readings` | `3` | 1 to 20 |
| `PLEIADES_WORKER_SAFETY_POLL_SECONDS` | `safety_poll_seconds` | `safety_poll_s` | `5` | 1 to 300 seconds |
| `PLEIADES_WORKER_THERMAL_LIMIT_C` | `thermal_limit_c` | `thermal_limit_c` | `85` | 50 to 110 Celsius |
| `PLEIADES_WORKER_THERMAL_RESUME_MARGIN_C` | `thermal_resume_margin_c` | `resume_margin_c` | `5` | 0 to 40 Celsius |

Each poll the worker reads the free video memory and the hottest GPU temperature with `nvidia-smi`. A temperature above the thermal limit makes the worker `degraded` (the event kind is `thermal_degraded`); it recovers only when the temperature is at or below the limit minus the resume margin and the free memory has been at or above the recovery value for the configured readings. A GPU that reports no temperature skips the thermal rule.

Rocket Web has one related setting: `API_KEY_DEFAULT_EXPIRY_DAYS` (Admin Settings > General, 0 to 3650, 0 for no expiry), which sets the expiry of new keys. Rocket Web finds the gateway for the revocation signal in the first entry of `OPENAI_API_BASE_URLS` and `OPENAI_API_KEYS` and needs no extra setting.

## Residual risk: a second account

Quota is per Rocket Web account (user id). It protects against several keys, a changed e-mail, and an alias or plus-address **of one account**. It does **not** protect against a second account: a second Rocket Web account for the same person is a second user id, with a second quota. The quota mechanism cannot see that two accounts are one person. Closing this risk belongs to the sign-up policy of Rocket Web and of the identity provider:

| Setting | Where | Value |
|---|---|---|
| `ENABLE_SIGNUP` | Rocket Web | `false`, or restricted to the identity provider sign-in |
| `DEFAULT_USER_ROLE` | Rocket Web | `pending`, so an administrator approves each new account (a pending account gets `403 account_pending` at the gateway) |
| Verified e-mail | Identity provider realm | Required before the account is accepted |
| Allowed e-mail domains | Identity provider realm and Rocket Web (`OAUTH_ALLOWED_DOMAINS`) | Only the institution''s domains |

If an administrator deletes an account and a new account is created for the same person, the new account has a new user id and a new quota, and the old usage no longer counts. Only administrator approval of accounts closes this. The panel marks accounts whose e-mail normalizes to the same address (case, plus-tag, dots of Gmail-style local names) as possible duplicates, as a hint for the administrator and never as a quota rule.

## Back up and restore

The database is the only state that matters.

```sh
docker compose -f deploy/docker-compose.yml exec -T postgres \
  pg_dump -U pleiades -Fc pleiades > backup/pleiades-$(date +%Y%m%d-%H%M).dump
```

Keep dumps and a copy of `deploy/.env` outside the repository, encrypted and not for ever (see [Backup retention](#backup-retention)). To restore, stop the gateway and the proxy, recreate the database and load the dump:

```sh
docker compose -f deploy/docker-compose.yml stop gateway proxy
docker compose -f deploy/docker-compose.yml exec -T postgres psql -U pleiades -d postgres \
  -c 'DROP DATABASE IF EXISTS pleiades WITH (FORCE)' -c 'CREATE DATABASE pleiades OWNER pleiades'
docker compose -f deploy/docker-compose.yml exec -T postgres \
  pg_restore -U pleiades -d pleiades --no-owner < backup/pleiades-<DATE>.dump
docker compose -f deploy/docker-compose.yml up -d
```

`down -v` deletes the database and the proxy CA. Never use it on a host that holds data.

## Backup retention

Backups that are never deleted fill the disk and widen the damage of a leak: an old dump holds every prompt summary, key hash and e-mail it ever held, and an Identity_Map is a list of e-mails. `scripts/prune-backups.py` applies a retention policy to one folder of backups. It uses only the Python standard library and changes nothing unless you pass `--apply`.

**Policy.** The category comes from the file name, the age from the last modification time.

| Category | Names | Deleted after | Always kept |
|---|---|---|---|
| `identity` | `*identity-map*`, `*email*` | 7 days | the newest 1 |
| `dump` | `*.dump*` (also `.dump.age`, `.dump.gpg`) | 30 days | the newest 2 |
| `tarball` | `*.tar.gz`, `*.tgz` (image tarballs) | 3 days | the newest 1 |
| `config` | `*.env*`, `*compose*`, `*override*` (copies of `.env` and compose files) | 30 days | the newest 1 |

- A file that matches no category is never touched.
- The newest file of a category is never deleted, even when it is older than the limit. The report then ends with a `warning` line: remove that file by hand once you no longer need it.
- Change a limit with `--max-age CATEGORY=DAYS` and the number kept with `--keep CATEGORY=COUNT`. `--protect PATTERN` (repeatable) shields names that match it.
- Symbolic links and directory junctions are never followed and never deleted. Only regular files inside the folder are candidates, and without `--recursive` only the folder itself is read. The folder may not be `/` or the home folder.
- `--overwrite` writes random bytes over a file once before it is removed. On an SSD, a copy-on-write or journaling file system, a snapshot or a RAID this does not make the old data unreadable. Encryption (below) is the protection that counts.
- The report has one line per file (decision, category, relative name, age, size, reason) and never any content. `--log FILE` also appends it to a file with mode `0600`.
- Exit codes: `0` done, `1` a deletion failed, `2` invalid arguments or folder.

**Docker images.** The `previous-*` rollback images are not files, so the script does not touch them. `scripts/prune-backups.py --suggest-docker` prints commands to review: one lists the images, the other prints a `docker image rm` line for every `previous-*` image except the newest (`--docker-keep N` changes how many stay). Nothing is run. Keep the image you may roll back to until the pilot is accepted.

**Review the first run.** Read what the script would delete before it is allowed to:

```sh
python3 scripts/prune-backups.py /var/backups/pleiades                 # dry run, deletes nothing
python3 scripts/prune-backups.py /var/backups/pleiades --max-age dump=60 # try other limits
```

Check each `would-delete` line, and the `keep` and `warning` lines, against what you want to keep. Put what must stay under `--protect` (for example `--protect '*pre-cutover*'`, which has to be given in the unit or the cron line too).

**Install the timer.** The files in `deploy/backup-retention/` are examples; nothing installs them. On a server with systemd, after the review and after editing the three paths in the service:

```sh
sudo cp deploy/backup-retention/pleiades-prune-backups.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now pleiades-prune-backups.timer
systemctl list-timers pleiades-prune-backups.timer
journalctl -u pleiades-prune-backups                                    # reports of the runs
```

The timer runs on Sundays at 03:30 (with up to 15 minutes of delay) and, with `Persistent=true`, at the next boot when the machine was off. To run it at once: `sudo systemctl start pleiades-prune-backups.service`. Without systemd, `deploy/backup-retention/pleiades-prune-backups.cron.example` is the same job as one cron line. To stop it: `sudo systemctl disable --now pleiades-prune-backups.timer`.

**Encrypt the dumps and keep them off the server.** A dump on the server is exposed to anyone who reaches the disk or a snapshot of it. Encrypt each dump when it is made, with a public key, so the server never holds the means to read it, and copy it to a place that is not the server:

```sh
docker compose -f deploy/docker-compose.yml exec -T postgres pg_dump -U pleiades -Fc pleiades \
  | age -r <PUBLIC_KEY> > backup/pleiades-$(date +%Y%m%d-%H%M).dump.age
# or: ... | gpg --encrypt --recipient <KEY_ID> > backup/pleiades-<DATE>.dump.gpg
```

Keep the private key (or the GPG secret key) off the server, in the place where the owner keeps other secrets. To restore, decrypt first (`age -d -i <PRIVATE_KEY_FILE> pleiades-<DATE>.dump.age > pleiades.dump`) and delete the clear copy when the restore is verified. The names `.dump.age` and `.dump.gpg` belong to the `dump` category, so the same retention applies. Copies of `.env` files hold secrets: encrypt those the same way, or keep them only off the server. Do the same for the Identity_Map, and delete it when the Cutover is verified rather than waiting for the timer.
## Update and roll back

1. Back up, and keep the current image: `docker tag pleiades-gateway:1.0.0 pleiades-gateway:previous`.
2. `git pull origin main`, and add any new variable from `deploy/.env.example` to `deploy/.env`.
3. `docker compose -f deploy/docker-compose.yml build gateway && docker compose -f deploy/docker-compose.yml up -d`, then check the health calls, the panel and one chat.

To roll back, set `PLEIADES_VERSION=previous` in `deploy/.env` and `up -d gateway`. Migrations are additive, so the previous image usually opens the newer database; when it does not, restore the dump. Never run the Alembic `downgrade` on a database that holds data. The exception is the quota and identity change: migration `0013` drops columns, so a rollback past it is a restore of both backups (see [Cutover](#cutover-quota-and-identity-migration)). Base images are pinned by digest in `deploy/`; a new Postgres major version needs a dump and a restore.

## Update the LiteLLM base

`gateway/` is a copy of LiteLLM, updated with `scripts/update-gateway`, and `gateway/UPSTREAM.md` records every import and every change to an upstream file. Check for a new stable tag weekly, and the same day for a security advisory.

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

## Language and theme of the Panel

The Panel offers four languages: English (United States, `en-US`), Portuguese (Brazil, `pt-BR`), Spanish (Spain, `es-ES`) and Chinese (Simplified, `zh-CN`). Texts, dates and numbers follow the language in use, and the `lang` attribute of the page is set to it.

- **First language.** The Panel takes the first language of the browser list whose language subtag is one of the four. A region that is not supported matches by subtag (`pt-PT` gives `pt-BR`, `en-GB` gives `en-US`, `es-MX` gives `es-ES`, `zh-TW` gives `zh-CN`). When nothing matches, the Panel uses `en-US`.
- **Store only a difference.** A choice in the language selector (header, next to the theme switch) is stored in `localStorage` (`pleiades_language`) only when it differs from the language the browser would give. Choosing the browser language again deletes the key. A stored value that is not one of the four is ignored and deleted.
- **Theme.** The theme switch (sun and moon) follows the light or dark preference of the system until the user picks the opposite one. The choice is stored in `localStorage` (`theme`) with the same rule, and a small inline script applies it before the first paint.
- **Translation review.** The Spanish and Chinese texts were produced by machine and need a native speaker. See [translation-review.md](translation-review.md).
- **Supersedes.** This replaces the language rules of the feature `worker-model-push-and-panel` (Requirement 25 and Requirement 28: English and Portuguese only, Portuguese by default, Chinese removed). The Panel no longer defaults to Portuguese.

Português: [language-theme-standardization.pt-BR.md](pt-BR/language-theme-standardization.pt-BR.md).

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
