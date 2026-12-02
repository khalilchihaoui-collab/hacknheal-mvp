# Load the synthetic persona (Ali, 80 logged days) into data/spa.db.
# Safe to re-run: it clears the demo user first.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$candidates = @(
    (Join-Path $root ".venv\Scripts\python.exe"),
    (Join-Path (Split-Path -Parent $root) "hack\.venv\Scripts\python.exe")
)
$py = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $py) { $py = "python" }

& $py -m spa.seed_ali
Write-Host "Base prête : data/spa.db"
