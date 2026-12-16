<#
.SYNOPSIS
  Pleiades Worker installer for Windows (served by the Gateway at /install.ps1).

.DESCRIPTION
  Steps:
    0. Trust_Bundle.
    1. Download manifest.json and the windows-x64 Worker_Bundle from the Gateway (verified HTTPS), check the
       SHA-256 of the bundle against the manifest (mismatch: delete the file and stop, nothing is installed).
    2. Stop the running worker, extract the bundle to %LOCALAPPDATA%\Pleiades\worker\app. The state folder
       (registration, token, trust bundle) is kept.
    3. Without a registration: read the registration code (PLEIADES_CODE, else a hidden prompt, three tries)
       and run "pleiades-worker.exe -m cli register". The code travels in the environment of the child
       process, never on a command line, and is never printed.
    4. Register the scheduled task "pleiades-worker" (at logon, restart on failure) and start it.
    5. Look for Ollama or vLLM and print how to install Ollama when none answers.
  -Uninstall removes the task, the process and the app folder and keeps the registration.
  -Unregister does the same after revoking the registration (state folder removed).

  Trust_Bundle: downloaded from https://<host>:<port>/trust-bundle.pem over normally verified HTTPS
  (the Platform_CA is already trusted by the Bootstrap_Command or by the institution) and saved as
  "trust-bundle.pem" in the worker state folder, readable only by the current user. The Worker_Agent
  verifies the Gateway certificate against that file.
#>
[CmdletBinding()]
param(
    [string] $Server = '{{WORKER_URL}}',
    [string] $StateDir = (Join-Path $env:LOCALAPPDATA 'Pleiades\worker\gateway'),
    # Defaults injected by the gateway (GET /install.ps1). An unrendered copy keeps the placeholder, which is ignored.
    [string] $CaFingerprint = '{{CA_FINGERPRINT}}',
    [string] $ServerPin = '{{SERVER_PIN}}',
    [switch] $Uninstall,
    [switch] $Unregister
)
$ErrorActionPreference = 'Stop'
# Windows PowerShell 5.1 does not negotiate TLS 1.2 by default.
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 -bor [Net.ServicePointManager]::SecurityProtocol

if ($CaFingerprint -like '{{*') { $CaFingerprint = '' }
if ($ServerPin -like '{{*') { $ServerPin = '' }
if ($Server -like '{{*') { throw 'No server address: this copy of the installer was not served by the Gateway. Pass -Server https://<host>:<port>.' }
$CaFingerprint = ($CaFingerprint -replace ':', '').ToLowerInvariant()
if ($CaFingerprint -and $CaFingerprint -notmatch '^[0-9a-f]{64}$') { throw '-CaFingerprint must be 64 hexadecimal characters.' }
# -ServerPin (base64 SHA-256 of the Gateway public key) is checked for shape only. The Bootstrap_Command has
# already verified the Gateway against the CA fingerprint, and the bundle below is checked against it again.
if ($ServerPin -and $ServerPin -notmatch '^[A-Za-z0-9+/]{43}=$') { throw '-ServerPin must be the base64 of 32 bytes.' }

# Succeeds when one certificate in the PEM text has the expected SHA-256 fingerprint.
function Test-BundleFingerprint {
    param([Parameter(Mandatory)] [string] $Pem, [Parameter(Mandatory)] [string] $Fingerprint)
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        foreach ($m in [regex]::Matches($Pem, '-----BEGIN CERTIFICATE-----([A-Za-z0-9+/=\s]+?)-----END CERTIFICATE-----')) {
            $der = [Convert]::FromBase64String(($m.Groups[1].Value -replace '\s', ''))
            if ([BitConverter]::ToString($sha.ComputeHash($der)).Replace('-', '').ToLowerInvariant() -eq $Fingerprint) { return $true }
        }
    } finally { $sha.Dispose() }
    return $false
}

function Save-TrustBundle {
    param([Parameter(Mandatory)] [string] $Url, [Parameter(Mandatory)] [string] $Directory)
    if ($Url -notmatch '^https://') { throw "The server address must start with https:// (got '$Url')." }
    New-Item -ItemType Directory -Force $Directory | Out-Null
    $target = Join-Path $Directory 'trust-bundle.pem'
    $temp = "$target.new"
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri ($Url.TrimEnd('/') + '/trust-bundle.pem')
        $bytes = $response.Content
        if ($bytes -is [string]) { $bytes = [Text.Encoding]::ASCII.GetBytes($bytes) }
        $text = [Text.Encoding]::ASCII.GetString($bytes)
        if ($text -notmatch '-----BEGIN CERTIFICATE-----' -or $text -match 'PRIVATE KEY') {
            throw 'The downloaded trust bundle is not a certificate bundle.'
        }
        if ($CaFingerprint -and -not (Test-BundleFingerprint -Pem $text -Fingerprint $CaFingerprint)) {
            throw "The trust bundle does not contain the platform certificate with fingerprint $CaFingerprint."
        }
        [IO.File]::WriteAllBytes($temp, $bytes)
        icacls $temp /inheritance:r /grant:r "${env:USERNAME}:(R,W)" | Out-Null
        Move-Item -Force $temp $target
    } finally {
        if (Test-Path $temp) { Remove-Item -Force $temp }
    }
    Write-Host "Trust bundle saved to $target"
}

$TaskName = 'pleiades-worker'
$InstallRoot = Join-Path $env:LOCALAPPDATA 'Pleiades\worker'
$AppDir = Join-Path $InstallRoot 'app'
$WorkerExe = Join-Path $AppDir 'python\pleiades-worker.exe'
$ProgressPreference = 'SilentlyContinue'

# Every address the installer contacts must be HTTPS.
function Assert-Https {
    param([Parameter(Mandatory)] [string] $Url)
    if ($Url -notmatch '^https://') { throw "Only https:// addresses are accepted (got '$Url')." }
}

# Runs the installed worker CLI. Output goes to the console; the caller reads the exit code.
function Invoke-WorkerCli {
    param([Parameter(Mandatory)] [string[]] $Arguments)
    $env:PLEIADES_WORKER_HOME = $StateDir
    try {
        & $WorkerExe -m cli @Arguments | Out-Host
        return $LASTEXITCODE
    } finally {
        Remove-Item Env:\PLEIADES_WORKER_HOME -ErrorAction SilentlyContinue
    }
}

function Stop-Worker {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($task) { Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue }
    Get-Process -Name 'pleiades-worker' -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -and $_.Path -like "$AppDir*" } |
        ForEach-Object { Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Milliseconds 500
}

function Remove-Worker {
    Stop-Worker
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    }
    if (Test-Path $AppDir) { Remove-Item -Recurse -Force $AppDir }
}

function Test-Registered { Test-Path (Join-Path $StateDir 'worker.token') }

# Steps 1 and 2: download, verify, extract.
function Install-Bundle {
    $manifestUrl = $Server.TrimEnd('/') + '/worker-bundles/manifest.json'
    Assert-Https $manifestUrl
    $manifest = Invoke-RestMethod -UseBasicParsing -Uri $manifestUrl
    $entry = @($manifest.bundles) | Where-Object { $_.file -like '*-windows-x64.zip' } | Select-Object -First 1
    if (-not $entry) { throw 'The manifest has no Windows bundle (windows-x64).' }
    $file = [string] $entry.file
    if ($file -notmatch '^[A-Za-z0-9._-]+$') { throw 'The manifest names an invalid bundle file.' }
    $expected = ([string] $entry.sha256).ToLowerInvariant()
    if ($expected -notmatch '^[0-9a-f]{64}$') { throw 'The manifest has an invalid SHA-256 for the Windows bundle.' }
    $url = $Server.TrimEnd('/') + '/worker-bundles/' + $file
    Assert-Https $url

    $zip = Join-Path ([IO.Path]::GetTempPath()) $file
    try {
        Write-Host "Downloading $file ..."
        Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $zip
        $actual = (Get-FileHash -Algorithm SHA256 -Path $zip).Hash.ToLowerInvariant()
        if ($actual -ne $expected) {
            Remove-Item -Force $zip
            throw "SHA-256 mismatch for ${file}: expected $expected, got $actual. The file was deleted and nothing was installed."
        }
        Write-Host 'Checksum verified.'
        Stop-Worker
        if (Test-Path $AppDir) { Remove-Item -Recurse -Force $AppDir }
        New-Item -ItemType Directory -Force $AppDir | Out-Null
        Expand-Archive -Path $zip -DestinationPath $AppDir -Force
        if (-not (Test-Path $WorkerExe)) { throw "The bundle does not contain $WorkerExe." }
    } finally {
        if (Test-Path $zip) { Remove-Item -Force $zip -ErrorAction SilentlyContinue }
    }
}

# Step 3: registration. The code never appears on a command line or in the output.
function Register-Worker {
    $name = $env:COMPUTERNAME
    $fromEnvironment = [bool] $env:PLEIADES_CODE
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        $plain = $null
        if ($fromEnvironment -and $attempt -eq 1) {
            $plain = $env:PLEIADES_CODE
        } else {
            $secure = Read-Host -AsSecureString -Prompt "Registration code (hidden, try $attempt of 3)"
            $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
            try { $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
            finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
        }
        if (-not $plain) { Write-Host 'The code is empty.'; continue }
        $saved = $env:PLEIADES_CODE
        $env:PLEIADES_CODE = $plain
        try {
            $exit = Invoke-WorkerCli -Arguments @('register', '--server', $Server.TrimEnd('/'), '--name', $name)
        } finally {
            if ($saved) { $env:PLEIADES_CODE = $saved } else { Remove-Item Env:\PLEIADES_CODE -ErrorAction SilentlyContinue }
            $plain = $null
        }
        if ($exit -eq 0) { return $name }
        Write-Host 'Registration failed.'
    }
    throw 'Registration failed three times. Ask the Admin for a new code and run the installer again.'
}

# Step 4: scheduled task at logon of the current user, restarted on failure.
function Register-WorkerTask {
    $user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    $action = New-ScheduledTaskAction -Execute $WorkerExe -Argument '-m cli run' -WorkingDirectory (Split-Path $WorkerExe)
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
    $settings = New-ScheduledTaskSettingsSet -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Seconds 0)
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
        -Description 'Pleiades worker agent' -Force | Out-Null
    Start-ScheduledTask -TaskName $TaskName
}

# Step 5: a local runtime must answer, otherwise the worker has nothing to serve.
function Test-Runtime {
    $ollama = if ($env:OLLAMA_URL) { $env:OLLAMA_URL.TrimEnd('/') } else { 'http://127.0.0.1:11434' }
    $vllm = if ($env:PLEIADES_VLLM_URL) { $env:PLEIADES_VLLM_URL.TrimEnd('/') } else { 'http://127.0.0.1:8001' }
    foreach ($probe in @("$ollama/api/version", "$vllm/v1/models")) {
        try {
            Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 -Uri $probe | Out-Null
            return $true
        } catch { }
    }
    return $false
}

if ($Uninstall -or $Unregister) {
    if ($Unregister -and (Test-Registered)) {
        if (-not (Test-Path $WorkerExe)) { throw 'The worker is not installed here, so it cannot revoke its registration.' }
        if ((Invoke-WorkerCli -Arguments @('unregister')) -ne 0) {
            throw 'The registration could not be revoked. Nothing was removed; try again or ask the Admin to revoke this worker.'
        }
    }
    if (Test-Path $WorkerExe) {
        Stop-Worker
        $cliArguments = @('uninstall')
        if (-not $Unregister) { $cliArguments += '--keep-state' }
        [void] (Invoke-WorkerCli -Arguments $cliArguments)
    }
    Remove-Worker
    Write-Host 'The Pleiades worker was uninstalled.'
    if (-not $Unregister) { Write-Host "The registration was kept in $StateDir. Use -Unregister to remove it as well." }
    return
}

Save-TrustBundle -Url $Server -Directory $StateDir
$wasRegistered = Test-Registered
Install-Bundle
$workerName = $env:COMPUTERNAME
if (-not $wasRegistered) { $workerName = Register-Worker }
Register-WorkerTask

Write-Host ''
Write-Host "Pleiades worker '$workerName' installed in $AppDir and running as the scheduled task '$TaskName'."
if (-not (Test-Runtime)) {
    Write-Host ''
    Write-Host 'No local runtime answered (Ollama on 127.0.0.1:11434, vLLM on 127.0.0.1:8001).'
    Write-Host 'Install Ollama from https://ollama.com/download and set OLLAMA_MAX_LOADED_MODELS=1.'
    Write-Host 'The worker starts serving as soon as a runtime is running.'
}
Write-Host ''
Write-Host 'Waiting for admin approval: the worker serves only the models the Admin (or you, for a personal worker) allocates to it.'
Write-Host 'Next step: choose its models in Allocations on the panel, or run:'
Write-Host "  & '$WorkerExe' -m cli allocation set <model>"
Write-Host "  & '$WorkerExe' -m cli status"
