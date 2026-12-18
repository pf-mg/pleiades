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
    4. Register the scheduled task "pleiades-worker" (at logon, restart on failure) and start it. The task runs
       pleiades-workerw.exe (windowless, no console window) and the agent logs to <state folder>\logs\worker.log;
       pleiades-worker.exe (console) is for the commands you run by hand.
    5. Ollama (skipped with -NoOllama or when a runtime already answers). Installed but not answering: start it
       hidden. Not installed: download the installer from the Gateway (about 2 GB), check size and SHA-256
       against the Runtime_Manifest and the Authenticode signature (Valid, signer "Ollama Inc."), install it
       silently for the current user and wait for 127.0.0.1:11434. Any failure here leaves the worker
       installed and prints manual instructions.
  -Uninstall removes the task, the process and the app folder and keeps the registration.
  -Unregister does the same after revoking the registration (state folder removed).
  -RemoveOllama (only together with -Uninstall or -Unregister) also removes Ollama after the worker: it stops
       the Ollama processes, runs Ollama's own uninstaller silently (%LOCALAPPDATA%\Programs\Ollama\unins000.exe,
       5 minutes at most) and removes the user variable OLLAMA_MAX_LOADED_MODELS. Models and
       %USERPROFILE%\.ollama are never deleted. Without -RemoveOllama, Ollama is left untouched. When Ollama is
       not installed, the script says so and finishes normally.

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
    [switch] $Unregister,
    # Do not install or start Ollama.
    [switch] $NoOllama,
    # With -Uninstall or -Unregister: also remove Ollama (models and user data are kept).
    [switch] $RemoveOllama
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

# Step 4: scheduled task at logon of the current user, restarted on failure.
function Register-WorkerTask {
    $user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    # The windowless exe: no console window at logon or when the installer starts the task.
    $action = New-ScheduledTaskAction -Execute $WorkerExeW -Argument '-m cli run' -WorkingDirectory (Split-Path $WorkerExeW)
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

        # One model loaded at a time; the process variable is inherited by the app the setup starts.
        [Environment]::SetEnvironmentVariable('OLLAMA_MAX_LOADED_MODELS', '1', 'User')
        $env:OLLAMA_MAX_LOADED_MODELS = '1'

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
    if ($removed) {
        [Environment]::SetEnvironmentVariable('OLLAMA_MAX_LOADED_MODELS', $null, 'User')
        Remove-Item Env:\OLLAMA_MAX_LOADED_MODELS -ErrorAction SilentlyContinue
    }
    Write-Host 'Ollama models and the folder .ollama in your user profile were kept.'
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
    if ($RemoveOllama) { Remove-Ollama }
    return
}

Save-TrustBundle -Url $Server -Directory $StateDir
$wasRegistered = Test-Registered
Install-Bundle
$workerName = $env:COMPUTERNAME
if (-not $wasRegistered) { $workerName = Register-Worker }
# The worker uses Ollama on Windows. A runtime saved earlier (for example vllm) is kept; the environment variable
# PLEIADES_WORKER_RUNTIME still overrides the saved value.
if ((Invoke-WorkerCli -Arguments @('default-runtime', 'ollama')) -ne 0) {
    Write-Host 'The local runtime setting could not be saved; the worker will probe Ollama and vLLM.'
}
Register-WorkerTask

Write-Host ''
Write-Host "Pleiades worker '$workerName' installed in $AppDir and running as the scheduled task '$TaskName'."
# Step 5: Ollama. A failure here never undoes the worker installation.
try {
    $plan = Get-OllamaPlan -Answering:(Test-Runtime) -Installed:(Test-OllamaInstalled) -NoOllama:$NoOllama
    Write-Host ''
    switch ($plan) {
        'skip' {
            if ($NoOllama) { Write-Host 'Ollama was skipped (-NoOllama).' }
            else { Write-Host 'A local runtime already answers; Ollama was not touched.' }
        }
        'start' {
            Write-Host 'Ollama is installed but not answering. Starting it ...'
            if (Start-OllamaHidden) {
                Write-Host 'Ollama was started. The worker connects as soon as it answers.'
            } else {
                Write-Host 'Ollama could not be started. Start it from the Start menu; the worker connects as soon as it answers.'
            }
        }
        'install' {
            Write-Host 'No local runtime answered. Installing Ollama from the Gateway (about 2 GB download, this can take several minutes).'
            [void] (Install-Ollama)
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
