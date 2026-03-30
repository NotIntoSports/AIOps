# One-shot Playwright browser binaries for AI-Ops Pro web_verify (Chromium).
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here
Write-Host "Installing Python deps from requirements.txt ..."
pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "Downloading Chromium for Playwright ..."
python -m playwright install chromium
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "Done. web_verify can launch headless Chromium."
