<#
    Create — or reset — the first back-office administrator.

    Wraps ``backend/scripts/seed_admin.py`` with the environment loading the API
    itself expects, so the script does not depend on variables being exported by
    hand. The password is never accepted as a parameter: it comes from the
    ``ADMIN_PASSWORD`` env var or an interactive prompt inside the script.

    Usage:
        .\backend\scripts\seed_admin.ps1 -Email admin@sialaccountants.com
        .\backend\scripts\seed_admin.ps1 -Email admin@... -Name "Ops Lead"
#>
param(
    [Parameter(Mandatory = $true)][string]$Email,
    [string]$Name,
    [string]$Environment = "development"
)

$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$backendDir = (Resolve-Path (Join-Path $scriptDir "..")).Path
$projectRoot = (Resolve-Path (Join-Path $backendDir "..")).Path

$venvActivate = Join-Path $backendDir "venv\Scripts\Activate.ps1"
if (Test-Path $venvActivate) { & $venvActivate }

$envFile = Join-Path $projectRoot ".env.$Environment"
if (-not (Test-Path $envFile)) { $envFile = Join-Path $backendDir "env.$Environment" }
if (-not (Test-Path $envFile)) {
    throw "No .env.$Environment in $projectRoot and no backend/env.$Environment."
}

# Minimal dotenv loader: no multiline values, quotes stripped, blanks ignored.
# NOTE: the loop variable must not be called $name — PowerShell variable names
# are case-insensitive, so it would overwrite the -Name parameter.
foreach ($raw in Get-Content -Path $envFile -Encoding UTF8) {
    $line = $raw.Trim()
    if (-not $line -or $line.StartsWith("#")) { continue }
    if ($line.StartsWith("export ")) { $line = $line.Substring(7).Trim() }
    $index = $line.IndexOf("=")
    if ($index -lt 1) { continue }
    $varName = $line.Substring(0, $index).Trim()
    if ($varName -notmatch "^[A-Za-z_][A-Za-z0-9_]*$") { continue }
    $value = $line.Substring($index + 1).Trim().Trim([char]'"').Trim([char]"'")
    if (-not $value) { continue }
    [Environment]::SetEnvironmentVariable($varName, $value, "Process")
}

$env:APP_ENVIRONMENT = $Environment
$env:PYTHONPATH = "$projectRoot;$backendDir"

$seedArgs = @("--email", $Email)
if ($Name) { $seedArgs += @("--name", $Name) }

& python (Join-Path $backendDir "scripts\seed_admin.py") @seedArgs
exit $LASTEXITCODE
