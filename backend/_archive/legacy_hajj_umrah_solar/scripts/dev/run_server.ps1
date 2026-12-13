Write-Host "🚀 Starting API Gateway" -ForegroundColor Green

# Activate virtual environment
& ".\venv\Scripts\Activate.ps1"

# Run server
Write-Host "🌐 Starting server..." -ForegroundColor Yellow
python -m uvicorn api_gateway.src.main:app --reload --host 0.0.0.0 --port 8000