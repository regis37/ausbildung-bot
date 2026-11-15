param(
    [string[]]$At = @("08:30", "11:30", "15:30", "20:00"),
    [switch]$NoWake
)

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    $arguments = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"", "-At", ($At -join ","))
    if ($NoWake) { $arguments += "-NoWake" }
    Start-Process powershell.exe -Verb RunAs -Wait -ArgumentList $arguments
    $task = Get-ScheduledTask -TaskName "ausbildung-bot auto" -ErrorAction SilentlyContinue
    if ($task) { Write-Host "Task 'ausbildung-bot auto' installed (logon type: $($task.Principal.LogonType))." } else { Write-Host "Task not installed (administrator prompt refused?)." }
    return
}

$At = $At | ForEach-Object { $_ -split "," } | Where-Object { $_ }
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $python)) { throw "Virtual environment not found: $python" }

function Next-Time([string]$time) {
    $when = (Get-Date).Date + [TimeSpan]::Parse($time)
    if ($when -le (Get-Date)) { $when = $when.AddDays(1) }
    return $when
}

Unregister-ScheduledTask -TaskName "ausbildung-bot wake" -Confirm:$false -ErrorAction SilentlyContinue
wevtutil set-log Microsoft-Windows-TaskScheduler/Operational /enabled:true

$action = New-ScheduledTaskAction -Execute $python -Argument "-m ausbildung_bot auto" -WorkingDirectory $root
$triggers = $At | ForEach-Object { New-ScheduledTaskTrigger -Daily -At (Next-Time $_) }
$principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType S4U -RunLevel Limited
$options = @{
    StartWhenAvailable = $true
    AllowStartIfOnBatteries = $true
    DontStopIfGoingOnBatteries = $true
    MultipleInstances = "IgnoreNew"
    ExecutionTimeLimit = (New-TimeSpan -Hours 2)
}
if (-not $NoWake) { $options.WakeToRun = $true }
$settings = New-ScheduledTaskSettingsSet @options

Register-ScheduledTask -TaskName "ausbildung-bot auto" -Action $action -Trigger $triggers -Principal $principal -Settings $settings `
    -Description "Automatic Ausbildung applications at $($At -join ', '), also when nobody is logged on" -Force | Out-Null
$task = Get-ScheduledTask -TaskName "ausbildung-bot auto"
$task.Settings.CimInstanceProperties.Item("MultipleInstances").Value = 3
$task | Set-ScheduledTask | Out-Null

if (-not $NoWake) {
    powercfg /setacvalueindex SCHEME_CURRENT SUB_SLEEP RTCWAKE 1
    powercfg /setdcvalueindex SCHEME_CURRENT SUB_SLEEP RTCWAKE 1
    powercfg /setactive SCHEME_CURRENT
}
