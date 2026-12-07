# Share Suchitra.ai on a temporary public HTTPS link (Cloudflare quick tunnel).
# Free, no account or card. Uses your existing db.sqlite3 / chroma_data / media unchanged.
# The link only works while this window stays open; press Ctrl+C to stop sharing.
#
# One-time setup (run yourself):
#   winget install --id Cloudflare.cloudflared      (then open a NEW terminal)
#
# Run from the project folder:
#   powershell -ExecutionPolicy Bypass -File .\run_public.ps1

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$python = ".\.venv\Scripts\python.exe"

if (-not (Get-Command cloudflared -ErrorAction SilentlyContinue)) {
    Write-Host "cloudflared is not installed. Run:  winget install --id Cloudflare.cloudflared" -ForegroundColor Red
    Write-Host "Then open a new terminal and run this script again." -ForegroundColor Red
    exit 1
}
if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) {
    Write-Host "Port 8000 is already in use. Stop 'manage.py runserver' (or Docker) first: two servers must not share the database." -ForegroundColor Red
    exit 1
}
& $python -m pip show waitress *> $null
if ($LASTEXITCODE -ne 0) { & $python -m pip install --quiet "waitress==3.0.2" }

# Production settings for this run only (your .env file is not changed).
$env:DEBUG = "false"
$env:USE_HTTPS = "true"                 # Cloudflare serves the link over HTTPS
$env:SECURE_HSTS_SECONDS = "0"          # temporary hostname: don't pin HTTPS in browsers
$env:ALLOWED_HOSTS = ".trycloudflare.com,localhost,127.0.0.1"
$env:CSRF_TRUSTED_ORIGINS = "https://*.trycloudflare.com"

& $python manage.py collectstatic --noinput --verbosity 0
& $python manage.py check --deploy --fail-level ERROR

# Waitress serves the app on this PC only; cloudflared is the one public entrance.
# Trusting the forwarded headers from 127.0.0.1 lets Django see the real scheme (https) and client IP.
$server = Start-Process -FilePath $python -PassThru -NoNewWindow -ArgumentList @(
    "-m", "waitress", "--listen=127.0.0.1:8000", "--threads=8",
    "--trusted-proxy=127.0.0.1", "--trusted-proxy-headers=x-forwarded-proto x-forwarded-for",
    "config.wsgi:application")
Start-Sleep -Seconds 3
if ($server.HasExited) { Write-Host "The app failed to start; see the error above." -ForegroundColor Red; exit 1 }

Write-Host ""
Write-Host "App running. Starting the public tunnel..." -ForegroundColor Green
Write-Host "Your link is the https://....trycloudflare.com address printed below. Ctrl+C stops sharing." -ForegroundColor Green
Write-Host ""
try {
    cloudflared tunnel --url http://127.0.0.1:8000 --no-autoupdate
}
finally {
    if (-not $server.HasExited) { Stop-Process -Id $server.Id -Force }
    Write-Host "Stopped. The public link no longer works." -ForegroundColor Yellow
}
