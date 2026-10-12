#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -x ingest/.venv/bin/python ]; then uv venv ingest/.venv; fi
uv pip install --python ingest/.venv/bin/python -r ingest/requirements.txt
ingest/.venv/bin/python nats/setup.py
docker compose -f video-ingest/compose.yaml up -d --build
echo 'Primary services started.'
