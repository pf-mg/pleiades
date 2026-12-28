<#
.SYNOPSIS
  Installs and starts the Pleiades Worker on Windows, next to a local Ollama.

.DESCRIPTION
  Default mode (gateway worker, outbound WebSocket only, no inbound port):
  - Registers this machine with a one-time registration code (pld_rc_...) created
    in the panel, then runs "pleiades-worker.exe run" as the scheduled task
    "pleiades-worker".
  - Worker name: the machine name unless -Name is given.
  - -UseScope owner|cluster: only for a personal code (one issued for an owner). "cluster" lets
    every user of the cluster use this GPU, with the owner first in line. The default for a
    personal code is "owner" (only the owner uses it). A code without an owner always gives a
    worker that the whole cluster uses.
  - Process: a single "pleiades-worker.exe" (a copy of the base interpreter plus its
    DLLs, placed next to the venv so it uses the venv packages). Easy to find in
    Task Manager.
  - Start: when run as administrator the task starts with the machine (as the
    current user, no password stored). Otherwise it starts when the user logs on.
    It restarts after a failure.
  - The Worker token is written by "pleiades-worker.exe register" to its own file,
    readable only by the current user (ACL). It is never printed.
  - Uses the Ollama at 127.0.0.1:11434. Only the models listed in -Models are shared.
  - Safe to run again: it stops only its own task and process, replaces the files and
    registers the task again. A machine that is already registered is not registered
    twice (use "pleiades-worker.exe unregister" first to change the registration).
  - -Remove stops and deletes the task and its executable. The registration stays.


.EXAMPLE
  .\worker\install\pleiades-worker-start.ps1 -Server http://<server-address>:4001 `
    -Code pld_rc_<code> -Models gemma3:12b,qwen2.5-coder:7b

#>
[CmdletBinding()]
param(
    [string] $Server,
    [string] $Code,
    [string] $TaskName = "pleiades-worker",
    [string] $BinDir,
    [string] $StateDir,
    [switch] $Remove,

    [string[]] $Models,
    [string] $Name = $env:COMPUTERNAME,
    [ValidateSet("owner", "cluster")] [string] $UseScope,
    [switch] $Foreground
)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path  # repository root (this script lives in worker\install\)

$venv = Join-Path $root ".venv"
if (-not $BinDir) { $BinDir = Join-Path $venv "worker" }
$exe = Join-Path $BinDir "pleiades-worker.exe"
$workerSrc = Join-Path $root "worker"
if (-not $StateDir) { $StateDir = Join-Path $env:LOCALAPPDATA "Pleiades\worker\gateway" }

# The executable must sit in the venv or in a directory right below it, so the interpreter
# finds pyvenv.cfg in its parent directory and uses the venv packages.
if ((Split-Path -Parent $BinDir) -ne $venv -and $BinDir -ne $venv) {
    throw "-BinDir must be a direct subdirectory of $venv"
}

# 0. Stop only this installation's task and process, so the executable can be replaced.
if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
}
Get-Process pleiades-worker -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -eq $exe } | Stop-Process -Force
Start-Sleep -Seconds 1

if ($Remove) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    }
    if (Test-Path $exe) { Remove-Item $exe -Force }
    Write-Host "Task '$TaskName' removed. The registration and the token were kept."
    return
}

# 1. Single-process executable: base interpreter + DLLs next to the venv.
if (-not (Test-Path (Join-Path $venv "pyvenv.cfg"))) { throw "Virtual environment not found at $venv. Run: uv sync --project worker" }
$pyHome = ((Get-Content (Join-Path $venv "pyvenv.cfg") | Select-String '^home') -split '=', 2)[1].Trim()
New-Item -ItemType Directory -Force $BinDir | Out-Null
Copy-Item (Join-Path $pyHome "python.exe") $exe -Force
Get-ChildItem $pyHome -File -Filter *.dll | Copy-Item -Destination $BinDir -Force

$bootstrap = "import sys; sys.path.insert(0, r'$workerSrc'); from cli.commands import main; sys.exit(main(sys.argv[1:]))"
$ErrorActionPreference = "Continue"
& $exe -c "import sys; sys.path.insert(0, r'$workerSrc'); import httpx, websockets, cli.commands" 2>&1 | Out-Null
$depsOk = $LASTEXITCODE -eq 0
$ErrorActionPreference = "Stop"
if (-not $depsOk) { throw "The worker dependencies are missing from $venv. Run: uv sync --project worker" }

$env:PLEIADES_WORKER_HOME = $StateDir

# 2. Register once. The code and the server go by environment, not by command line.
$tokenFile = Join-Path $StateDir "worker.token"
if (Test-Path $tokenFile) {
    Write-Host "Already registered; keeping the current registration."
} else {
    if (-not $Server -or -not $Code) { throw "-Server and -Code are required to register this machine." }
    $env:PLEIADES_SERVER_URL = $Server
    $env:PLEIADES_REGISTRATION_CODE = $Code
    try {
        $regArgs = @("-c", $bootstrap, "register")
        if ($PSBoundParameters.ContainsKey("Name")) { $regArgs += @("--name", $Name) }
        if ($UseScope) { $regArgs += @("--use-scope", $UseScope) }
        & $exe @regArgs
        if ($LASTEXITCODE -ne 0) { throw "Registration failed." }
    } finally {
        Remove-Item Env:PLEIADES_SERVER_URL, Env:PLEIADES_REGISTRATION_CODE -ErrorAction SilentlyContinue
    }
}

# 3. Entry point. Logs (rotated) go to worker.log in the state directory.
$modelsLine = if ($Models) { "os.environ['PLEIADES_WORKER_MODELS'] = r'$($Models -join ',')'" } else { "" }
$runPy = Join-Path $StateDir "run.py"
@"
import logging.handlers, os, sys
os.environ['PLEIADES_WORKER_HOME'] = r'$StateDir'
os.environ.setdefault('OLLAMA_URL', 'http://127.0.0.1:11434')
os.environ.setdefault('PLEIADES_WORKER_RUNTIME', 'ollama')
$modelsLine
os.chdir(os.environ['PLEIADES_WORKER_HOME'])
handler = logging.handlers.RotatingFileHandler('worker.log', maxBytes=5_000_000, backupCount=3, encoding='utf-8')
handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(name)s: %(message)s'))
logging.getLogger().addHandler(handler)
sys.stdout = sys.stderr = open('worker.out', 'a', buffering=1, encoding='utf-8')
sys.path.insert(0, r'$workerSrc')
from cli.commands import main
sys.exit(main(['run']))
"@ | Set-Content -Encoding utf8 $runPy
icacls $runPy /inheritance:r /grant:r "${env:USERNAME}:(R,W)" | Out-Null

if ($Foreground) {
    if ($Models) { $env:PLEIADES_WORKER_MODELS = $Models -join "," }
    $env:OLLAMA_URL = "http://127.0.0.1:11434"
    $env:PLEIADES_WORKER_RUNTIME = "ollama"
    & $exe -c $bootstrap run
    return
}

# 4. Scheduled task: runs pleiades-worker.exe directly.
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
$user = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute $exe -Argument "`"$runPy`"" -WorkingDirectory $StateDir
if ($isAdmin) {
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType S4U -RunLevel Limited
    $when = "at machine start"
} else {
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    $when = "at logon (run as administrator to start with the machine)"
}
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
    -Description "Pleiades Worker (outbound connection to the gateway)" -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Write-Host "Task '$TaskName' started $when. Log: $(Join-Path $StateDir 'worker.log')"
