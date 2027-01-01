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
    4. Register the scheduled task "pleiades-worker" (restart on failure) and start it. The task runs
       pleiades-workerw.exe (windowless, no console window) and the agent logs to <state folder>\logs\worker.log;
       pleiades-worker.exe (console) is for the commands you run by hand.
       -Mode user (default): the task starts at logon of the current user with limited rights, and the worker
       lives in %LOCALAPPDATA%\Pleiades\worker.
       -Mode system (needs an elevated session): the task starts at boot as SYSTEM, with no user logged in, and the
       worker (app and state) lives in %ProgramData%\Pleiades\worker, readable only by SYSTEM and Administrators.
    5. llama.cpp, the default runtime (skipped with -NoLlamaCpp): runs "pleiades-worker.exe -m cli runtime install
       llamacpp", which installs the official build pinned by the worker (CUDA 12 or 13 by the NVIDIA driver), downloaded
       over HTTPS and checked against its pinned SHA-256, under <state folder>\llamacpp of the mode. It needs an NVIDIA
       driver. Without one, or when the download fails, the installer says so and goes on: the worker stays
       installed and uses the runtimes it detects (Ollama, vLLM). Run the same command later to retry.
    6. Ollama (skipped with -NoOllama, when a runtime already answers or when llama.cpp was installed and Ollama is
       not). Installed but not answering: start it
       hidden. Not installed: download the installer from the Gateway (about 2 GB), check size and SHA-256
       against the Runtime_Manifest and the Authenticode signature (Valid, signer "Ollama Inc."), install it
       silently for the current user and wait for 127.0.0.1:11434. Any failure here leaves the worker
       installed and prints manual instructions.
       Ollama tuning is off by default. With -OllamaTuning, Ollama installed for the current user (and without
       -NoOllama) the installer also tunes Ollama for the GPU (user mode only): it asks the worker CLI for a plan (OLLAMA_KEEP_ALIVE=-1, OLLAMA_MAX_LOADED_MODELS=1 and, for a GPU that
       needs it, the cuda_v12 backend variables), writes only the user variables that have no value yet (an
       existing value is never overwritten), and restarts the Ollama of this user when it can, so the variables
       apply. Every variable it writes is listed in the Tuning_Record (<state folder>\tuning.json).
       -DefenderExclusion (opt in, elevated session only) adds a Windows Defender exclusion for the Ollama folder
       %LOCALAPPDATA%\Programs\Ollama, after printing what it costs: files there are no longer scanned in real
       time. It is listed in the Tuning_Record and removed by -Uninstall and -Unregister (elevated session
       only); an exclusion that was already there is never added to the record or removed.
  -Uninstall removes the task, the process and the app folder and keeps the registration. It also removes the
       user variables listed in the Tuning_Record whose value is still the recorded one (a value you changed is
       left alone) and deletes the record. The Ollama application stays as it is and keeps the old values until
       it restarts.
  -Unregister does the same after revoking the registration (state folder removed).
  -RemoveOllama (only together with -Uninstall or -Unregister) also removes Ollama after the worker: it stops
       the Ollama processes and runs Ollama's own uninstaller silently
       (%LOCALAPPDATA%\Programs\Ollama\unins000.exe, 5 minutes at most). Only the variables of the Tuning_Record
       are removed, as above. Models and %USERPROFILE%\.ollama are never deleted. Without -RemoveOllama, the
       Ollama application is left untouched. When Ollama is not installed, the script says so and finishes
       normally.

  Trust_Bundle: downloaded from https://<host>:<port>/trust-bundle.pem over normally verified HTTPS
  (the Platform_CA is already trusted by the Bootstrap_Command or by the institution) and saved as
  "trust-bundle.pem" in the worker state folder, readable only by the current user. The Worker_Agent
  verifies the Gateway certificate against that file.
#>
[CmdletBinding()]
param(
    [string] $Server = '{{WORKER_URL}}',
    # Default: <install folder>\gateway, where the install folder depends on -Mode (see below).
    [string] $StateDir = '',
    # user: scheduled task at logon, limited rights, files under %LOCALAPPDATA%. system: scheduled task at boot as
    # SYSTEM, files under %ProgramData%; needs an elevated session.
    [ValidateSet('user', 'system')] [string] $Mode = 'user',
    # Defaults injected by the gateway (GET /install.ps1). An unrendered copy keeps the placeholder, which is ignored.
    [string] $CaFingerprint = '{{CA_FINGERPRINT}}',
    [string] $ServerPin = '{{SERVER_PIN}}',
    [switch] $Uninstall,
    [switch] $Unregister,
    # Do not install llama.cpp, the default runtime.
    [switch] $NoLlamaCpp,
    # Do not install or start Ollama.
    [switch] $NoOllama,
    # With -Uninstall or -Unregister: also remove Ollama (models and user data are kept).
    [switch] $RemoveOllama,
    # Opt in: ask Windows Defender not to scan the Ollama folder in real time. Needs an elevated session; without
    # one, nothing is changed. Never added unless this switch is given.
    [switch] $DefenderExclusion,
    # Opt in: tune the Ollama user variables for the GPU (user mode only). Off by default: no Ollama variable is
    # read for a plan or written without this switch.
    [switch] $OllamaTuning
)
$ErrorActionPreference = 'Stop'
if ($RemoveOllama -and -not ($Uninstall -or $Unregister)) {
    throw '-RemoveOllama only works together with -Uninstall or -Unregister. Nothing was changed.'
}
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
        $owners = if ($Mode -eq 'system') { @('*S-1-5-18:(R,W)', '*S-1-5-32-544:(R,W)') } else { @("${env:USERNAME}:(R,W)") }
        icacls $temp /inheritance:r /grant:r @owners | Out-Null
        Move-Item -Force $temp $target
    } finally {
        if (Test-Path $temp) { Remove-Item -Force $temp }
    }
    Write-Host "Trust bundle saved to $target"
}

$TaskName = 'pleiades-worker'
# user: per-user folder. system: machine data folder, so the state does not depend on any user profile.
$InstallRoot = if ($Mode -eq 'system') { Join-Path $env:ProgramData 'Pleiades\worker' } else { Join-Path $env:LOCALAPPDATA 'Pleiades\worker' }
if (-not $StateDir) { $StateDir = Join-Path $InstallRoot 'gateway' }
$AppDir = Join-Path $InstallRoot 'app'
$WorkerExe = Join-Path $AppDir 'python\pleiades-worker.exe'
# Windowless copy of the signed pythonw.exe: the scheduled task runs this one, so no console window ever opens.
# It logs to <StateDir>\logs\worker.log. The console exe above stays for the commands run by hand.
$WorkerExeW = Join-Path $AppDir 'python\pleiades-workerw.exe'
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
    Get-Process -Name 'pleiades-worker', 'pleiades-workerw' -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -and $_.Path.StartsWith($AppDir, [StringComparison]::OrdinalIgnoreCase) } |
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
        if (-not (Test-Path $WorkerExeW)) { throw "The bundle does not contain $WorkerExeW." }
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

# Step 4: scheduled task, restarted on failure. user: at logon of the current user, limited rights. system: at
# boot, as SYSTEM.
function Register-WorkerTask {
    $user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    if ($Mode -eq 'system') {
        # SYSTEM has no %LOCALAPPDATA% of the Owner, so the state folder is handed to the worker through cmd's
        # own environment. No secret is involved: the registration code is never part of this command.
        $action = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument "/d /c set `"PLEIADES_WORKER_HOME=$StateDir`"&& `"$WorkerExeW`" -m cli run" `
            -WorkingDirectory (Split-Path $WorkerExeW)
        $trigger = New-ScheduledTaskTrigger -AtStartup
        $principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    } else {
        # The windowless exe: no console window at logon or when the installer starts the task.
        $action = New-ScheduledTaskAction -Execute $WorkerExeW -Argument '-m cli run' -WorkingDirectory (Split-Path $WorkerExeW)
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
        $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    }
    $settings = New-ScheduledTaskSettingsSet -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Seconds 0)
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
        -Description 'Pleiades worker agent' -Force | Out-Null
    Start-ScheduledTask -TaskName $TaskName
}

# Step 5: llama.cpp, the default runtime. The worker CLI picks the build for the NVIDIA driver and checks the SHA-256.
# A failure here never undoes the worker installation; it returns $false and the worker uses the runtimes it detects.
function Install-LlamaCpp {
    try {
        Write-Host ''
        Write-Host 'Installing llama.cpp, the default runtime (pinned build, SHA-256 checked; this can take several minutes) ...'
        if ((Invoke-WorkerCli -Arguments @('runtime', 'install', 'llamacpp')) -eq 0) { return $true }
        Write-Host 'llama.cpp was not installed (no NVIDIA driver, or the download failed). The worker stays installed and uses the runtimes it detects (Ollama, vLLM).'
    } catch {
        Write-Host "llama.cpp step failed: $($_.Exception.Message) The worker stays installed and uses the runtimes it detects (Ollama, vLLM)."
    }
    Write-Host "To retry: `$env:PLEIADES_WORKER_HOME = '$StateDir'; & '$WorkerExe' -m cli runtime install llamacpp"
    return $false
}
# Step 5: a local runtime must answer, otherwise the worker has nothing to serve.
function Test-Runtime {
    $ollama = if ($env:OLLAMA_URL) { $env:OLLAMA_URL.TrimEnd('/') } else { 'http://127.0.0.1:11434' }
    # Only Ollama: on Windows the worker uses Ollama by default (vLLM needs WSL2 or Docker and PLEIADES_WORKER_RUNTIME=vllm).
    try {
        Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 -Uri "$ollama/api/version" | Out-Null
        return $true
    } catch { }
    return $false
}

# Decides what to do about Ollama: 'skip' (-NoOllama or a runtime already answers), 'start' (installed but not
# answering) or 'install'.
function Get-OllamaPlan {
    param([switch] $Answering, [switch] $Installed, [switch] $NoOllama)
    if ($NoOllama -or $Answering) { return 'skip' }
    if ($Installed) { return 'start' }
    return 'install'
}

# Ollama installs per user, so the check looks only in %LOCALAPPDATA%\Programs\Ollama.
function Test-OllamaInstalled {
    $dir = Join-Path $env:LOCALAPPDATA 'Programs\Ollama'
    return ((Test-Path -LiteralPath (Join-Path $dir 'ollama app.exe')) -or (Test-Path -LiteralPath (Join-Path $dir 'ollama.exe')))
}

# Starts the Ollama tray app without a window ("hidden" is the argument Ollama itself uses at logon).
function Start-OllamaHidden {
    $app = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama app.exe'
    if (-not (Test-Path -LiteralPath $app)) { return $false }
    Start-Process -FilePath $app -ArgumentList 'hidden' -WindowStyle Hidden
    return $true
}

# --- Ollama runtime tuning ------------------------------------------------------------------------------------
# The decisions (which variables, which values, never overwrite) live in the worker CLI (tuning-plan). The code
# below reads nvidia-smi and the user environment, asks the CLI, and applies the answer.
$OllamaDir = Join-Path $env:LOCALAPPDATA 'Programs\Ollama'
$OllamaApi = 'http://127.0.0.1:11434'
$TuningVariableNames = @('OLLAMA_LLM_LIBRARY', 'CUDA_CACHE_MAXSIZE', 'OLLAMA_KEEP_ALIVE', 'OLLAMA_MAX_LOADED_MODELS')

# Runs the worker CLI and returns @{ Exit; Output } with the standard output as one text (the caller parses it).
function Invoke-WorkerCliCapture {
    param([Parameter(Mandatory)] [string[]] $Arguments)
    $env:PLEIADES_WORKER_HOME = $StateDir
    try {
        $lines = @(& $WorkerExe -m cli @Arguments)
        $exit = $LASTEXITCODE
        return @{ Exit = $exit; Output = (($lines | ForEach-Object { "$_" }) -join "`n") }
    } finally {
        Remove-Item Env:\PLEIADES_WORKER_HOME -ErrorAction SilentlyContinue
    }
}

# Reads compute_cap and the GPU count from nvidia-smi. Returns @{ Ok; Capabilities; GpuCount; Cause }.
function Get-NvidiaInfo {
    $info = @{ Ok = $false; Capabilities = @(); GpuCount = 0; Cause = '' }
    $command = Get-Command 'nvidia-smi' -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $command) { $info.Cause = 'nvidia-smi was not found'; return $info }
    # Native stderr must not become a terminating error here: only the exit code and the text matter.
    $ErrorActionPreference = 'Continue'
    try {
        $lines = @(& $command.Source '--query-gpu=compute_cap' '--format=csv,noheader' 2>$null)
        $exit = $LASTEXITCODE
    } catch {
        $info.Cause = "nvidia-smi failed ($($_.Exception.Message))"
        return $info
    }
    if ($exit -ne 0) { $info.Cause = "nvidia-smi exited with code $exit"; return $info }
    $capabilities = @($lines | ForEach-Object { "$_".Trim() } | Where-Object { $_ })
    if (@($capabilities | Where-Object { $_ -match '^\d+\.\d+$' }).Count -eq 0) {
        $info.Cause = 'nvidia-smi printed no compute_cap (an older driver?)'
        return $info
    }
    $info.Ok = $true
    $info.Capabilities = $capabilities
    $info.GpuCount = $capabilities.Count
    return $info
}

# The non-empty value of each Tuning_Variable in the user or the machine environment (the user value wins).
function Get-ExistingTuningValues {
    $existing = @{}
    foreach ($name in $TuningVariableNames) {
        foreach ($scope in @('User', 'Machine')) {
            $value = [Environment]::GetEnvironmentVariable($name, $scope)
            if ($value) { $existing[$name] = $value; break }
        }
    }
    return $existing
}

# Asks the worker CLI for the Variable_Plan. Returns the parsed JSON or throws.
function Invoke-TuningPlan {
    param([Parameter(Mandatory)] $Nvidia, [Parameter(Mandatory)] [hashtable] $Existing, [Parameter(Mandatory)] [bool] $CudaV12Exists)
    $arguments = @('tuning-plan', '--capabilities') + @($Nvidia.Capabilities) +
        @('--cuda-v12', $(if ($CudaV12Exists) { 'yes' } else { 'no' }), '--gpus', [string] $Nvidia.GpuCount)
    if ($Existing.Count -gt 0) {
        $arguments += '--existing'
        foreach ($name in $Existing.Keys) { $arguments += "$name=$($Existing[$name])" }
    }
    $arguments += '--json'
    $answer = Invoke-WorkerCliCapture -Arguments $arguments
    if ($answer.Exit -ne 0 -or -not $answer.Output.Trim()) { throw "the worker CLI gave no tuning plan (exit code $($answer.Exit))" }
    return ($answer.Output | ConvertFrom-Json)
}

# Writes each plan entry to the user environment and to this process, prints one line per written and per kept
# variable, and returns the written ones as @{ NAME = value }. One failure never stops the others.
function Set-TuningVariables {
    param([Parameter(Mandatory)] $Plan)
    $written = @{}
    foreach ($entry in $Plan.kept.PSObject.Properties) {
        Write-Host "Kept $($entry.Name)=$($entry.Value) (already set, not changed)."
    }
    foreach ($entry in $Plan.write.PSObject.Properties) {
        $name = [string] $entry.Name
        $value = [string] $entry.Value
        try {
            [Environment]::SetEnvironmentVariable($name, $value, 'User')
        } catch {
            Write-Host "Could not set $name in the user environment: $($_.Exception.Message)"
            continue
        }
        Set-Item -Path ('Env:' + $name) -Value $value
        $written[$name] = $value
        Write-Host "Set $name=$value in the user environment."
        # Only what was written is recorded, so an uninstall removes only that (never a kept value).
        $recorded = Invoke-WorkerCliCapture -Arguments @('tuning-record', 'add', $name, $value)
        if ($recorded.Exit -ne 0) { Write-Host "The tuning record could not be updated for $name; an uninstall will leave it in place." }
    }
    return $written
}

# Keeps in the Tuning_Record only the entries whose user variable still has the recorded value, so running the
# installer again neither duplicates entries nor keeps one that the Owner changed or removed. "remove-matching"
# drops an entry when the value given as current equals the recorded one, so the recorded value is passed.
function Update-TuningRecord {
    $show = Invoke-WorkerCliCapture -Arguments @('tuning-record', 'show')
    if ($show.Exit -ne 0) { return }
    try { $record = $show.Output | ConvertFrom-Json } catch { return }
    foreach ($entry in @($record.variables.PSObject.Properties)) {
        $current = [Environment]::GetEnvironmentVariable([string] $entry.Name, 'User')
        if ($current -cne [string] $entry.Value) {
            [void] (Invoke-WorkerCliCapture -Arguments @('tuning-record', 'remove-matching', '--current', "$($entry.Name)=$($entry.Value)"))
        }
    }
}

# -Uninstall and -Unregister, with or without -RemoveOllama: removes each variable of the Tuning_Record whose user
# value is still the recorded one, from the user environment and from this process. A changed value is left alone.
# Returns the number of removed variables. Never throws.
function Remove-TuningVariables {
    if (-not (Test-Path -LiteralPath $WorkerExe)) {
        Write-Host 'The tuning record was not read: the worker is not installed here. No Ollama variable was changed.'
        return 0
    }
    try {
        $show = Invoke-WorkerCliCapture -Arguments @('tuning-record', 'show')
        if ($show.Exit -ne 0) { Write-Host 'The tuning record could not be read. No Ollama variable was changed.'; return 0 }
        $record = $show.Output | ConvertFrom-Json
        $current = @()
        foreach ($entry in @($record.variables.PSObject.Properties)) {
            $current += "$($entry.Name)=$([Environment]::GetEnvironmentVariable([string] $entry.Name, 'User'))"
        }
        if ($current.Count -eq 0) { return 0 }
        $answer = Invoke-WorkerCliCapture -Arguments (@('tuning-record', 'remove-matching', '--current') + $current)
        if ($answer.Exit -ne 0) { Write-Host 'The tuning record could not be updated. No Ollama variable was changed.'; return 0 }
        $outcome = $answer.Output | ConvertFrom-Json
        $count = 0
        foreach ($entry in @($outcome.removed.PSObject.Properties)) {
            $name = [string] $entry.Name
            try {
                [Environment]::SetEnvironmentVariable($name, $null, 'User')
                Remove-Item ('Env:' + $name) -ErrorAction SilentlyContinue
                Write-Host "Removed $name=$($entry.Value) (the installer had set it)."
                $count++
            } catch {
                Write-Host "Could not remove $name from the user environment: $($_.Exception.Message)"
            }
        }
        foreach ($entry in @($outcome.changed.PSObject.Properties)) {
            Write-Host "Left $($entry.Name) alone: it was changed after the installer set it."
        }
        return $count
    } catch {
        Write-Host "The tuning record was not processed: $($_.Exception.Message) No Ollama variable was changed."
        return 0
    }
}

# --- Optional Windows Defender exclusion (-DefenderExclusion) ---------------------------------------------------
function Test-Elevated {
    try {
        $principal = New-Object -TypeName Security.Principal.WindowsPrincipal -ArgumentList ([Security.Principal.WindowsIdentity]::GetCurrent())
        return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    } catch { return $false }
}

# Needs an elevated session: a normal one cannot read the exclusion list.
function Test-DefenderExcluded {
    param([Parameter(Mandatory)] [string] $Path)
    $wanted = $Path.TrimEnd('\')
    foreach ($excluded in @((Get-MpPreference -ErrorAction Stop).ExclusionPath)) {
        if ($excluded -and ([string] $excluded).TrimEnd('\') -ieq $wanted) { return $true }
    }
    return $false
}

# Adds the exclusion for the Ollama folder and records it. Without elevation nothing is changed. Never throws.
function Add-DefenderExclusion {
    if (-not (Test-Elevated)) {
        Write-Host 'The Defender exclusion needs administrator rights, so no Defender setting was changed.'
        Write-Host 'To add it, open PowerShell as administrator and run the installer again with -DefenderExclusion.'
        return
    }
    try {
        if (Test-DefenderExcluded -Path $OllamaDir) {
            Write-Host "$OllamaDir is already excluded from Windows Defender scans. The installer left it as it is and will not remove it."
            return
        }
        Write-Host "Defender exclusion requested: files under $OllamaDir will no longer be scanned by Windows Defender in real time."
        Write-Host 'Malware placed in that folder would not be detected by that scan. The exclusion covers that folder only.'
        Add-MpPreference -ExclusionPath $OllamaDir -ErrorAction Stop
        if (-not (Test-DefenderExcluded -Path $OllamaDir)) {
            throw 'Defender did not keep the exclusion (a policy of the institution or tamper protection may block it)'
        }
        $recorded = Invoke-WorkerCliCapture -Arguments @('tuning-record', 'set-defender', $OllamaDir)
        if ($recorded.Exit -ne 0) { Write-Host 'The tuning record could not be updated; an uninstall will leave the exclusion in place.' }
        Write-Host "The Defender exclusion for $OllamaDir was added."
    } catch {
        Write-Host "The Defender exclusion was not added: $($_.Exception.Message). Nothing else was changed."
    }
}

# Removes the exclusion that this installer added (the one in the Tuning_Record), never another one. Never throws.
function Remove-DefenderExclusion {
    if (-not (Test-Path -LiteralPath $WorkerExe)) { return }
    try {
        $show = Invoke-WorkerCliCapture -Arguments @('tuning-record', 'show')
        if ($show.Exit -ne 0) { return }
        $path = [string] ($show.Output | ConvertFrom-Json).defender_exclusion
        if (-not $path) { return }
        if (-not (Test-Elevated)) {
            Write-Host "The Defender exclusion for $path was added by this installer. Removing it needs administrator rights, so it stays."
            Write-Host "To remove it, run in an elevated PowerShell: Remove-MpPreference -ExclusionPath '$path'"
            return
        }
        Remove-MpPreference -ExclusionPath $path -ErrorAction Stop
        Write-Host "The Defender exclusion for $path was removed."
    } catch {
        Write-Host "The Defender exclusion was not removed: $($_.Exception.Message)"
    }
}

# Deletes the Tuning_Record file (the last step of the removal).
function Remove-TuningRecord {
    if (Test-Path -LiteralPath $WorkerExe) { [void] (Invoke-WorkerCliCapture -Arguments @('tuning-record', 'delete')) }
}

function Test-OllamaAnswers {
    try {
        Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 -Uri "$OllamaApi/api/version" | Out-Null
        return $true
    } catch { return $false }
}

# Waits up to $Seconds for Ollama to answer on 127.0.0.1:11434.
function Wait-OllamaAnswer {
    param([int] $Seconds = 60)
    $clock = [Diagnostics.Stopwatch]::StartNew()
    while ($clock.Elapsed.TotalSeconds -lt $Seconds) {
        if (Test-OllamaAnswers) { return $true }
        Start-Sleep -Seconds 1
    }
    return $false
}

# Ollama processes of the current user that run from the Ollama folder.
function Get-OllamaProcesses {
    $prefix = $OllamaDir.TrimEnd('\') + '\'
    return @(Get-Process -Name 'ollama app', 'ollama', 'ollama_llama_server' -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -and $_.Path.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) })
}

# Stops the Ollama of this user and starts the app hidden again, so new variables apply. Returns 'restarted',
# 'not_running' (nothing runs, nothing answers), 'cannot_stop' (it answers but this installer cannot stop it) or
# 'start_failed' (stopped, but it did not come back).
function Restart-OllamaIfPossible {
    $processes = Get-OllamaProcesses
    if ($processes.Count -eq 0) {
        if (Test-OllamaAnswers) {
            Write-Host 'Ollama answers on 127.0.0.1:11434 but does not run as a process of this user from the Ollama folder (a service, another user or another folder), so the installer did not stop it.'
            Write-Host 'The new variables apply after you restart Ollama.'
            return 'cannot_stop'
        }
        return 'not_running'
    }
    Write-Host 'Restarting Ollama so the new variables apply. This unloads every model held in Ollama, including models you loaded by hand.'
    foreach ($p in $processes) {
        try { Stop-Process -Id $p.Id -Force -ErrorAction Stop } catch { }
    }
    foreach ($p in $processes) {
        try { [void] $p.WaitForExit(10000) } catch { }
    }
    if ((Get-OllamaProcesses).Count -gt 0 -or (Test-OllamaAnswers)) {
        Write-Host 'Ollama could not be stopped, so it was left as it is. The new variables apply after you restart Ollama.'
        return 'cannot_stop'
    }
    if (-not (Start-OllamaHidden)) {
        Write-Host 'Ollama was stopped but could not be started again. Start it from the Start menu.'
        return 'start_failed'
    }
    if (Wait-OllamaAnswer -Seconds 60) {
        Write-Host 'Ollama was restarted with the new variables.'
        return 'restarted'
    }
    Write-Host 'Ollama was started again but did not answer within 60 seconds. Start it from the Start menu if it is not running.'
    return 'start_failed'
}

# The tuning step: nvidia-smi, plan, write. Returns @{ Applied; Written; CudaV12; Plan }. Applied is false when
# nothing could be planned (the cause is printed); the installation always goes on.
function Invoke-TuningStep {
    $result = @{ Applied = $false; Written = @{}; CudaV12 = $false; Plan = $null }
    if (-not $OllamaTuning) {
        Write-Host 'Ollama tuning is off (add -OllamaTuning to tune Ollama for the GPU). No Ollama variable was changed.'
        return $result
    }
    if ($Mode -eq 'system') {
        Write-Host 'Ollama tuning skipped: it writes user variables of the current user, which the SYSTEM task does not read. No Ollama variable was changed.'
        return $result
    }
    $nvidia = Get-NvidiaInfo
    if (-not $nvidia.Ok) {
        Write-Host "Ollama tuning skipped: $($nvidia.Cause). No Ollama variable was changed."
        return $result
    }
    try {
        Update-TuningRecord
        $cudaV12 = Test-Path -LiteralPath (Join-Path $OllamaDir 'lib\ollama\cuda_v12')
        $plan = Invoke-TuningPlan -Nvidia $nvidia -Existing (Get-ExistingTuningValues) -CudaV12Exists $cudaV12
        if ($plan.prefer_cuda_v12) {
            $rule = $plan.backend_rule
            Write-Host "Preferring the Ollama backend $($rule.backend): this GPU has compute capability $($nvidia.Capabilities -join ', '), at least $($rule.min_compute_capability), and the default backend compiles its GPU code at first use (rule measured with Ollama $($rule.measured_ollama_version))."
        }
        $result.Written = Set-TuningVariables -Plan $plan
        $result.CudaV12 = $cudaV12
        $result.Plan = $plan
        $result.Applied = $true
        if ($result.Written.Count -eq 0 -and @($plan.kept.PSObject.Properties).Count -eq 0) {
            Write-Host 'The tuning plan has nothing to set for this worker.'
        }
    } catch {
        Write-Host "Ollama tuning skipped: $($_.Exception.Message). No Ollama variable was changed."
    }
    return $result
}

# --- First-chunk probe ------------------------------------------------------------------------------------------
# The limit (30 s) and the verdict live in the worker CLI (tuning-probe-verdict). The wait of 180 s is the same as
# FIRST_CHUNK_TIMEOUT_SECONDS in worker/cli/ollama_tuning.py.
$FirstChunkTimeoutSeconds = 180

function Invoke-OllamaApi {
    param([Parameter(Mandatory)] [string] $Path, [string] $Method = 'Get', $Body = $null, [int] $TimeoutSec = 30)
    $uri = $OllamaApi + $Path
    if ($Method -eq 'Post') {
        $bytes = [Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Compress))
        return Invoke-RestMethod -UseBasicParsing -TimeoutSec $TimeoutSec -Method Post -Uri $uri -ContentType 'application/json' -Body $bytes
    }
    return Invoke-RestMethod -UseBasicParsing -TimeoutSec $TimeoutSec -Uri $uri
}

# A Cloud_Model runs on a remote service: the name ends in :cloud or -cloud, or /api/tags reports a remote host.
function Test-CloudTag {
    param([Parameter(Mandatory)] $Entry)
    return (([string] $Entry.name) -match '(?i)[:-]cloud$') -or [bool] $Entry.remote_host -or [bool] $Entry.remote_model
}

# The smallest installed model that is not a Cloud_Model and has the "completion" capability, or $null.
function Select-ProbeModel {
    $tags = Invoke-OllamaApi -Path '/api/tags'
    $candidates = @($tags.models | Where-Object { $_ -and $_.name -and -not (Test-CloudTag -Entry $_) } |
        Sort-Object -Property { [long] $_.size })
    foreach ($candidate in $candidates) {
        try { $show = Invoke-OllamaApi -Path '/api/show' -Method Post -Body @{ model = [string] $candidate.name } }
        catch { continue }
        if (@($show.capabilities) -contains 'completion') { return [string] $candidate.name }
    }
    return $null
}

# One streaming generation of one token; the time from the request to the first chunk. Returns
# @{ Outcome = 'ok' | 'timeout' | 'error'; Seconds; Cause }. Disposing the client at the end cancels a request still running.
function Measure-FirstChunk {
    param([Parameter(Mandatory)] [string] $Model)
    $prompt = ('The quick brown fox jumps over the lazy dog. ' * 30) + 'Answer with one word: which animal jumps?'
    $limitMs = [int] ($FirstChunkTimeoutSeconds * 1000)
    $client = $null; $request = $null; $response = $null; $reader = $null
    try {
        Add-Type -AssemblyName System.Net.Http
        $client = New-Object -TypeName System.Net.Http.HttpClient
        $client.Timeout = [Threading.Timeout]::InfiniteTimeSpan
        $json = @{ model = $Model; prompt = $prompt; stream = $true; options = @{ num_predict = 1 } } | ConvertTo-Json -Compress
        $request = New-Object -TypeName System.Net.Http.HttpRequestMessage -ArgumentList ([System.Net.Http.HttpMethod]::Post), "$OllamaApi/api/generate"
        $request.Content = New-Object -TypeName System.Net.Http.StringContent -ArgumentList $json, ([Text.Encoding]::UTF8), 'application/json'
        $clock = [Diagnostics.Stopwatch]::StartNew()
        $send = $client.SendAsync($request, [System.Net.Http.HttpCompletionOption]::ResponseHeadersRead)
        if (-not $send.Wait($limitMs)) { return @{ Outcome = 'timeout'; Seconds = [double] $FirstChunkTimeoutSeconds; Cause = '' } }
        $response = $send.Result
        if (-not $response.IsSuccessStatusCode) {
            return @{ Outcome = 'error'; Seconds = 0.0; Cause = "Ollama answered HTTP $([int] $response.StatusCode)" }
        }
        $reader = New-Object -TypeName System.IO.StreamReader -ArgumentList ($response.Content.ReadAsStreamAsync().GetAwaiter().GetResult())
        $left = [Math]::Max(1, $limitMs - [int] $clock.ElapsedMilliseconds)
        $read = $reader.ReadLineAsync()
        if (-not $read.Wait($left)) { return @{ Outcome = 'timeout'; Seconds = [double] $FirstChunkTimeoutSeconds; Cause = '' } }
        $seconds = $clock.Elapsed.TotalSeconds
        if ($null -eq $read.Result) { return @{ Outcome = 'error'; Seconds = 0.0; Cause = 'the answer ended without a chunk' } }
        return @{ Outcome = 'ok'; Seconds = [double] $seconds; Cause = '' }
    } catch {
        return @{ Outcome = 'error'; Seconds = 0.0; Cause = $_.Exception.GetBaseException().Message }
    } finally {
        if ($reader) { $reader.Dispose() }
        if ($response) { $response.Dispose() }
        if ($request) { $request.Dispose() }
        if ($client) { $client.Dispose() }
    }
}

# Runs the First_Chunk_Probe once, only after a clean (re)start of Ollama by this run. Never throws and never
# changes a variable, a file or an Ollama setting. The probe model is unloaded at the end (keep_alive 0).
function Invoke-FirstChunkProbe {
    param([Parameter(Mandatory)] $Tuning)
    $invariant = [Globalization.CultureInfo]::InvariantCulture
    try {
        $loaded = @((Invoke-OllamaApi -Path '/api/ps').models | Where-Object { $_ })
    } catch {
        Write-Host "First-chunk check skipped: Ollama did not list its loaded models ($($_.Exception.Message))."
        return
    }
    if ($loaded.Count -gt 0) {
        Write-Host "First-chunk check skipped: a model is loaded in Ollama ($(($loaded | ForEach-Object { $_.name }) -join ', ')) and the check would unload it."
        return
    }
    try { $model = Select-ProbeModel }
    catch {
        Write-Host "First-chunk check could not run: Ollama did not list its models ($($_.Exception.Message))."
        return
    }
    if (-not $model) {
        Write-Host 'First-chunk check skipped: no chat model is installed yet.'
        return
    }
    Write-Host "Measuring the time to the first answer with $model (one token, at most $FirstChunkTimeoutSeconds seconds) ..."
    $measure = $null
    try {
        $measure = Measure-FirstChunk -Model $model
    } finally {
        try { [void] (Invoke-OllamaApi -Path '/api/generate' -Method Post -Body @{ model = $model; keep_alive = 0 }) }
        catch { Write-Host "The probe model $model could not be unloaded: $($_.Exception.Message)" }
    }
    if ($measure.Outcome -eq 'error') {
        Write-Host "First-chunk check could not run: $($measure.Cause). This is a notice, not a slow-answer warning."
        return
    }
    $seconds = $measure.Seconds.ToString('0.0', $invariant)
    $verdict = Invoke-WorkerCliCapture -Arguments @('tuning-probe-verdict', '--seconds', $measure.Seconds.ToString('0.###', $invariant))
    $parsed = $null
    if ($verdict.Exit -eq 0) { try { $parsed = $verdict.Output | ConvertFrom-Json } catch { $parsed = $null } }
    if (-not $parsed) {
        Write-Host 'First-chunk check could not run: the worker CLI gave no verdict. This is a notice, not a slow-answer warning.'
        return
    }
    $limit = ([double] $parsed.limit_seconds).ToString('0.#', $invariant)
    if ($parsed.verdict -eq 'within') {
        Write-Host "The first answer took $seconds seconds, within the limit of $limit seconds."
        return
    }
    $shown = $(if ($measure.Outcome -eq 'timeout') { "more than $seconds" } else { $seconds })
    $backend = 'not set by Pleiades'
    if ($Tuning.Written.ContainsKey('OLLAMA_LLM_LIBRARY')) { $backend = "OLLAMA_LLM_LIBRARY=$($Tuning.Written['OLLAMA_LLM_LIBRARY']) (set by Pleiades)" }
    Write-Host "WARNING: the first answer took $shown seconds, above the limit of $limit seconds. Backend: $backend."
    Write-Host 'Likely cause: Ollama compiles the GPU code of its backend at its first use, and the answer is slow only until the driver cache is warm. Ask again after a few minutes; the second answer should be much faster.'
    $library = (Get-ExistingTuningValues)['OLLAMA_LLM_LIBRARY']
    if ($Tuning.CudaV12 -and $library -ne 'cuda_v12') {
        Write-Host 'The cuda_v12 backend exists in this Ollama. To use it, set the user environment variable OLLAMA_LLM_LIBRARY to cuda_v12 (Windows Settings, Environment Variables) and restart Ollama. The installer changed nothing.'
    }
}

# Downloads the Ollama installer from the Gateway into a new %TEMP%\pleiades-ollama-<random> folder and checks
# its size and SHA-256 against the Runtime_Manifest. Returns @{ Path; Directory; Tag }. On any failure the folder
# is deleted and the error is thrown. The caller deletes the folder after the installation.
# HttpClient streams in 1 MiB chunks (the file is about 2 GB); progress is printed at most every 10 seconds.
function Save-OllamaInstaller {
    param([Parameter(Mandatory)] [string] $Url)
    $base = $Url.TrimEnd('/') + '/runtime-installers/ollama/'
    Assert-Https $base
    $manifest = Invoke-RestMethod -UseBasicParsing -Uri ($base + 'manifest.json')
    $file = [string] $manifest.file
    $tag = [string] $manifest.tag
    $expectedSha = ([string] $manifest.sha256).ToLowerInvariant()
    $expectedSize = 0L
    if (-not [long]::TryParse([string] $manifest.size, [ref] $expectedSize) -or $expectedSize -lt 1) {
        throw 'The Ollama manifest has an invalid size.'
    }
    if ($file -notmatch '^[A-Za-z0-9._-]+$') { throw 'The Ollama manifest names an invalid file.' }
    if ($expectedSha -notmatch '^[0-9a-f]{64}$') { throw 'The Ollama manifest has an invalid SHA-256.' }
    if ($tag -notmatch '^[A-Za-z0-9._-]+$') { throw 'The Ollama manifest has an invalid tag.' }
    $fileUrl = $base + $file
    Assert-Https $fileUrl

    Add-Type -AssemblyName System.Net.Http
    $directory = Join-Path ([IO.Path]::GetTempPath()) ('pleiades-ollama-' + [IO.Path]::GetRandomFileName().Replace('.', ''))
    New-Item -ItemType Directory -Force $directory | Out-Null
    $path = Join-Path $directory $file
    $client = $null; $response = $null; $source = $null; $target = $null
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $client = New-Object System.Net.Http.HttpClient
        $client.Timeout = [Threading.Timeout]::InfiniteTimeSpan
        $response = $client.GetAsync($fileUrl, [System.Net.Http.HttpCompletionOption]::ResponseHeadersRead).GetAwaiter().GetResult()
        if (-not $response.IsSuccessStatusCode) {
            throw "The Gateway answered HTTP $([int] $response.StatusCode) for the Ollama installer."
        }
        $source = $response.Content.ReadAsStreamAsync().GetAwaiter().GetResult()
        $target = [IO.File]::Open($path, [IO.FileMode]::Create, [IO.FileAccess]::Write, [IO.FileShare]::None)
        $buffer = New-Object byte[] (1MB)
        $total = 0L
        $totalMb = [math]::Round($expectedSize / 1MB)
        $clock = [Diagnostics.Stopwatch]::StartNew()
        $lastReport = 0L
        Write-Host "Downloading Ollama ${tag}: 0 of $totalMb MB"
        while (($read = $source.Read($buffer, 0, $buffer.Length)) -gt 0) {
            $total += $read
            if ($total -gt $expectedSize) { throw "The Ollama installer is larger than the manifest size ($expectedSize bytes)." }
            [void] $sha.TransformBlock($buffer, 0, $read, $null, 0)
            $target.Write($buffer, 0, $read)
            if (($clock.ElapsedMilliseconds - $lastReport) -ge 10000) {
                $lastReport = $clock.ElapsedMilliseconds
                Write-Host "Downloading Ollama ${tag}: $([math]::Round($total / 1MB)) of $totalMb MB"
            }
        }
        [void] $sha.TransformFinalBlock($buffer, 0, 0)
        $target.Dispose(); $target = $null
        if ($total -ne $expectedSize) {
            throw "Ollama installer size mismatch: expected $expectedSize bytes, got $total."
        }
        $actualSha = [BitConverter]::ToString($sha.Hash).Replace('-', '').ToLowerInvariant()
        if ($actualSha -ne $expectedSha) {
            throw "Ollama installer SHA-256 mismatch: expected $expectedSha, got $actualSha."
        }
        Write-Host "Downloading Ollama ${tag}: $totalMb of $totalMb MB. Checksum verified."
        return @{ Path = $path; Directory = $directory; Tag = $tag }
    } catch {
        if ($target) { $target.Dispose(); $target = $null }
        Remove-Item -Recurse -Force $directory -ErrorAction SilentlyContinue
        throw
    } finally {
        if ($target) { $target.Dispose() }
        if ($source) { $source.Dispose() }
        if ($response) { $response.Dispose() }
        if ($client) { $client.Dispose() }
        $sha.Dispose()
    }
}

# Checks the Authenticode signature of the Ollama installer: status Valid and a signer subject that starts with
# "CN=Ollama Inc.,". Returns @{ Valid; Status; Signer } so the caller can show the status and the signer.
function Test-OllamaSignature {
    param([Parameter(Mandatory)] [string] $Path)
    $signature = Get-AuthenticodeSignature -LiteralPath $Path
    $status = [string] $signature.Status
    $signer = if ($signature.SignerCertificate) { [string] $signature.SignerCertificate.Subject } else { '' }
    $valid = ($status -eq 'Valid') -and $signer.StartsWith('CN=Ollama Inc.,', [StringComparison]::Ordinal)
    return @{ Valid = $valid; Status = $status; Signer = $signer }
}

# Best effort: refreshes PATH of this session from the registry (Machine, then User), so a command installed by
# this script (ollama) works at once when the script was dot-sourced or run with iex. Never fails.
function Update-SessionPath {
    try {
        $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
        $user = [Environment]::GetEnvironmentVariable('Path', 'User')
        $parts = @($machine, $user) | Where-Object { $_ } | ForEach-Object { $_.Split(';') } | Where-Object { $_ }
        $seen = @{}
        $merged = foreach ($part in (@($parts) + @($env:Path.Split(';') | Where-Object { $_ }))) {
            if (-not $seen.ContainsKey($part.ToLowerInvariant())) { $seen[$part.ToLowerInvariant()] = $true; $part }
        }
        $env:Path = $merged -join ';'
    } catch { }
}

# Installs Ollama from the Gateway copy, invisibly. Returns $true when Ollama answers on /api/version, $false on
# any failure (the cause is printed and the worker installation stays). Ollama's own updater path is used: the
# "upgraded" marker makes the app start hidden, and only the setup process is waited for (the app it starts
# stays running).
function Install-Ollama {
    $manual = 'Install Ollama from https://ollama.com/download. The worker starts serving as soon as Ollama runs.'
    $installer = $null
    $marker = Join-Path $env:LOCALAPPDATA 'Ollama\upgraded'
    $setup = $null
    try {
        try {
            $installer = Save-OllamaInstaller -Url $Server
        } catch {
            Write-Host "Ollama was not installed: $($_.Exception.Message)"
            Write-Host $manual
            return $false
        }

        $check = Test-OllamaSignature -Path $installer.Path
        if (-not $check.Valid) {
            Remove-Item -Recurse -Force $installer.Directory -ErrorAction SilentlyContinue
            Write-Host "Ollama was not installed: the installer signature is not valid (status: $($check.Status), signer: '$($check.Signer)'). The file was deleted."
            Write-Host $manual
            return $false
        }

        # The marker makes ollama app start hidden after the silent setup.
        New-Item -ItemType Directory -Force (Split-Path $marker) | Out-Null
        New-Item -ItemType File -Force $marker | Out-Null

        $log = Join-Path $installer.Directory 'ollama-setup.log'
        $startInfo = New-Object System.Diagnostics.ProcessStartInfo
        $startInfo.FileName = $installer.Path
        $startInfo.Arguments = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /NOCANCEL /SP- /CLOSEAPPLICATIONS /FORCECLOSEAPPLICATIONS /LOG=`"$log`""
        $startInfo.UseShellExecute = $false
        $startInfo.CreateNoWindow = $true
        Write-Host "Installing Ollama $($installer.Tag) (no window will open) ..."
        try {
            $setup = [System.Diagnostics.Process]::Start($startInfo)
        } catch {
            Write-Host "Ollama was not installed: the setup could not start ($($_.Exception.Message))."
            Write-Host $manual
            return $false
        }
        $failure = $null
        if (-not $setup.WaitForExit(15 * 60 * 1000)) {
            try { $setup.Kill() } catch { }
            $failure = 'the setup did not finish within 15 minutes'
        } elseif ($setup.ExitCode -ne 0) {
            $failure = "the setup exited with code $($setup.ExitCode)"
        }
        if ($failure) {
            Write-Host "Ollama was not installed: $failure."
            if (Test-Path -LiteralPath $log) {
                Write-Host 'Last lines of the setup log:'
                Get-Content -LiteralPath $log -Tail 5 -ErrorAction SilentlyContinue | ForEach-Object { Write-Host "  $_" }
            }
            Write-Host $manual
            return $false
        }

        # Wait up to 60 s for the API. Without the app after 15 s, start it hidden once.
        $versionUrl = 'http://127.0.0.1:11434/api/version'
        $clock = [Diagnostics.Stopwatch]::StartNew()
        $startedApp = $false
        while ($clock.Elapsed.TotalSeconds -lt 60) {
            try {
                $answer = Invoke-RestMethod -UseBasicParsing -TimeoutSec 3 -Uri $versionUrl
                Write-Host "Ollama $($answer.version) is installed and running."
                Update-SessionPath
                Write-Host 'Open a new terminal to use the ollama command (for example: ollama list).'
                Write-Host 'Next step: choose the worker models in Allocations on the panel.'
                return $true
            } catch { }
            if (-not $startedApp -and $clock.Elapsed.TotalSeconds -ge 15 -and
                -not (Get-Process -Name 'ollama app' -ErrorAction SilentlyContinue)) {
                $startedApp = $true
                [void] (Start-OllamaHidden)
            }
            Start-Sleep -Seconds 2
        }
        Write-Host 'Ollama was installed but did not answer on 127.0.0.1:11434 within 60 seconds.'
        Write-Host 'The worker connects as soon as Ollama answers. Start Ollama from the Start menu if it is not running.'
        return $false
    } finally {
        if ($setup) { $setup.Dispose() }
        if ($installer -and $installer.Directory) {
            Remove-Item -Recurse -Force $installer.Directory -ErrorAction SilentlyContinue
        }
        if (Test-Path -LiteralPath $marker) { Remove-Item -Force $marker -ErrorAction SilentlyContinue }
    }
}

# Removes Ollama for the current user (-RemoveOllama). Never throws: the worker is already removed, so a failure
# here only prints what to do by hand. Models and %USERPROFILE%\.ollama are not touched.
function Remove-Ollama {
    $dir = Join-Path $env:LOCALAPPDATA 'Programs\Ollama'
    $uninstaller = Join-Path $dir 'unins000.exe'
    $prefix = $dir.TrimEnd('\') + '\'
    $removed = $false
    try {
        if (-not (Test-OllamaInstalled) -and -not (Test-Path -LiteralPath $uninstaller)) {
            Write-Host 'Ollama is not installed for this user, so there is nothing to remove.'
            $removed = $true
        } else {
            # Only processes that run from the Ollama folder are stopped.
            $processes = @(Get-Process -Name 'ollama app', 'ollama', 'ollama_llama_server' -ErrorAction SilentlyContinue |
                Where-Object { $_.Path -and $_.Path.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) })
            foreach ($p in $processes) {
                try { Stop-Process -Id $p.Id -Force -ErrorAction Stop } catch { }
            }
            foreach ($p in $processes) {
                try { [void] $p.WaitForExit(10000) } catch { }
            }
            if (-not (Test-Path -LiteralPath $uninstaller)) {
                Write-Host "Ollama has no uninstaller at $uninstaller. Remove it in Windows Settings, Apps."
            } else {
                Write-Host 'Removing Ollama (no window will open) ...'
                $startInfo = New-Object System.Diagnostics.ProcessStartInfo
                $startInfo.FileName = $uninstaller
                $startInfo.Arguments = '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART'
                $startInfo.UseShellExecute = $false
                $startInfo.CreateNoWindow = $true
                $proc = [System.Diagnostics.Process]::Start($startInfo)
                try {
                    if (-not $proc.WaitForExit(5 * 60 * 1000)) {
                        try { $proc.Kill() } catch { }
                        Write-Host 'Ollama was not removed: its uninstaller did not finish within 5 minutes. Remove it in Windows Settings, Apps.'
                    } elseif ($proc.ExitCode -ne 0) {
                        Write-Host "Ollama was not removed: its uninstaller exited with code $($proc.ExitCode). Remove it in Windows Settings, Apps."
                    } else {
                        $removed = $true
                        # Some uninstallers finish in a second process: give the files up to 60 seconds to go.
                        $clock = [Diagnostics.Stopwatch]::StartNew()
                        while ($clock.Elapsed.TotalSeconds -lt 60 -and
                            ((Test-Path -LiteralPath (Join-Path $dir 'ollama app.exe')) -or (Test-Path -LiteralPath (Join-Path $dir 'ollama.exe')))) {
                            Start-Sleep -Milliseconds 500
                        }
                        Write-Host 'Ollama was removed.'
                    }
                } finally { $proc.Dispose() }
            }
        }
    } catch {
        Write-Host "Ollama was not removed: $($_.Exception.Message) Remove it in Windows Settings, Apps."
    }
    Write-Host 'Ollama models and the folder .ollama in your user profile were kept.'
}

# The machine folder and the SYSTEM task need administrator rights: stop before anything is changed.
if ($Mode -eq 'system' -and -not (Test-Elevated)) {
    throw '-Mode system needs an elevated session (run PowerShell as administrator). Nothing was changed.'
}

if ($Uninstall -or $Unregister) {
    if ($Unregister -and (Test-Registered)) {
        if (-not (Test-Path $WorkerExe)) { throw 'The worker is not installed here, so it cannot revoke its registration.' }
        if ((Invoke-WorkerCli -Arguments @('unregister')) -ne 0) {
            throw 'The registration could not be revoked. Nothing was removed; try again or ask the Admin to revoke this worker.'
        }
    }
    # The recorded variables go first: the record lives in the state folder, which -Unregister removes below,
    # and the worker CLI that reads it lives in the app folder, which Remove-Worker removes.
    $removedVariables = Remove-TuningVariables
    Remove-DefenderExclusion
    Remove-TuningRecord
    if ($removedVariables -gt 0 -and -not $RemoveOllama) {
        Write-Host 'The Ollama application remains and keeps the old values until it restarts. The installer did not restart it.'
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
    if ($RemoveOllama) { Remove-Ollama }
    return
}

if ($Mode -eq 'system') {
    # SYSTEM runs the code in this folder, so only SYSTEM and Administrators may write or read it.
    New-Item -ItemType Directory -Force $InstallRoot | Out-Null
    icacls $InstallRoot /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
}
Save-TrustBundle -Url $Server -Directory $StateDir
$wasRegistered = Test-Registered
Install-Bundle
$workerName = $env:COMPUTERNAME
if (-not $wasRegistered) { $workerName = Register-Worker }
# The worker detects its runtimes (llama.cpp first, then Ollama, then vLLM). A runtime saved earlier (for example
# ollama) is kept; the environment variable PLEIADES_WORKER_RUNTIME still overrides the saved value.
if ((Invoke-WorkerCli -Arguments @('default-runtime', 'auto')) -ne 0) {
    Write-Host 'The local runtime setting could not be saved; the worker will detect its runtimes.'
}
Register-WorkerTask

Write-Host ''
Write-Host "Pleiades worker '$workerName' installed in $AppDir and running as the scheduled task '$TaskName' (mode: $Mode)."
# Step 5: llama.cpp.
$llamaReady = $false
if ($NoLlamaCpp) { Write-Host 'llama.cpp was skipped (-NoLlamaCpp).' }
else { $llamaReady = Install-LlamaCpp }
# Step 6: Ollama. A failure here never undoes the worker installation.
try {
    $plan = Get-OllamaPlan -Answering:(Test-Runtime) -Installed:(Test-OllamaInstalled) -NoOllama:$NoOllama
    # llama.cpp is the runtime now: Ollama is not downloaded for a worker that already has it. An Ollama that is
    # installed or answering is still detected and used.
    if ($llamaReady -and $plan -eq 'install') { $plan = 'llamacpp' }
    # $ollamaFresh: this run started or restarted Ollama after the tuning was applied (the probe may run).
    $ollamaFresh = $false
    $tuning = $null
    Write-Host ''
    if ($DefenderExclusion) { Add-DefenderExclusion }
    switch ($plan) {
        'skip' {
            if ($NoOllama) { Write-Host 'Ollama was skipped (-NoOllama).' }
            else { Write-Host 'A local runtime already answers; Ollama was not touched.' }
        }
        'start' {
            Write-Host 'Ollama is installed but not answering. Starting it ...'
            # The variables are written before Ollama starts, so it needs no restart.
            $tuning = Invoke-TuningStep
            if (Start-OllamaHidden) {
                Write-Host 'Ollama was started. The worker connects as soon as it answers.'
                if ($tuning.Applied -and (Wait-OllamaAnswer -Seconds 60)) { $ollamaFresh = $true }
            } else {
                Write-Host 'Ollama could not be started. Start it from the Start menu; the worker connects as soon as it answers.'
            }
        }
        'llamacpp' {
            Write-Host 'llama.cpp is the runtime of this worker; Ollama was not installed. If you install Ollama later, the worker detects it.'
        }
        'install' {
            Write-Host 'No local runtime answered. Installing Ollama from the Gateway (about 2 GB download, this can take several minutes).'
            [void] (Install-Ollama)
        }
    }
    # Every other case with Ollama installed for this user: the tuning runs once, after the setup, because
    # lib\ollama\cuda_v12 exists only after it. Not with -NoOllama.
    $probeSkipReason = ''
    if ($plan -ne 'start' -and -not $NoOllama -and (Test-OllamaInstalled)) {
        Write-Host ''
        $tuning = Invoke-TuningStep
        if ($tuning.Applied) {
            if ($tuning.Written.Count -gt 0) {
                $restart = Restart-OllamaIfPossible
                if ($restart -eq 'not_running') {
                    # Installed but not answering: start it now, after the variables are written.
                    if (Start-OllamaHidden) {
                        Write-Host 'Ollama was started.'
                        $restart = $(if (Wait-OllamaAnswer -Seconds 60) { 'restarted' } else { 'start_failed' })
                    } else {
                        $restart = 'start_failed'
                    }
                }
                if ($restart -eq 'restarted') { $ollamaFresh = $true }
                elseif ($restart -eq 'cannot_stop') { $probeSkipReason = 'Ollama could not be restarted by this installer' }
                else { $probeSkipReason = 'Ollama did not come back after the restart' }
            } elseif ($plan -eq 'install' -and (Test-OllamaAnswers)) {
                # Ollama was installed by this run and the variables it needs were already in the environment.
                $ollamaFresh = $true
            } else {
                $probeSkipReason = 'Ollama was not started or restarted by this run'
            }
        }
    }
    # The First_Chunk_Probe: only after a clean start or restart by this run, so it never evicts a model the Owner uses.
    if ($tuning -and $tuning.Applied) {
        if ($ollamaFresh) {
            Write-Host ''
            Invoke-FirstChunkProbe -Tuning $tuning
        } else {
            if (-not $probeSkipReason) { $probeSkipReason = 'Ollama was not started or restarted by this run' }
            Write-Host "First-chunk check skipped: $probeSkipReason."
        }
    }
} catch {
    Write-Host "Ollama step failed: $($_.Exception.Message)"
    Write-Host 'The worker stays installed. Install Ollama from https://ollama.com/download; the worker starts serving as soon as Ollama runs.'
}
Write-Host ''
Write-Host 'Waiting for admin approval: the worker serves only the models the Admin (or you, for a personal worker) allocates to it.'
Write-Host 'Next step: choose its models in Allocations on the panel, or run:'
Write-Host "  & '$WorkerExe' -m cli allocation set <model>"
Write-Host "  & '$WorkerExe' -m cli status"
Write-Host "The worker runs without a window. Its log: $(Join-Path $StateDir 'logs\worker.log')"
