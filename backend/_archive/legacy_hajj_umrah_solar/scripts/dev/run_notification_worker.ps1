Write-Host "Starting Notification Worker" -ForegroundColor Green

# Activate virtual environment if it exists
if (Test-Path ".\venv\Scripts\Activate.ps1") {
    & ".\venv\Scripts\Activate.ps1"
}

# Set PYTHONPATH to include the project root (one level up) so backend imports work
# We are in D:\Projects\HU-Portal\backend
# We want D:\Projects\HU-Portal to be in PYTHONPATH
$currentDir = Get-Location
$parentDir = (Get-Item $currentDir).Parent.FullName
$env:PYTHONPATH = "$parentDir;$env:PYTHONPATH"

Write-Host "PYTHONPATH set to include: $parentDir" -ForegroundColor Gray
Write-Host "Starting notification worker on port 8001..." -ForegroundColor Yellow

# Run server
python -m uvicorn backend.worker_services.notification_worker.main:app --reload --host 0.0.0.0 --port 8001
