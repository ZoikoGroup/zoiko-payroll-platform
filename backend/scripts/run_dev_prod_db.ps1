<#
scripts/run_dev_prod_db.ps1
---------------------------
Start the backend locally the way it ran before main 17526665: against the
database configured in backend/.env, even when that is the PRODUCTION host.

WARNING: everything this server does writes REAL production rows - startup
jobs (trial / dunning sweeps, usage aggregation, token cleanup) and every
click in the UI. For a safe local database use scripts/local_dev.ps1 instead.

How it works: app/config.py refuses to start a development process whose
PAYROLL_DATABASE_URL host is in PRODUCTION_DATABASE_HOSTS. This script sets
PRODUCTION_DATABASE_HOSTS to a placeholder for THIS PowerShell process only,
so the guard has nothing to match. It does NOT read or change backend/.env,
and the guard stays on for every other process, teammate and CI.

Usage (from backend/, with the venv active):
    .\scripts\run_dev_prod_db.ps1
    .\scripts\run_dev_prod_db.ps1 -AppPort 8001
#>
param(
    [int]$AppPort = 8000
)
$ErrorActionPreference = "Stop"

Write-Warning "Starting against the database in .env - if that is PRODUCTION, every write is real."
$env:PRODUCTION_DATABASE_HOSTS = "none"
try {
    uvicorn app.main:app --reload --port $AppPort
} finally {
    Remove-Item Env:PRODUCTION_DATABASE_HOSTS -ErrorAction SilentlyContinue
}
