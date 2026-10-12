#!/usr/bin/env python3
"""Provision the read-only PostgreSQL role that the Grafana Cloud data source uses."""
import os
from pathlib import Path
import secrets
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'postgres'))
import roles

secret_dir = Path(os.environ.get('ARGOS_GRAFANA_SECRET_DIR', str(Path.home() / '.config/argos/grafana')))
secret_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
secret_dir.chmod(0o700)
env_file = secret_dir / 'grafana.env'
if not env_file.exists():
    with os.fdopen(os.open(env_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as f:
        f.write(f'ARGOS_GRAFANA_DB_PASSWORD={secrets.token_hex(24)}\n')
env_file.chmod(0o600)
settings = dict(line.split('=', 1) for line in env_file.read_text().splitlines() if line and not line.startswith('#'))

if not roles.ensure('grafana_reader', settings['ARGOS_GRAFANA_DB_PASSWORD']):
    raise SystemExit('Grafana role setup failed; check that PostgreSQL runs and the app schema exists.')
print('Grafana role ready. Password: ARGOS_GRAFANA_DB_PASSWORD in', env_file)
