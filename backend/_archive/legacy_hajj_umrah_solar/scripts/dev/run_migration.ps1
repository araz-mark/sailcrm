Write-Host "  Running Database Migrations" -ForegroundColor Green

# Resolve important paths based on this script's location
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$backendDir = (Resolve-Path (Join-Path $scriptDir "..\..")).Path
$projectRoot = (Resolve-Path (Join-Path $backendDir "..")).Path
$dbDir = Join-Path $backendDir "libs\db"

# Activate virtual environment (relative to backend dir)
$venvActivate = Join-Path $backendDir "venv\Scripts\Activate.ps1"
if (Test-Path $venvActivate) { & $venvActivate } else { Write-Host "⚠️  venv not found at $venvActivate" -ForegroundColor Yellow }

# Set environment to development (loads env from project root)
$env:APP_ENVIRONMENT = "development"

# Ensure PYTHONPATH includes backend and project root
$env:PYTHONPATH = "$backendDir;$projectRoot;$env:PYTHONPATH"

# Change to the db directory where alembic.ini is located
Set-Location $dbDir

# Check if alembic.ini exists
if (-not (Test-Path "alembic.ini")) {
    Write-Host "alembic.ini not found" -ForegroundColor Red
    exit 1
}

# Check if migrations exist first
Write-Host " Checking existing migrations..." -ForegroundColor Yellow
alembic current

# Check if we need to create initial migration
$migrationsPath = "migrations\versions"
$migrationFiles = Get-ChildItem $migrationsPath -Filter "*.py" -ErrorAction SilentlyContinue

$needsMigration = $false
if (-not (Test-Path $migrationsPath)) {
    $needsMigration = $true
} elseif ($migrationFiles.Count -eq 0) {
    $needsMigration = $true
}

if ($needsMigration) {
    Write-Host " No migrations found. Creating initial migration..." -ForegroundColor Yellow
    alembic revision --autogenerate -m "Initial migration with tenant models"
    
    if ($LASTEXITCODE -ne 0) {
        Write-Host " Failed to create initial migration!" -ForegroundColor Red
        exit 1
    }
}

# Run migrations from the backend directory, specifying the config file
Write-Host " Running Alembic migrations..." -ForegroundColor Yellow
alembic upgrade head

if ($LASTEXITCODE -eq 0) {
    Write-Host " Migrations completed!" -ForegroundColor Green
} else {
    Write-Host " Migration failed!" -ForegroundColor Red
    exit 1
}