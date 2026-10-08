#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p results data/chromium-profile
echo "$$" > results/chromium.pid
export DISPLAY="${DISPLAY:-:0}"
export XAUTHORITY="${XAUTHORITY:-$HOME/.Xauthority}"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
exec chromium --user-data-dir="$PWD/data/chromium-profile" --no-first-run \
  --no-default-browser-check --password-store=basic --window-size=1500,960 \
  --app=http://127.0.0.1:9966/
