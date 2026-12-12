param(
    [Parameter(Mandatory)][string]$Config,
    [string]$ProtectedToken
)
$ErrorActionPreference = 'Stop'
$configPath = (Resolve-Path -LiteralPath $Config).Path
$argsList = "-NoProfile -File `"$(Join-Path $PSScriptRoot 'run-aws-pilot.ps1')`" -Config `"$configPath`""
if ($ProtectedToken) {
    $tokenPath = (Resolve-Path -LiteralPath $ProtectedToken).Path
    $argsList += " -ProtectedToken `"$tokenPath`""
}
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $argsList -WorkingDirectory (Split-Path -Parent $PSScriptRoot)
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 15)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 14)
$principal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive
Register-ScheduledTask -TaskName 'Archival Lab AWS Pilot' -Action $action -Trigger $trigger -Settings $settings -Principal $principal
