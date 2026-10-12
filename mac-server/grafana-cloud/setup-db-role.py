#!/usr/bin/env python3
"""Provision the read-only PostgreSQL role that the Grafana Cloud data source uses."""
import os
from pathlib import Path
import secrets
import subprocess

base = Path(__file__).resolve().parent
secret_dir = Path(os.environ.get('ARGOS_GRAFANA_SECRET_DIR', str(Path.home() / '.config/argos/grafana')))
secret_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
secret_dir.chmod(0o700)
env_file = secret_dir / 'grafana.env'
if env_file.exists():
    settings = dict(line.split('=', 1) for line in env_file.read_text().splitlines() if line and not line.startswith('#'))
else:
    settings = {
        'GF_SECURITY_ADMIN_PASSWORD': secrets.token_hex(24),
        'ARGOS_GRAFANA_DB_PASSWORD': secrets.token_hex(24),
    }
    with os.fdopen(os.open(env_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as f:
        f.write(''.join(f'{key}={value}\n' for key, value in settings.items()))
env_file.chmod(0o600)
admin_file = secret_dir / 'admin-password'
with os.fdopen(os.open(admin_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as f:
    f.write(settings['GF_SECURITY_ADMIN_PASSWORD'] + '\n')
admin_file.chmod(0o600)

# Password travels over stdin, never as a process argument or command output.
password_literal = "'" + settings['ARGOS_GRAFANA_DB_PASSWORD'].replace("'", "''") + "'"
sql = r"""\set ON_ERROR_STOP on
BEGIN;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'grafana_reader') THEN
    CREATE ROLE grafana_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
  END IF;
END $$;
ALTER ROLE grafana_reader PASSWORD """ + password_literal + """;
ALTER ROLE grafana_reader CONNECTION LIMIT 10;
ALTER ROLE grafana_reader SET default_transaction_read_only = on;
ALTER ROLE grafana_reader SET statement_timeout = '15s';
GRANT CONNECT ON DATABASE argos TO grafana_reader;
GRANT USAGE ON SCHEMA app TO grafana_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA app TO grafana_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA app GRANT SELECT ON TABLES TO grafana_reader;
COMMIT;
"""
subprocess.run([
    'docker', 'exec', '-i', 'argos-postgres-postgres-1', 'sh', '-c',
    'exec psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d argos',
], input=sql, text=True, check=True)
print('Admin password file:', admin_file)
