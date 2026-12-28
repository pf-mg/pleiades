<#
.SYNOPSIS
  Pleiades Worker update helper for Windows: swaps the app folder for a staged update and rolls back when the
  new build does not connect to the Gateway in time.

.DESCRIPTION
  The Worker_Agent downloads, verifies and extracts a new Worker_Bundle into a sibling folder (-StagedDir), then
  starts this script without a window and exits. A running executable cannot be replaced, so this script runs
  after the agent has ended:

    1. wait for the agent process (-WaitPid) to exit; stop any leftover process that runs from -AppDir;
    2. rename -AppDir to -RollbackDir (the previous build, kept for the way back) and -StagedDir to -AppDir.
       If a rename fails, the previous build is put back and the result is "failed" (code swap_failed);
    3. start the worker through the scheduled task -TaskName (the same task the installer registered);
    4. wait up to -BoundSeconds for the new build to write <StateDir>\update-ok.json with the target version
       (it does so after the Gateway accepted its connection). Seen: done, the previous folder stays in
       -RollbackDir until the next update;
    5. not seen in time: stop the new build, move -AppDir to -FailedDir, move -RollbackDir back to -AppDir,
       write <StateDir>\update-result.json (state rolled_back, code no_reconnect), start the task again and
       delete -FailedDir. The restored agent reports the rollback to the Gateway.

  No prompt, no window and no network access. Every path comes from the agent as a separate argument. The log is
  <StateDir>\logs\update.log: times, folder names and codes, never a token or a registration code.

  -StartExe and -StartArgs replace the scheduled task, for tests that use stub executables in temporary
  folders. A real update never passes them.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [int] $WaitPid,
    [Parameter(Mandatory)] [string] $AppDir,
    [Parameter(Mandatory)] [string] $StagedDir,
    [Parameter(Mandatory)] [string] $RollbackDir,
    [Parameter(Mandatory)] [string] $FailedDir,
    [Parameter(Mandatory)] [string] $StateDir,
    [Parameter(Mandatory)] [string] $Target,
    [int] $BoundSeconds = 300,
    [string] $TaskName = 'pleiades-worker',
    [int] $WaitSeconds = 120,
    [string] $StartExe = '',
    [string[]] $StartArgs = @()
)
$ErrorActionPreference = 'Stop'
$OkFile = Join-Path $StateDir 'update-ok.json'
$ResultFile = Join-Path $StateDir 'update-result.json'
$LogFile = Join-Path $StateDir 'logs\update.log'

function Write-Log {
    param([Parameter(Mandatory)] [string] $Message)
    try {
        New-Item -ItemType Directory -Force (Split-Path $LogFile) | Out-Null
        Add-Content -LiteralPath $LogFile -Value ('{0} {1}' -f (Get-Date -Format 'yyyy-MM-ddTHH:mm:ss'), $Message)
    } catch { }
}

function Write-Result {
    param([Parameter(Mandatory)] [string] $State, [Parameter(Mandatory)] [string] $Code)
    $json = (@{ state = $State; target = $Target; code = $Code; at = (Get-Date).ToUniversalTime().ToString('o') } | ConvertTo-Json -Compress)
    [IO.File]::WriteAllText($ResultFile, $json, (New-Object Text.UTF8Encoding($false)))
}

function Test-Alive {
    param([int] $ProcessId)
    return [bool] (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)
}

# Processes that run from the app folder (the worker and its children). Nothing else is touched.
function Stop-AppProcesses {
    $prefix = $AppDir.TrimEnd('\') + '\'
    Get-Process -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -and $_.Path.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) } |
        ForEach-Object { Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Milliseconds 500
}

# A rename can fail for a moment while a scanner holds a file: try again for about ten seconds.
function Move-Folder {
    param([Parameter(Mandatory)] [string] $From, [Parameter(Mandatory)] [string] $To)
    for ($i = 1; $i -le 10; $i++) {
        try { Move-Item -LiteralPath $From -Destination $To -ErrorAction Stop; return }
        catch { if ($i -eq 10) { throw }; Start-Sleep -Seconds 1 }
    }
}

function Remove-Folder {
    param([Parameter(Mandatory)] [string] $Path)
    if (Test-Path -LiteralPath $Path) { Remove-Item -LiteralPath $Path -Recurse -Force -ErrorAction SilentlyContinue }
}

function Start-Worker {
    if ($StartExe) {
        if ($StartArgs.Count -gt 0) { Start-Process -FilePath $StartExe -ArgumentList $StartArgs -WindowStyle Hidden }
        else { Start-Process -FilePath $StartExe -WindowStyle Hidden }
        return
    }
    Start-ScheduledTask -TaskName $TaskName
}

function Stop-Worker {
    if (-not $StartExe) {
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    }
    Stop-AppProcesses
}

Write-Log "update to ${Target}: waiting for process ${WaitPid}"
$clock = [Diagnostics.Stopwatch]::StartNew()
while (Test-Alive -ProcessId $WaitPid) {
    if ($clock.Elapsed.TotalSeconds -gt $WaitSeconds) {
        Write-Log 'the agent did not exit; nothing was changed'
        Write-Result -State 'failed' -Code 'agent_did_not_exit'
        Remove-Folder -Path $StagedDir
        exit 1
    }
    Start-Sleep -Milliseconds 500
}
Stop-AppProcesses

Remove-Folder -Path $RollbackDir
Remove-Folder -Path $FailedDir
Remove-Item -LiteralPath $OkFile -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $ResultFile -Force -ErrorAction SilentlyContinue

try {
    Move-Folder -From $AppDir -To $RollbackDir
} catch {
    Write-Log "the app folder could not be renamed ($($_.Exception.GetType().Name)); the previous build stays"
    Write-Result -State 'failed' -Code 'swap_failed'
    Remove-Folder -Path $StagedDir
    Start-Worker
    exit 1
}
try {
    Move-Folder -From $StagedDir -To $AppDir
} catch {
    Write-Log "the staged folder could not be renamed ($($_.Exception.GetType().Name)); the previous build is put back"
    Move-Folder -From $RollbackDir -To $AppDir
    Write-Result -State 'failed' -Code 'swap_failed'
    Remove-Folder -Path $StagedDir
    Start-Worker
    exit 1
}
Write-Log "swapped: $Target is in place, the previous build is in the rollback folder"
Start-Worker

$clock.Restart()
while ($clock.Elapsed.TotalSeconds -lt $BoundSeconds) {
    if (Test-Path -LiteralPath $OkFile) {
        try { $seen = (Get-Content -LiteralPath $OkFile -Raw | ConvertFrom-Json).target } catch { $seen = $null }
        if ($seen -eq $Target) {
            Write-Log "the new build connected; the update to $Target is complete"
            exit 0
        }
    }
    Start-Sleep -Seconds 1
}

Write-Log "the new build did not connect within $BoundSeconds seconds; rolling back"
Stop-Worker
try {
    Move-Folder -From $AppDir -To $FailedDir
    Move-Folder -From $RollbackDir -To $AppDir
} catch {
    Write-Log "the rollback failed ($($_.Exception.GetType().Name)); the Admin must reinstall this worker"
    Write-Result -State 'failed' -Code 'rollback_failed'
    exit 3
}
Write-Result -State 'rolled_back' -Code 'no_reconnect'
Start-Worker
Remove-Folder -Path $FailedDir
Write-Log 'the previous build runs again'
exit 2
