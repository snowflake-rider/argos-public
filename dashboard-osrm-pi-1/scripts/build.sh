#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 scripts/prepare_frontend.py
cd vendor/osrm-frontend
npm ci --no-audit --no-fund
npm run build
cd ../..
mkdir -p dist
rsync -a vendor/osrm-frontend/dist/ dist/
cp web/* dist/
