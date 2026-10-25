param([string]$At = "08:30")

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Virtual environment not found: $python" }

$action = New-ScheduledTaskAction -Execute $python -Argument "-m ausbildung_bot auto" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Daily -At $At
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 2)

Register-ScheduledTask -TaskName "ausbildung-bot auto" -Action $action -Trigger $trigger -Settings $settings `
    -Description "Daily automatic Ausbildung applications (python -m ausbildung_bot auto)" -Force | Out-Null

Write-Host "Task 'ausbildung-bot auto' runs every day at $At; a missed run starts as soon as the computer is on."
