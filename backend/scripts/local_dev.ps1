<#
scripts/local_dev.ps1
---------------------
Run the backend locally against a LOCAL PostgreSQL database — never the
production one. Since main 17526665, app/config.py refuses to start a
development process whose PAYROLL_DATABASE_URL points at the production
host; this script is the supported way to develop locally.

It does NOT read or change backend/.env. The database URL is set for this
PowerShell process only (environment variables override .env), and the
password is asked for at a prompt and never written anywhere.

Usage (from backend/, with the venv active):
    .\scripts\local_dev.ps1 -Sqlite -SeedSuperAdmin   # no PostgreSQL password needed (first time)
    .\scripts\local_dev.ps1 -Sqlite                   # every time after that
    .\scripts\local_dev.ps1                 # local PostgreSQL: create db if missing, migrate, start uvicorn
    .\scripts\local_dev.ps1 -SeedSuperAdmin # ...and create a local Super Admin first
    .\scripts\local_dev.ps1 -NoServer       # only create + migrate

Options: -DbName zoiko_local  -DbUser postgres  -DbHost localhost  -DbPort 5432  -AppPort 8000
#>
param(
    [string]$DbName = "zoiko_local",
    [string]$DbUser = "postgres",
    [string]$DbHost = "localhost",
    [int]$DbPort = 5432,
    [int]$AppPort = 8000,
    [switch]$SeedSuperAdmin,
    [switch]$NoServer,
    # No PostgreSQL / no password: a local SQLite file (backend\data\local_dev.sqlite3,
    # git-ignored). The app creates every table on first start. No row-level
    # security on SQLite — fine for clicking through screens, not for RLS checks.
    [switch]$Sqlite
)
$ErrorActionPreference = "Stop"

function Invoke-SeedSuperAdmin {
    $email = Read-Host "Local Super Admin email"
    $adminSecure = Read-Host "Local Super Admin password (min 8 chars)" -AsSecureString
    $env:PAYROLL_SUPER_ADMIN_EMAIL = $email
    $env:PAYROLL_SUPER_ADMIN_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringAuto(
        [Runtime.InteropServices.Marshal]::SecureStringToBSTR($adminSecure))
    $env:SETUP_KEY = "local-dev"
    python -m scripts.seed_super_admin
    Remove-Item Env:PAYROLL_SUPER_ADMIN_PASSWORD, Env:SETUP_KEY -ErrorAction SilentlyContinue
}

if ($Sqlite) {
    $dataDir = Join-Path (Split-Path $PSScriptRoot -Parent) "data"
    New-Item -ItemType Directory -Force $dataDir | Out-Null
    $dbFile = (Join-Path $dataDir "local_dev.sqlite3") -replace '\\', '/'
    # For this process only — .env is not touched.
    $env:PAYROLL_DATABASE_URL = "sqlite:///$dbFile"
    $env:ENVIRONMENT = "development"
    Write-Host "Using LOCAL SQLite database $dbFile (tables are created on first start)."
    if ($SeedSuperAdmin) { Invoke-SeedSuperAdmin }
    if (-not $NoServer) {
        Write-Host "Starting uvicorn on http://127.0.0.1:$AppPort against the local SQLite file..."
        uvicorn app.main:app --reload --port $AppPort
    }
    return
}

# Local only: this script must never point anything at a remote database.
if (@("localhost", "127.0.0.1", "::1") -notcontains $DbHost) {
    throw "local_dev.ps1 only targets a local database (localhost / 127.0.0.1). Got '$DbHost'."
}
if ($DbName -notmatch '^[A-Za-z0-9_]+$') { throw "DbName may only contain letters, digits and underscores." }

$pgBin = Get-ChildItem "C:\Program Files\PostgreSQL\*\bin\psql.exe" -ErrorAction SilentlyContinue |
    Sort-Object FullName -Descending | Select-Object -First 1
if (-not $pgBin) { throw "PostgreSQL client tools not found under C:\Program Files\PostgreSQL." }
$psql = $pgBin.FullName
$createdb = Join-Path $pgBin.DirectoryName "createdb.exe"

$secure = Read-Host "Password for local PostgreSQL user '$DbUser'" -AsSecureString
$plain = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
$env:PGPASSWORD = $plain
try {
    & $psql -w -h $DbHost -p $DbPort -U $DbUser -d postgres -Atc "select 1" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Could not connect to local PostgreSQL as '$DbUser' (wrong password?)." }

    $exists = & $psql -w -h $DbHost -p $DbPort -U $DbUser -d postgres -Atc "select 1 from pg_database where datname = '$DbName'"
    if ($exists -ne "1") {
        Write-Host "Creating local database '$DbName'..."
        & $createdb -w -h $DbHost -p $DbPort -U $DbUser $DbName
        if ($LASTEXITCODE -ne 0) { throw "createdb failed." }
    } else {
        Write-Host "Local database '$DbName' already exists."
    }

    # For this process only — .env is not touched. Local Postgres has no TLS.
    $encoded = [Uri]::EscapeDataString($plain)
    $env:PAYROLL_DATABASE_URL = "postgresql+psycopg://${DbUser}:${encoded}@${DbHost}:${DbPort}/${DbName}"
    $env:PAYROLL_DB_SSL_MODE = "disable"
    $env:ENVIRONMENT = "development"

    Write-Host "Running migrations (alembic upgrade head) on local '$DbName'..."
    alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw "alembic upgrade head failed." }

    if ($SeedSuperAdmin) { Invoke-SeedSuperAdmin }

    if (-not $NoServer) {
        Write-Host "Starting uvicorn on http://127.0.0.1:$AppPort against LOCAL database '$DbName'..."
        uvicorn app.main:app --reload --port $AppPort
    }
} finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}
