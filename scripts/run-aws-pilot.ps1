param(
    [Parameter(Mandatory)][string]$Config,
    [string]$ProtectedToken
)
$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
if ($ProtectedToken) {
    $secret = Get-Content -LiteralPath $ProtectedToken -Raw | ConvertTo-SecureString
    $env:ARCHIVAL_PILOT_TOKEN = [System.Net.NetworkCredential]::new('', $secret).Password
}
try {
    & (Join-Path $project '.venv\Scripts\python.exe') (Join-Path $project 'collect_aws_pilot.py') $Config
    exit $LASTEXITCODE
} finally {
    Remove-Item Env:ARCHIVAL_PILOT_TOKEN -ErrorAction SilentlyContinue
}
