# Run the demo from the repo root. Falls back to a local .venv, then to `python`.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$candidates = @(
    (Join-Path $root ".venv\Scripts\python.exe"),
    (Join-Path (Split-Path -Parent $root) "hack\.venv\Scripts\python.exe")
)
$py = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $py) { $py = "python" }

Write-Host "Python : $py"
Write-Host "Ouvre  http://127.0.0.1:8000/patient  et  http://127.0.0.1:8000/clinician"
& $py -m uvicorn spa.api:app --host 127.0.0.1 --port 8000
