param(
    [string[]]$At = @("08:30", "11:30", "15:30", "20:00"),
    [switch]$NoWake
)

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $python)) { throw "Virtual environment not found: $python" }

function Next-Time([string]$time) {
    $when = (Get-Date).Date + [TimeSpan]::Parse($time)
    if ($when -le (Get-Date)) { $when = $when.AddDays(1) }
    return $when
}

Unregister-ScheduledTask -TaskName "ausbildung-bot wake" -Confirm:$false -ErrorAction SilentlyContinue

$action = New-ScheduledTaskAction -Execute $python -Argument "-m ausbildung_bot auto" -WorkingDirectory $root
$triggers = $At | ForEach-Object { New-ScheduledTaskTrigger -Daily -At (Next-Time $_) }
$options = @{
    StartWhenAvailable = $true
    AllowStartIfOnBatteries = $true
    DontStopIfGoingOnBatteries = $true
    MultipleInstances = "IgnoreNew"
    ExecutionTimeLimit = (New-TimeSpan -Hours 2)
}
if (-not $NoWake) { $options.WakeToRun = $true }
$settings = New-ScheduledTaskSettingsSet @options

Register-ScheduledTask -TaskName "ausbildung-bot auto" -Action $action -Trigger $triggers -Settings $settings `
    -Description "Automatic Ausbildung applications at $($At -join ', ') (wakes the computer from sleep)" -Force | Out-Null

if (-not $NoWake) {
    powercfg /setacvalueindex SCHEME_CURRENT SUB_SLEEP RTCWAKE 1
    powercfg /setdcvalueindex SCHEME_CURRENT SUB_SLEEP RTCWAKE 1
    powercfg /setactive SCHEME_CURRENT
}

$wake = if ($NoWake) { "does not wake the computer" } else { "wakes the computer from sleep, on charger and on battery" }
Write-Host "Task 'ausbildung-bot auto': runs at $($At -join ', ') without a window, $wake; a missed run starts as soon as the computer is on."
