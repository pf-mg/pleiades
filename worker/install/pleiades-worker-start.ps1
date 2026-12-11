<#
.SYNOPSIS
  Installs and starts the Pleiades Worker on Windows, next to a local Ollama.

.DESCRIPTION
  - Worker name: the machine name ($env:COMPUTERNAME) unless -Name is given.
  - Process: a single "pleiades-worker.exe" (a copy of the venv interpreter in
    .venv\worker\), so it is easy to find in Task Manager.
  - Runs as the scheduled task "pleiades-worker" (starts at logon, restarts on
    failure). Use -Foreground to run it in this console instead.
  - Settings, including the Worker token read from the repository .env, go to
    %LOCALAPPDATA%\Pleiades\worker\.env, readable only by the current user.
    The token is never printed.
  - Shares only the models listed in -Models. Ollama must listen on 127.0.0.1:11434.

  The current Worker receives jobs by HTTP push from the Server, so Windows
  Firewall must allow inbound TCP on -Port from the Server only (as administrator):
    New-NetFirewallRule -DisplayName "pleiades-worker (7842)" -Direction Inbound `
      -Protocol TCP -LocalPort 7842 -RemoteAddress <server address> -Action Allow

.EXAMPLE
  .\worker\install\pleiades-worker-start.ps1 -ServerUrl http://<server-address>:8000 `
    -AdvertiseAddress <this-machine-address> -Models gemma3:12b,qwen2.5-coder:7b
#>
param(
    [Parameter(Mandatory)] [string] $ServerUrl,
    [Parameter(Mandatory)] [string] $AdvertiseAddress,
    [Parameter(Mandatory)] [string[]] $Models,
    [string] $Name = $env:COMPUTERNAME,
    [int] $Port = 7842,
    [int] $OllamaTimeoutSeconds = 300,
    [switch] $Foreground
)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path  # repository root (this script lives in worker\install\)
$taskName = "pleiades-worker"

# 0. Stop a running Worker so its executable can be replaced.
Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
Get-Process pleiades-worker -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Seconds 1

# 1. Single-process executable: base interpreter + DLLs inside the venv.
$venv = Join-Path $root ".venv"
$home_ = ((Get-Content (Join-Path $venv "pyvenv.cfg") | Select-String '^home') -split '=', 2)[1].Trim()
$binDir = Join-Path $venv "worker"
$exe = Join-Path $binDir "pleiades-worker.exe"
New-Item -ItemType Directory -Force $binDir | Out-Null
Copy-Item (Join-Path $home_ "python.exe") $exe -Force
Get-ChildItem $home_ -File -Filter *.dll | Copy-Item -Destination $binDir -Force

# 2. Worker settings (token from the repository .env, never printed).
$line = Select-String -Path (Join-Path $root ".env") -Pattern '^PLEIADES_(WORKER|NODE)_TOKEN=' | Select-Object -First 1
if (-not $line) { throw "PLEIADES_WORKER_TOKEN not found in .env" }
$token = ($line.Line -split '=', 2)[1].Trim()
Remove-Variable line
$runDir = Join-Path $env:LOCALAPPDATA "Pleiades\worker"
New-Item -ItemType Directory -Force $runDir | Out-Null
$envFile = Join-Path $runDir ".env"
@(
    "PLEIADES_API_URL=$ServerUrl"
    "PLEIADES_WORKER_TOKEN=$token"
    "OLLAMA_URL=http://127.0.0.1:11434"
    "PLEIADES_WORKER_RUNTIME=ollama"
    "WORKER_NAME=$Name"
    "PLEIADES_SHARE_ALL_MODELS=false"
    "PLEIADES_ALLOWED_MODELS=$($Models -join ',')"
    "PLEIADES_LOCAL_API_BIND=$AdvertiseAddress"
    "PLEIADES_LOCAL_API_PORT=$Port"
    "PLEIADES_LOCAL_API_URL=http://${AdvertiseAddress}:$Port"
    "PLEIADES_OLLAMA_TIMEOUT_SECONDS=$OllamaTimeoutSeconds"
) | Set-Content -Encoding ascii $envFile
Remove-Variable token
icacls $envFile /inheritance:r /grant:r "${env:USERNAME}:(R,W)" | Out-Null

# 3. Entry point: logs to worker.log, imports the Worker from the repository.
$workerSrc = Join-Path $root "worker"
@"
import os, sys
os.chdir(os.path.dirname(os.path.abspath(__file__)))
log = open("worker.log", "a", buffering=1, encoding="utf-8")
sys.stdout = sys.stderr = log
sys.path.insert(0, r"$workerSrc")
from cli.headless import main
main([])
"@ | Set-Content -Encoding utf8 (Join-Path $runDir "run.py")

if ($Foreground) {
    Push-Location $runDir
    try { & $exe -c "import sys; sys.path.insert(0, r'$workerSrc'); from cli.headless import main; main([])" }
    finally { Pop-Location }
    return
}

# 4. Scheduled task: runs pleiades-worker.exe directly at logon.
$action = New-ScheduledTaskAction -Execute $exe -Argument "`"$(Join-Path $runDir 'run.py')`"" -WorkingDirectory $runDir
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings `
    -Description "Pleiades Worker '$Name' for $ServerUrl" -Force | Out-Null
Start-ScheduledTask -TaskName $taskName
Write-Host "Worker '$Name' started as task '$taskName'. Log: $(Join-Path $runDir 'worker.log')"
