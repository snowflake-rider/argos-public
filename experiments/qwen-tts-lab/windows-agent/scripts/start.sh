#!/usr/bin/env bash
set -euo pipefail
VOICE_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$VOICE_ROOT"
exec .venv/bin/python scripts/serve.py "$@"
