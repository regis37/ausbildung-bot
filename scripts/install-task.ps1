param(
    [string]$At = "08:30",
    [string]$Until = "23:59",
    [string[]]$WakeAt = @("08:30", "12:30", "17:30"),
    [switch]$NoWake
)

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Virtual environment not found: $python" }

function Next-Time([string]$time) {
    $when = (Get-Date).Date + [TimeSpan]::Parse($time)
    if ($when -le (Get-Date)) { $when = $when.AddDays(1) }
    return $when
}

$action = New-ScheduledTaskAction -Execute $python -Argument "-m ausbildung_bot auto" -WorkingDirectory $root

$first = (Get-Date).Date + [TimeSpan]::Parse($At)
$last = (Get-Date).Date + [TimeSpan]::Parse($Until)
if ($last -le (Get-Date)) { $first = $first.AddDays(1); $last = $last.AddDays(1) }
$hourly = New-ScheduledTaskTrigger -Daily -At $first
$hourly.Repetition = (New-ScheduledTaskTrigger -Once -At $first -RepetitionInterval (New-TimeSpan -Hours 1) -RepetitionDuration ($last - $first)).Repetition
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 50)
Register-ScheduledTask -TaskName "ausbildung-bot auto" -Action $action -Trigger $hourly -Settings $settings `
    -Description "Automatic Ausbildung applications, every hour from $At to $Until while the computer is on" -Force | Out-Null
Write-Host "Task 'ausbildung-bot auto': every hour from $At to $Until, first run $($first.ToString('yyyy-MM-dd HH:mm'))."

if ($NoWake) {
    Unregister-ScheduledTask -TaskName "ausbildung-bot wake" -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "No wake task."
    return
}

$wakeTriggers = $WakeAt | ForEach-Object { New-ScheduledTaskTrigger -Daily -At (Next-Time $_) }
$wakeSettings = New-ScheduledTaskSettingsSet -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 50)
Register-ScheduledTask -TaskName "ausbildung-bot wake" -Action $action -Trigger $wakeTriggers -Settings $wakeSettings `
    -Description "Wakes the computer from sleep to send the Ausbildung applications at $($WakeAt -join ', ')" -Force | Out-Null

powercfg /setacvalueindex SCHEME_CURRENT SUB_SLEEP RTCWAKE 1
powercfg /setdcvalueindex SCHEME_CURRENT SUB_SLEEP RTCWAKE 1
powercfg /setactive SCHEME_CURRENT
Write-Host "Task 'ausbildung-bot wake': wakes the computer at $($WakeAt -join ', '); wake timers allowed on charger and on battery."
