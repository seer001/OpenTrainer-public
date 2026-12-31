<#
.SYNOPSIS
    Register OpenTrainer's scheduled jobs with Windows Task Scheduler.

.DESCRIPTION
    Creates three tasks under the current user: a daily sync, a weekly paired
    backup, and the loopback dashboard at logon. They run as you, not as
    SYSTEM: the data is your health history, it lives in your profile, and the
    Garmin credential lives in your Credential Manager.

    This sets up scheduling only. It does not build an isolated runtime or
    manage release artefacts the way the macOS installer does — it points Task
    Scheduler at this checkout and the interpreter you already use.

.PARAMETER Uninstall
    Remove the tasks instead of creating them.

.PARAMETER Status
    Show what is registered and when each task last ran.

.EXAMPLE
    .\scripts\windows\Install-OpenTrainer.ps1
    .\scripts\windows\Install-OpenTrainer.ps1 -Status
    .\scripts\windows\Install-OpenTrainer.ps1 -Uninstall
#>
[CmdletBinding()]
param(
    [switch]$Uninstall,
    [switch]$Status
)

$ErrorActionPreference = 'Stop'

$ProjectDir = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$TaskPrefix = 'OpenTrainer'
$Tasks = @("$TaskPrefix Daily Sync", "$TaskPrefix Weekly Backup", "$TaskPrefix Dashboard")

function Fail($message) {
    Write-Error $message
    exit 1
}

if ($Status) {
    foreach ($name in $Tasks) {
        $task = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
        if ($null -eq $task) {
            Write-Host "  $name : not registered"
            continue
        }
        $info = Get-ScheduledTaskInfo -TaskName $name
        Write-Host "  $name : $($task.State), last run $($info.LastRunTime), result $($info.LastTaskResult)"
    }
    exit 0
}

if ($Uninstall) {
    foreach ($name in $Tasks) {
        Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
    }
    Write-Host 'ok removed OpenTrainer scheduled tasks'
    exit 0
}

# Prefer an installed entry point; fall back to the uv-managed virtualenv the
# getting-started guide creates.
$RuntimeBin = (Get-Command opentrainer -ErrorAction SilentlyContinue).Source
if (-not $RuntimeBin) {
    $venvBin = Join-Path $ProjectDir '.venv\Scripts\opentrainer.exe'
    if (Test-Path $venvBin) {
        $RuntimeBin = $venvBin
    } else {
        Fail "opentrainer not found on PATH or in .venv. Run: uv sync --python 3.12 --locked --extra dev"
    }
}

$ConfigPath = $env:OPENTRAINER_CONFIG
if (-not $ConfigPath) { $ConfigPath = Join-Path $ProjectDir 'config.toml' }
if (-not (Test-Path $ConfigPath)) {
    Fail "config not found: $ConfigPath. Copy config.toml.example to config.toml first."
}

$BackupDir = $env:OPENTRAINER_BACKUP_DIR
if (-not $BackupDir) { $BackupDir = Join-Path $env:LOCALAPPDATA 'OpenTrainer\backups' }
New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null

# Surface configuration problems now rather than as a task that fails silently
# at 05:30 with a numeric result code and no explanation.
& $RuntimeBin --config $ConfigPath doctor
if ($LASTEXITCODE -ne 0) {
    Write-Warning 'doctor reported problems. Fix them before relying on the schedule.'
}

function Register-OpenTrainerTask {
    param($Name, $Arguments, $Trigger, $Description)

    # Windowless so a scheduled sync does not flash a console over whatever you
    # are doing at half past five in the morning.
    $action = New-ScheduledTaskAction -Execute $RuntimeBin -Argument $Arguments -WorkingDirectory $ProjectDir
    $settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -StartWhenAvailable `
        -ExecutionTimeLimit (New-TimeSpan -Hours 1)
    $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive

    Register-ScheduledTask -TaskName $Name -Action $action -Trigger $Trigger `
        -Settings $settings -Principal $principal -Description $Description -Force | Out-Null
    Write-Host "ok registered: $Name"
}

# StartWhenAvailable above is what makes a machine that was asleep at 05:30
# catch up on wake, matching the launchd and systemd behaviour.
Register-OpenTrainerTask `
    -Name "$TaskPrefix Daily Sync" `
    -Arguments "--config `"$ConfigPath`" sync daily" `
    -Trigger (New-ScheduledTaskTrigger -Daily -At 5:30am) `
    -Description 'Pull the latest activities and wellness data from connected sources.'

Register-OpenTrainerTask `
    -Name "$TaskPrefix Weekly Backup" `
    -Arguments "--config `"$ConfigPath`" backup --out `"$BackupDir`" --keep 8" `
    -Trigger (New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At 6:30am) `
    -Description 'Create a paired database/raw/manifest backup set.'

Register-OpenTrainerTask `
    -Name "$TaskPrefix Dashboard" `
    -Arguments "--config `"$ConfigPath`" dashboard --address 127.0.0.1 --port 8000" `
    -Trigger (New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME) `
    -Description 'Serve the local dashboard on 127.0.0.1:8000.'

Write-Host ''
Write-Host 'ok OpenTrainer scheduled tasks registered'
Write-Host '   dashboard: http://127.0.0.1:8000 (starts at next logon, or run it now)'
Write-Host '   daily sync 05:30, weekly backup Sunday 06:30'
Write-Host "   check with: .\scripts\windows\Install-OpenTrainer.ps1 -Status"
