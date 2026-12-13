<#
    Run the API gateway locally with the environment the app expects.

    Loads ``.env.<env>`` (repository root first, then ``backend/``) and starts
    ``backend/api_gateway/run.py``, which applies the Windows selector
    event-loop policy before uvicorn creates the loop — without it every
    psycopg async query fails with "Psycopg cannot use the 'ProactorEventLoop'".

    Usage:
        .\backend\scripts\run_server.ps1
        .\backend\scripts\run_server.ps1 -Environment production
#>
param(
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

Write-Host "Environment file: $envFile" -ForegroundColor Cyan
& python (Join-Path $backendDir "api_gateway\run.py")
exit $LASTEXITCODE
