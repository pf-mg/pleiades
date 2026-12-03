# Manual test on Windows: Worker with Ollama (and optional vLLM)

This procedure checks the Pleiades Worker on a Windows workstation, against a Server running on the same machine. Run it after changes to the Worker, the runtime adapters or the Server worker routes.

Conventions:

- Commands are PowerShell. Run them from the repository root unless a step says otherwise.
- Values in angle brackets (`<WORKER_TOKEN>`, `<ADMIN_API_KEY>`, `<APPLICATION_KEY>`, `<MODEL_NAME>`) are placeholders. Never paste real secrets into the terminal, into this file or into issue reports.
- Each step lists the expected output and the action to take when the output differs.
- All addresses are loopback (`127.0.0.1`). Nothing in this procedure touches a remote Server.

## 0. Prerequisites

- Windows 10 or 11 with PowerShell 7 (or Windows PowerShell 5.1).
- Ollama for Windows installed, with at least one small model pulled (for example `ollama pull <MODEL_NAME>`).
- Python 3.11+ and `uv` available on `PATH`.
- Docker Desktop, only if you start the Server with Docker Compose (step 2, option A).
- A local `.env` in the repository root, created from `.env.example`, containing `PLEIADES_ADMIN_API_KEY`, `PLEIADES_WORKER_TOKEN`, `PLEIADES_DEMO_APPLICATION_KEY`, `PLEIADES_CREATE_DEMO_APPLICATION=true` and `PLEIADES_DEMO_ALLOWED_MODELS=<MODEL_NAME>`. The file is git-ignored. Do not print it. An older `.env` may still have `PLEIADES_NODE_TOKEN` instead of `PLEIADES_WORKER_TOKEN`; the Server accepts it as a legacy alias, and step 3 shows how to read it.
- `PLEIADES_DEMO_ALLOWED_MODELS` seeds the central model whitelist and the demo application's allowed models, and `PLEIADES_DEMO_APPLICATION_KEY` sets the demo application key. Both take effect only when the Server creates a new database. If you change them, delete the test database (`data\manual-test.db`) before step 2.
- The Worker writes `%APPDATA%\Pleiades\worker-config.json` (worker id, local API secret). If this machine already runs a Worker for a real Server, step 3 points `APPDATA` to a temporary folder for the test session so that file is not overwritten.

Check the tools:

```powershell
ollama --version
python --version
uv --version
```

Expected: a version string from each command.
If different: install the missing tool and open a new terminal so `PATH` is refreshed.

## 1. Start Ollama bound to loopback

If Ollama is already running, skip the restart and only run the two checks below (`/api/tags` and `Get-NetTCPConnection`). The Ollama for Windows default bind is `127.0.0.1:11434`. Otherwise, stop any running Ollama instance (tray icon, Quit), then start it bound to loopback only:

```powershell
$env:OLLAMA_HOST = "127.0.0.1:11434"
Start-Process -FilePath ollama -ArgumentList "serve" -WindowStyle Hidden
Start-Sleep -Seconds 3
Invoke-RestMethod http://127.0.0.1:11434/api/tags | ConvertTo-Json -Depth 4
```

Expected: JSON with a `models` array that includes `<MODEL_NAME>`.

Confirm the listener is loopback only:

```powershell
Get-NetTCPConnection -LocalPort 11434 -State Listen | Select-Object LocalAddress, LocalPort
```

Expected: only `127.0.0.1` in `LocalAddress`.
If different:

- `LocalAddress` is `0.0.0.0` or `::`: Ollama is exposed on the network. Quit it, make sure `OLLAMA_HOST` is set as above in the same terminal, and start it again. The Worker will report the runtime as unsafe while this is the case.
- Connection refused: Ollama did not start. Run `ollama serve` in the foreground and read the error.
- Empty `models`: run `ollama pull <MODEL_NAME>`.

## 2. Start a local Server

Option A, Docker Compose:

```powershell
docker compose up -d --build redis pleiades-server
Invoke-RestMethod http://127.0.0.1:8000/health
```

Option B, uv (no Docker):

```powershell
uv venv --allow-existing
uv pip install -r pleiades-server/requirements.txt
$env:PYTHONPATH = "pleiades-server"
$env:PLEIADES_DB_PATH = "$PWD\data\manual-test.db"
Start-Process -FilePath uv -ArgumentList "run","uvicorn","app.main:app","--host","127.0.0.1","--port","8000" -WindowStyle Hidden
Start-Sleep -Seconds 5
Invoke-RestMethod http://127.0.0.1:8000/health
```

If you use option B, run the server from an environment where `.env` is readable (the Server reads `.env` from the working directory).

Expected: `ok` is `True` and `component` is `pleiades-server`.
If different:

- Connection refused: wait a few seconds and retry. Then check `docker compose logs pleiades-server` (option A) or run uvicorn in the foreground (option B).
- Port 8000 in use: stop the other process, or change the port and set `PLEIADES_API_URL` to match in step 3.

## 3. Configure the Worker through environment variables

Load the Worker token from the local `.env` into the current session only, without printing it or leaving it in the command history:

```powershell
$line = Select-String -Path .\.env -Pattern '^PLEIADES_(WORKER|NODE)_TOKEN=' | Select-Object -First 1
$env:PLEIADES_WORKER_TOKEN = ($line.Line -split '=', 2)[1].Trim()
Remove-Variable line

$env:PLEIADES_API_URL = "http://127.0.0.1:8000"
$env:OLLAMA_URL = "http://127.0.0.1:11434"
$env:PLEIADES_WORKER_RUNTIME = "auto"
$env:WORKER_NAME = "manual-test-worker"
# The Worker shares no model by default. Share only the test model:
$env:PLEIADES_ALLOWED_MODELS = "<MODEL_NAME>"
# Optional: keep the Worker's local config away from a real Worker's config.
$env:APPDATA = "$env:TEMP\pleiades-manual-appdata"
```

Check that the variables are set, without showing the token value:

```powershell
[bool]$env:PLEIADES_WORKER_TOKEN
$env:PLEIADES_API_URL
$env:PLEIADES_WORKER_RUNTIME
```

Expected: `True`, `http://127.0.0.1:8000`, `auto`.
If different: `False` means `.env` has no `PLEIADES_WORKER_TOKEN` line. Add it to `.env` with an editor (not through the terminal) and repeat.

Valid values for `PLEIADES_WORKER_RUNTIME` are `auto`, `ollama` and `vllm`. Any other value stops the Worker at startup with a message that lists the accepted values.

## 4. Start the Worker

Install the Worker dependencies, then start it. Keep this terminal open and use a second terminal for the checks (set `$env:PLEIADES_ADMIN_API_KEY` there as shown in step 5).

```powershell
uv venv --allow-existing
uv pip install -r pleiades-worker/requirements.txt
$env:PYTHONPATH = "pleiades-worker"
uv run python -m app.headless 2>&1 | Tee-Object -FilePath .\data\worker-manual-test.log
```

Expected: the process stays in the foreground, Uvicorn reports it is listening on `127.0.0.1:7842`, and no traceback appears. The log file is under `data/` and is git-ignored. Delete it after the test. Typical lines, in order:

```text
Runtime ollama answered the probe and was activated (N models)
Runtime not available: vllm at http://127.0.0.1:8001 (connection_error)
HTTP Request: POST http://127.0.0.1:8000/worker/register "HTTP/1.1 200 OK"
INFO:     Uvicorn running on http://127.0.0.1:7842 (Press CTRL+C to quit)
HTTP Request: POST http://127.0.0.1:8000/worker/heartbeat "HTTP/1.1 200 OK"
```

`HTTP Request:` lines show only method, URL and status. The probe lines repeat on every heartbeat.
If different:

- `Invalid PLEIADES_WORKER_RUNTIME=...`: fix the value (step 3).
- `401`/`403` from the Server on registration: the Worker token differs from the Server's `PLEIADES_WORKER_TOKEN`. Check that both read the same `.env`, then restart the Server and the Worker.
- Connection error to the Server: confirm step 2 and `PLEIADES_API_URL`.
- `ModuleNotFoundError: app`: `PYTHONPATH` is not set in this terminal.

## 5. Verify registration

In the second terminal, read the admin key from `.env` without printing it:

```powershell
$line = Select-String -Path .\.env -Pattern '^PLEIADES_ADMIN_API_KEY=' | Select-Object -First 1
$env:PLEIADES_ADMIN_API_KEY = ($line.Line -split '=', 2)[1].Trim()
Remove-Variable line

$headers = @{ Authorization = "Bearer $env:PLEIADES_ADMIN_API_KEY" }
Invoke-RestMethod http://127.0.0.1:8000/admin/workers -Headers $headers | ConvertTo-Json -Depth 6
```

Expected: `data` contains one worker named `manual-test-worker`, with a `worker_id` (and the same value under `node_id` during the Transition_Period), a recent `last_heartbeat_at`, `ollama_safe_to_use` set to `True` and, without vLLM, `vllm_safe_to_use` set to `False`.
If different:

- `data` is empty: the Worker did not register. Read the Worker log from step 4.
- The safety flag is `False`: Ollama is not bound to loopback or the security check failed. Go back to step 1 and read the security warnings in the Worker log.
- `404` on `/admin/workers`: the Server is running an older version. Check `/admin/nodes` instead, and update the Server.
- `401`: the admin key is wrong.

## 6. Verify runtime detection and the model list with runtime tags

```powershell
(Invoke-RestMethod http://127.0.0.1:8000/admin/models/detected -Headers $headers) | ConvertTo-Json -Depth 6
```

Expected: every model pulled in Ollama appears once, and each entry has `"runtime": "ollama"` and `"runtimes": ["ollama"]`. If vLLM is not running, no entry has `vllm`. Only the shared model (`<MODEL_NAME>`) has `locally_shared` set to `True`, and it has `available_for_inference` set to `True` when it is in the central whitelist.

Check the Worker log in the first terminal. Expected: `Runtime ollama answered the probe and was activated (N models)` and `Runtime not available: vllm at http://127.0.0.1:8001 (connection_error)` (see step 10 for what that line must and must not contain).

If different:

- `locally_shared` is `False` for every model: the Worker is not sharing models. Set `$env:PLEIADES_ALLOWED_MODELS = "<MODEL_NAME>"` (or `$env:PLEIADES_SHARE_ALL_MODELS = "true"`), and restart the Worker.
- The model list is empty: the Worker did not reach Ollama. Read the Worker log and check step 1.
- The model is listed without a runtime tag: the Server is running an older version, or the database was not migrated. Restart the Server and check its log.
- The model is listed but is not available to applications: it is not in the central model whitelist. Check `GET /admin/models/available`, and add it if needed:

  ```powershell
  $wl = @{ model_name = "<MODEL_NAME>"; status = "approved" } | ConvertTo-Json
  Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/admin/models/whitelist -Headers $headers -ContentType "application/json" -Body $wl
  ```

  The demo application also needs the model in its allowed models, which the Server seeds from `PLEIADES_DEMO_ALLOWED_MODELS` (see step 0).

## 7. Run one chat completion

The chat route needs an application key, not the admin key. With `PLEIADES_CREATE_DEMO_APPLICATION=true`, the Server creates a demo application. Read its key from `.env` without printing it:

```powershell
$line = Select-String -Path .\.env -Pattern '^PLEIADES_DEMO_APPLICATION_KEY=' | Select-Object -First 1
$appHeaders = @{ Authorization = "Bearer " + ($line.Line -split '=', 2)[1].Trim() }
Remove-Variable line

$body = @{
  model    = "<MODEL_NAME>"
  messages = @(@{ role = "user"; content = "Reply with the single word: ok" })
} | ConvertTo-Json -Depth 4

Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/v1/chat/completions `
  -Headers $appHeaders -ContentType "application/json" -Body $body -TimeoutSec 180 |
  ConvertTo-Json -Depth 6
```

Expected: HTTP 200 with a `chat.completion` JSON. `pleiades.worker_id` is the Worker from step 5. With the default privacy settings, `choices[0].message.content` is `REDACTED` and `pleiades.redacted` is `True`: the Server neither stores nor returns response text. The first call can take a minute or more while Ollama loads the model. To see the answer text in a test, start the Server with both `PLEIADES_STORE_RESPONSES=true` and `PLEIADES_DISPLAY_RESPONSES=true`, and turn them off again afterwards.
If different:

- `model_not_authorized` or a similar error: the model is not shared by the Worker, not in the central whitelist, or not in the demo application's allowed models (`PLEIADES_DEMO_ALLOWED_MODELS`). Fix the one that applies.
- `no_worker_available` or a similar error: the Worker is not sending heartbeats. Check step 5.
- `runtime_unavailable`: Ollama stopped answering. Check step 1.
- `runtime_timeout`: the model took too long. Use a smaller model or raise `PLEIADES_OLLAMA_TIMEOUT_SECONDS`.
- `model_unavailable` (HTTP 503) with "no active and safe worker": the model is approved but no active Worker shares it on a safe runtime. Check steps 5 and 6.
- `401`: the application key is wrong, or the test database was created with a different `PLEIADES_DEMO_APPLICATION_KEY`. Stop the Server, delete `data\manual-test.db` and start it again.

Confirm that the job did not store prompt text (the defaults are off):

```powershell
(Invoke-RestMethod http://127.0.0.1:8000/admin/jobs -Headers $headers).data | Select-Object -First 1 | ConvertTo-Json -Depth 4
```

Expected: job metadata with `status` set to `success`, `input_size_chars` and `output_size_chars` greater than 0, and `prompt`, `response`, `file_text` and `raw_payload` all set to `REDACTED`.

## 8. Check that the old variable names still work

Stop the Worker (Ctrl+C in the first terminal). Replace the new names with the legacy ones and start it again:

```powershell
$env:PLEIADES_NODE_TOKEN = $env:PLEIADES_WORKER_TOKEN
$env:NODE_NAME = "manual-test-legacy"
Remove-Item Env:PLEIADES_WORKER_TOKEN
Remove-Item Env:WORKER_NAME

uv run python -m app.headless 2>&1 | Tee-Object -FilePath .\data\worker-manual-test-legacy.log
```

Expected:

- The Worker starts and registers as `manual-test-legacy`. It keeps the same `worker_id` (read from `worker-config.json`), so `GET /admin/workers` shows one entry whose name changed.
- The log contains a warning in this form, naming only the new variable: `Deprecated environment variable in use; set PLEIADES_WORKER_TOKEN instead` (and the same for `WORKER_NAME`).
- The log does not contain the token value.

If different:

- No warning and the Worker registers: the aliases were removed or the new variable was still set. Check `Get-ChildItem Env:PLEIADES_*`.
- The Worker registers as `pleiades-worker-local` or uses a placeholder token: the legacy names are not read. This is a defect in `pleiades-worker/app/config.py`.
- The token value appears in the log: this is a security defect. Stop and report it without pasting the log.

Check the log without printing secrets:

```powershell
Select-String -Path .\data\worker-manual-test-legacy.log -Pattern 'Deprecated'
```

Then stop the Worker and restore the new names:

```powershell
$env:PLEIADES_WORKER_TOKEN = $env:PLEIADES_NODE_TOKEN
$env:WORKER_NAME = "manual-test-worker"
Remove-Item Env:PLEIADES_NODE_TOKEN
Remove-Item Env:NODE_NAME
```

## 9. Scenario: Ollama stopped

With the Worker running (new names), stop Ollama:

```powershell
Get-Process ollama* -ErrorAction SilentlyContinue | Stop-Process -Force
```

If you do not want to stop Ollama (for example, other tools use it), simulate the outage instead: stop the Worker, point it to a port where nothing listens, and start it again:

```powershell
$env:OLLAMA_URL = "http://127.0.0.1:11999"
uv run python -m app.headless 2>&1 | Tee-Object -FilePath .\data\worker-manual-test-noollama.log
```

The simulation covers the outage checks below, but not the recovery without a restart. Restore `$env:OLLAMA_URL = "http://127.0.0.1:11434"` afterwards.

Wait for at least two heartbeat intervals (the default is 15 seconds), then check the Worker and the models:

```powershell
Start-Sleep -Seconds 35
Invoke-RestMethod http://127.0.0.1:8000/admin/workers -Headers $headers | ConvertTo-Json -Depth 6
Invoke-RestMethod http://127.0.0.1:8000/admin/models/detected -Headers $headers | ConvertTo-Json -Depth 6
```

Expected:

- The Worker stays running and registered. It does not crash.
- `GET /admin/workers` shows `ollama_safe_to_use` set to `False`.
- The `ollama` models are removed from the Server at the next heartbeat, because the Worker no longer announces them. `GET /admin/models/detected` no longer lists them, and `GET /admin/models/available` returns an empty `data`.
- The Worker log shows `No local runtime available; probed: ollama at http://127.0.0.1:11434 (ConnectError); vllm at http://127.0.0.1:8001 (connection_error). Will retry on next heartbeat.` on each heartbeat, without a traceback that ends the process.
- A chat request (step 7) fails at once with HTTP 503 `model_unavailable` ("no active and safe worker"), not with a hang, and the message does not contain the prompt.

Start Ollama again (step 1) and wait for one or two heartbeats.

Expected: the models are announced again, reappear with the `ollama` tag, and the chat request works again, without restarting the Worker.
If different:

- The Worker exits: report it, with the last lines of the log.
- The models do not return after Ollama is back: the runtime is not re-probed on heartbeat. Report it, with the log.

## 10. Scenario: vLLM absent

With `PLEIADES_WORKER_RUNTIME=auto` and nothing listening on port 8001, the state from steps 4 to 7 already covers this scenario. Confirm it explicitly:

```powershell
Get-NetTCPConnection -LocalPort 8001 -State Listen -ErrorAction SilentlyContinue
```

Expected: no output, so nothing listens on port 8001.

Expected behavior:

- The Worker starts and registers. The vLLM probe fails without stopping startup.
- The Worker log has the line `Runtime not available: vllm at http://127.0.0.1:8001 (connection_error)` on each probe. It does not contain a traceback, a prompt or an API key.
- No model has the tag `vllm`, and Ollama models keep working.

Now force the vLLM-only mode and confirm that the failure is clear:

```powershell
$env:PLEIADES_WORKER_RUNTIME = "vllm"
uv run python -m app.headless
```

Expected: the Worker does not crash, does not probe Ollama, and registers with an empty model list. On each heartbeat it logs:

```text
No local runtime available; probed: vllm at http://127.0.0.1:8001 (connection_error). Will retry on next heartbeat.
vLLM runs on Windows only through WSL2 or Docker; make sure the endpoint is reachable.
```

On the next heartbeat, the Server removes the models that the Worker no longer announces, for each runtime. With `PLEIADES_WORKER_RUNTIME=vllm` and no vLLM running, the Worker announces no models, so `GET /admin/models/detected` shows no models for this Worker. Check it after one or two heartbeats. Stop the Worker with Ctrl+C, then restore `$env:PLEIADES_WORKER_RUNTIME = "auto"`.
If different: a traceback at startup, a model of this Worker still listed by `GET /admin/models/detected` after two heartbeats, `GET /admin/models/available` still offering an `ollama` model, or an `api/tags` request in the log while the mode is `vllm`, are defects. Report them.

Also check the validation of the mode value:

```powershell
$env:PLEIADES_WORKER_RUNTIME = "invalid"
uv run python -m app.headless
$env:PLEIADES_WORKER_RUNTIME = "auto"
```

Expected: the Worker exits at startup, before it registers or opens port 7842. The output ends with a configuration `ValidationError` that contains `Invalid PLEIADES_WORKER_RUNTIME='invalid'. Accepted values: auto, ollama, vllm`. The traceback above that line is the normal output for a configuration error.

## 11. What to observe in the logs

Read the Worker log (`data\worker-manual-test.log`) and the Server log (`docker compose logs pleiades-server`, or the uvicorn terminal). The following must hold throughout the procedure:

| Check | Expected |
| --- | --- |
| Runtime detection | One line per probed runtime, with the result (activated or not answering) |
| Registration | One registration per Worker start, and heartbeats at the configured interval |
| Deprecation | Warnings appear only when legacy names are used (step 8), and name only the new variable |
| Secrets | No Worker token, admin key, application key or `PLEIADES_VLLM_API_KEY` value in any line |
| Prompts and responses | No prompt or response text (`PLEIADES_LOG_PROMPTS` and `PLEIADES_LOG_RESPONSES` are `false` by default) |
| Errors | `runtime_unavailable` or `runtime_timeout` messages without a traceback that stops the Worker |
| Security | Warnings from the security check when a runtime is bound outside loopback |

A quick scan for leaked values (reads the variable, prints only matches by line number):

```powershell
Select-String -Path .\data\worker-manual-test*.log -SimpleMatch -Pattern $env:PLEIADES_WORKER_TOKEN | Select-Object Path, LineNumber
```

Expected: no output.
If different: a token leaked into a log. Rotate the credential (see `docs/credential-rotation.md`) and report the defect without pasting the line.

## 12. Optional: vLLM in WSL2 or Docker

vLLM does not run natively on Windows. Use WSL2 (with a GPU-enabled distribution) or Docker Desktop with GPU support. The server must listen on port 8001 and must be reachable from Windows at `127.0.0.1:8001` only.

WSL2 example (run inside the distribution):

```bash
export VLLM_API_KEY="<VLLM_API_KEY>"   # set it from a secret file, not typed in a shared session
vllm serve <MODEL_NAME> --host 127.0.0.1 --port 8001 --api-key "$VLLM_API_KEY"
```

Docker example (publishes only on host loopback):

```powershell
docker run --rm --gpus all -p 127.0.0.1:8001:8000 -e VLLM_API_KEY vllm/vllm-openai:latest --model <MODEL_NAME> --api-key $env:VLLM_API_KEY
```

Set the key in the Worker session. Take the value from your secret store, not from the command line:

```powershell
$env:PLEIADES_VLLM_URL = "http://127.0.0.1:8001"
$env:PLEIADES_VLLM_API_KEY = "<VLLM_API_KEY>"
$env:PLEIADES_WORKER_RUNTIME = "auto"
```

Start the Worker again (step 4) and check `GET /admin/workers` and `GET /admin/models/detected`.

Expected security report for vLLM:

- With a key configured on both sides and the listener on loopback: vLLM is reported as safe to use, with no warnings. Its models appear with the tag `vllm`.
- Without `--api-key` on the vLLM side: the report contains the warning `vllm_no_api_key`. In the default warn-only mode the runtime stays usable. With strict mode (`PLEIADES_STRICT_LOCAL_OLLAMA=true` applied to vLLM as described in `docs/architecture.md`), the runtime is marked not safe and its models are not offered.
- Wrong key on the Worker side: the runtime is unavailable with reason `vllm_auth_failed`, and the log shows a warning without the key.
- A model served by both runtimes appears once. The runtime that wins follows `PLEIADES_WORKER_RUNTIME_PREFERENCE` (default `ollama,vllm`), and the log notes the duplicate.

If different:

- vLLM models are missing: check `Invoke-RestMethod http://127.0.0.1:8001/v1/models -Headers @{ Authorization = "Bearer $env:PLEIADES_VLLM_API_KEY" }`. Expected: a `data` array with the served model id.
- The listener is not loopback (WSL2 with a network-visible bind, or Docker published on all interfaces): restart it with the loopback-only options above.

## 13. Stop and clean up

Stop the Worker with Ctrl+C in its terminal. Then stop the Server (and Ollama, only if you started it in step 1), and clear the session variables:

```powershell
# Server, option A
docker compose down
# Server, option B (stops only the process listening on port 8000)
Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess }
# Ollama, only if you started it in step 1
Get-Process ollama* -ErrorAction SilentlyContinue | Stop-Process -Force

Remove-Item Env:PLEIADES_WORKER_TOKEN, Env:PLEIADES_ADMIN_API_KEY, Env:PLEIADES_VLLM_API_KEY, Env:PLEIADES_NODE_TOKEN -ErrorAction SilentlyContinue
Remove-Item .\data\worker-manual-test*.log, .\data\manual-test.db -ErrorAction SilentlyContinue
# Only if step 3 redirected APPDATA
Remove-Item "$env:TEMP\pleiades-manual-appdata" -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item Env:APPDATA   # open a new terminal to get the normal value back
```

Expected: the Worker process is gone, and `Get-NetTCPConnection -LocalPort 7842 -State Listen -ErrorAction SilentlyContinue` prints nothing.
If different: find the process with `Get-NetTCPConnection -LocalPort 7842 | Select-Object OwningProcess` and stop it by id.

After the Worker stops, the Server marks it offline after the heartbeat timeout. `GET /admin/workers` still lists it, with an old `last_heartbeat_at`.
