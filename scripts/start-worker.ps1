<#
.SYNOPSIS
  Starts a Pleiades Worker on Windows next to a local Ollama.

.DESCRIPTION
  Reads the Worker token from the repository .env (PLEIADES_WORKER_TOKEN, or the
  legacy PLEIADES_NODE_TOKEN) without printing it. Shares only the models listed
  in -Models. Ollama must listen on 127.0.0.1:11434 (the default).

  The Server calls the Worker on -AdvertiseAddress:-Port, so Windows Firewall must
  allow inbound TCP on that port from the Server address only, for example (as
  administrator):
    New-NetFirewallRule -DisplayName "Pleiades Worker (7842)" -Direction Inbound `
      -Protocol TCP -LocalPort 7842 -RemoteAddress 192.0.2.10 -Action Allow

.EXAMPLE
  .\scripts\start-worker.ps1 -ServerUrl http://192.0.2.10:8000 -AdvertiseAddress 192.0.2.10 `
    -Name nilson-win11 -Models gemma3:12b,qwen2.5-coder:7b
#>
param(
    [Parameter(Mandatory)] [string] $ServerUrl,
    [Parameter(Mandatory)] [string] $AdvertiseAddress,
    [Parameter(Mandatory)] [string] $Name,
    [Parameter(Mandatory)] [string[]] $Models,
    [int] $Port = 7842,
    [int] $OllamaTimeoutSeconds = 300,
    # Optional log file (stdout and stderr). Without it the Worker logs to the console.
    [string] $LogFile
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$line = Select-String -Path (Join-Path $root ".env") -Pattern '^PLEIADES_(WORKER|NODE)_TOKEN=' | Select-Object -First 1
if (-not $line) { throw "PLEIADES_WORKER_TOKEN not found in .env" }
$env:PLEIADES_WORKER_TOKEN = ($line.Line -split '=', 2)[1].Trim()
Remove-Variable line
$env:PLEIADES_API_URL = $ServerUrl
$env:OLLAMA_URL = "http://127.0.0.1:11434"
$env:PLEIADES_WORKER_RUNTIME = "ollama"
$env:WORKER_NAME = $Name
$env:PLEIADES_SHARE_ALL_MODELS = "false"
$env:PLEIADES_ALLOWED_MODELS = ($Models -join ",")
$env:PLEIADES_LOCAL_API_BIND = $AdvertiseAddress
$env:PLEIADES_LOCAL_API_PORT = "$Port"
$env:PLEIADES_LOCAL_API_URL = "http://${AdvertiseAddress}:$Port"
$env:PLEIADES_OLLAMA_TIMEOUT_SECONDS = "$OllamaTimeoutSeconds"
$env:PYTHONPATH = Join-Path $root "pleiades-worker"
Set-Location $root
$python = Join-Path $root ".venv\Scripts\python.exe"
if ($LogFile) {
    # Logs go straight to files: Windows PowerShell 5.1 would turn stderr lines into errors.
    $p = Start-Process -FilePath $python -ArgumentList "-m", "app.headless" -NoNewWindow -Wait -PassThru `
        -RedirectStandardOutput ([IO.Path]::ChangeExtension($LogFile, ".stdout.log")) -RedirectStandardError $LogFile
    exit $p.ExitCode
}
$ErrorActionPreference = "Continue"
& $python -m app.headless
exit $LASTEXITCODE
