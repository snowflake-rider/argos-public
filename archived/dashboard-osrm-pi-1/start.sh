#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p results
if ! systemctl --user is-active --quiet argos-osrm-frontend.service; then
  systemd-run --user --unit=argos-osrm-frontend --collect \
    --working-directory="$PWD" \
    --property="StandardOutput=append:$PWD/results/server.log" \
    --property="StandardError=append:$PWD/results/server.log" "$PWD/run.sh"
fi
for attempt in {1..30}; do
  if curl --silent --fail http://127.0.0.1:9966/config.js >/dev/null; then break; fi
  sleep .2
done
curl --silent --fail http://127.0.0.1:9966/config.js >/dev/null
if ! systemctl --user is-active --quiet argos-osrm-browser.service; then
  systemd-run --user --unit=argos-osrm-browser --collect \
    --working-directory="$PWD" \
    --property="StandardOutput=append:$PWD/results/browser.log" \
    --property="StandardError=append:$PWD/results/browser.log" "$PWD/open.sh"
fi
