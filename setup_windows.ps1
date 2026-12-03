$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    py -3.11 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Could not create Python environment." }
}

& ".\.venv\Scripts\python.exe" -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "Could not install pip." }
& ".\.venv\Scripts\python.exe" -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Could not install dependencies." }
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\tools\fetch_qjs.ps1"
if ($LASTEXITCODE -ne 0) { throw "Could not prepare QuickJS." }
& ".\.venv\Scripts\python.exe" -m tools.fetch_media_runtime
if ($LASTEXITCODE -ne 0) { throw "Could not prepare FFmpeg." }

Write-Host "Setup complete."
Write-Host "QuickJS and the media runtime are ready."
