# PowerShell script for Windows development setup
param([switch]$Dev = $false)

Write-Host "Setting up Hajj & Umrah Platform Backend" -ForegroundColor Green

# Check Python version
$pythonVersion = python --version
Write-Host "Python version: $pythonVersion" -ForegroundColor Green

# Create virtual environment
Write-Host "Creating virtual environment..." -ForegroundColor Yellow
python -m venv venv

# Activate virtual environment
Write-Host "Activating virtual environment..." -ForegroundColor Yellow
& ".\venv\Scripts\Activate.ps1"

# Install dependencies
Write-Host "Installing dependencies..." -ForegroundColor Yellow
pip install -r requirements.txt

if ($Dev) {
    Write-Host "Installing development dependencies..." -ForegroundColor Yellow
    pip install -r requirements-dev.txt
}

# Create initial migration if it doesn't exist
Write-Host "Creating initial migration..." -ForegroundColor Yellow
$env:APP_ENVIRONMENT = "development"
$env:PYTHONPATH = "$PWD"
Set-Location libs\db

# Check if migrations exist
$migrationFiles = Get-ChildItem -Path "migrations\versions" -Filter "*.py" -ErrorAction SilentlyContinue
if ($migrationFiles.Count -eq 0) {
    Write-Host "Creating initial migration..." -ForegroundColor Cyan
    alembic revision --autogenerate -m "Initial migration with tenant models"
}

Set-Location ..\..\..
Write-Host "Setup completed!" -ForegroundColor Green