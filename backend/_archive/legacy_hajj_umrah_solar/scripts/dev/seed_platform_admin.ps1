param(
    [string]$Email = "",
    [string]$Password = "",
    [string]$Name = ""
)

Write-Host "  Seeding Platform SuperAdmin" -ForegroundColor Green

# Resolve important paths based on this script's location
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$backendDir = (Resolve-Path (Join-Path $scriptDir "..\..")).Path
$projectRoot = (Resolve-Path (Join-Path $backendDir "..")).Path

# Activate virtual environment (relative to backend dir)
$venvActivate = Join-Path $backendDir "venv\Scripts\Activate.ps1"
if (Test-Path $venvActivate) { & $venvActivate } else { Write-Host "venv not found at $venvActivate" -ForegroundColor Yellow }

# Set environment to development (loads env from project root)
$env:APP_ENVIRONMENT = "development"

# Ensure PYTHONPATH includes backend and project root
$env:PYTHONPATH = "$backendDir;$projectRoot;$env:PYTHONPATH"

Set-Location $projectRoot

# Credentials default to the script constants (or PLATFORM_ADMIN_* env vars).
# Override per run, e.g.:
#   .\seed_platform_admin.ps1 -Email admin@example.com -Password 'StrongPass123!'
$arguments = @("backend\scripts\dev\seed_platform_admin.py")
if ($Email) { $arguments += @("--email", $Email) }
if ($Password) { $arguments += @("--password", $Password) }
if ($Name) { $arguments += @("--name", $Name) }

python @arguments
exit $LASTEXITCODE
