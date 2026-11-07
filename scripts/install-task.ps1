param([string]$At = "08:30", [string]$Until = "23:59")

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Virtual environment not found: $python" }

$first = (Get-Date).Date + [TimeSpan]::Parse($At)
$last = (Get-Date).Date + [TimeSpan]::Parse($Until)
if ($last -le (Get-Date)) { $first = $first.AddDays(1); $last = $last.AddDays(1) }
$window = $last - $first

$action = New-ScheduledTaskAction -Execute $python -Argument "-m ausbildung_bot auto" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Daily -At $first
$trigger.Repetition = (New-ScheduledTaskTrigger -Once -At $first -RepetitionInterval (New-TimeSpan -Hours 1) -RepetitionDuration $window).Repetition
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 50)

Register-ScheduledTask -TaskName "ausbildung-bot auto" -Action $action -Trigger $trigger -Settings $settings `
    -Description "Automatic Ausbildung applications (python -m ausbildung_bot auto), every hour from $At to $Until" -Force | Out-Null

Write-Host "Task 'ausbildung-bot auto' runs every hour from $At to $Until, first run $($first.ToString('yyyy-MM-dd HH:mm')); a missed run starts as soon as the computer is on."
