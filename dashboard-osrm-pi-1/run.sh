#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p results data
args=(--listen 127.0.0.1)
tailscale_address=$(ip -j -4 addr show dev tailscale0 2>/dev/null | python3 -c 'import json,sys; rows=json.load(sys.stdin); print(next((a["local"] for r in rows for a in r.get("addr_info",[]) if a.get("family")=="inet"), ""))' || true)
if [[ -n "$tailscale_address" ]]; then args+=(--listen "$tailscale_address"); fi
exec python3 server/app.py "${args[@]}" --backend "${OSRM_BACKEND_URL:-http://127.0.0.1:5000}" "$@"
