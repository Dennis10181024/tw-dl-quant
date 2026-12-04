param(
    [string]$TaskName = "TWQuant Paper Daily",
    [switch]$Register
)
$ErrorActionPreference = "Stop"
$repository = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$runner = Join-Path $repository "scripts\run.ps1"
$shell = (Get-Command powershell.exe -CommandType Application -ErrorAction Stop).Source
$arguments = '-NoProfile -NonInteractive -File "' + $runner + '" paper-daily'
$zone = (Get-TimeZone).Id
[pscustomobject]@{
    Task = $TaskName
    TaiwanTime = "21:45"
    Days = "Monday-Friday"
    SystemTimeZone = $zone
    WorkingDirectory = $repository
    Executable = $shell
    Arguments = $arguments
}
if (-not $Register) { return }
if ($zone -ne "Taipei Standard Time") {
    throw "Set the Windows time zone to Taipei before registering 21:45 CST."
}
if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    throw "A task with this name already exists. Choose another name or update it explicitly."
}
$action = New-ScheduledTaskAction -Execute $shell -Argument $arguments -WorkingDirectory $repository
$trigger = New-ScheduledTaskTrigger -Weekly -WeeksInterval 1 -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "21:45"
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 20)
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Description "TWQuant completed-session virtual trading"
