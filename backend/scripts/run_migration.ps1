<#
    Apply Alembic migrations to the configured Supabase database.

    Loads the same environment file the application uses — ``.env.<env>`` in the
    repository root, as ``backend/env.template`` instructs — and falls back to
    ``backend/env.<env>`` for checkouts that keep it there. Then runs
    ``alembic upgrade`` from ``backend/libs/db``, where ``alembic.ini`` lives.

    Usage:
        .\backend\scripts\run_migration.ps1
        .\backend\scripts\run_migration.ps1 -Environment production -Revision head
        .\backend\scripts\run_migration.ps1 -Revision 0001_baseline
        .\backend\scripts\run_migration.ps1 -Downgrade -Revision base
#>
param(
    [string]$Environment = "development",
    [string]$Revision = "head",
    [switch]$Downgrade
)

$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$backendDir = (Resolve-Path (Join-Path $scriptDir "..")).Path
$projectRoot = (Resolve-Path (Join-Path $backendDir "..")).Path
$dbDir = Join-Path $backendDir "libs\db"

# Use the project virtualenv when one is checked out next to the backend.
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
    $name = $line.Substring(0, $index).Trim()
    if ($name -notmatch "^[A-Za-z_][A-Za-z0-9_]*$") { continue }
    $value = $line.Substring($index + 1).Trim().Trim([char]'"').Trim([char]"'")
    if (-not $value) { continue }
    [Environment]::SetEnvironmentVariable($name, $value, "Process")
}

$env:APP_ENVIRONMENT = $Environment
# ``env.py`` inserts the repository root itself; the backend path lets alembic
# import ``backend.libs.*`` when run from libs/db.
$env:PYTHONPATH = "$projectRoot;$backendDir"

Write-Host "Environment file: $envFile" -ForegroundColor Cyan
Write-Host "APP_ENVIRONMENT:  $Environment" -ForegroundColor Cyan

Push-Location $dbDir
try {
    Write-Host "`nCurrent revision:" -ForegroundColor Yellow
    alembic current

    $action = if ($Downgrade) { "downgrade" } else { "upgrade" }
    Write-Host "`nRunning ${action} to ${Revision}:" -ForegroundColor Yellow
    & alembic $action $Revision
    if ($LASTEXITCODE -ne 0) { throw "alembic ${action} failed with exit code $LASTEXITCODE" }

    Write-Host "`nNow at:" -ForegroundColor Yellow
    alembic current
    Write-Host "Migrations applied." -ForegroundColor Green
}
finally {
    Pop-Location
}
