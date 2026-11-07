param([int]$Minutes = 5)

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\pythonw.exe"
$when = (Get-Date).AddMinutes($Minutes)

$action = New-ScheduledTaskAction -Execute $python -Argument "-m ausbildung_bot wake-check" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Once -At $when
$settings = New-ScheduledTaskSettingsSet -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -DeleteExpiredTaskAfter (New-TimeSpan -Days 1)
$trigger.EndBoundary = $when.AddMinutes(30).ToString("s")
Register-ScheduledTask -TaskName "ausbildung-bot wake test" -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null

Write-Host "Wake test at $($when.ToString('HH:mm')). Close the lid now (or Start > Sleep) and open it again after $($when.AddMinutes(5).ToString('HH:mm'))."
Write-Host "Then look at the last line of data\auto.log: 'wake-check: computer awake' with the time $($when.ToString('HH:mm')) means it worked."
