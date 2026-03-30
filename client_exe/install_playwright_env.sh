#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
echo "Installing Python deps from requirements.txt ..."
pip install -r requirements.txt
echo "Downloading Chromium for Playwright ..."
python -m playwright install chromium
echo "Done. web_verify can launch headless Chromium."
