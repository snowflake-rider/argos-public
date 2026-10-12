#!/usr/bin/env python3
"""Provision a local, read-only database browser without logging credentials."""
import json
import os
from pathlib import Path
import secrets
import subprocess

ROOT = Path(__file__).resolve().parent
SECRET_DIR = Path.home() / ".config/argos/db-viewer"
SECRET_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
os.chmod(SECRET_DIR, 0o700)
SECRET_FILE = SECRET_DIR / "login.json"


def sql(database, statement):
    result = subprocess.run(
        ["docker", "exec", "-i", "argos-postgres-postgres-1", "sh", "-c",
         'exec psql -X -q -t -A -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$1"',
         "sh", database], input=statement, text=True, capture_output=True,
    )
    if result.returncode:
        # SQL errors may include a password literal; do not print diagnostics.
        raise SystemExit("Database viewer provisioning failed; no credentials logged.")
    return result.stdout.strip()


exists = sql("postgres", "SELECT 1 FROM pg_roles WHERE rolname='argos_viewer';") == "1"
if SECRET_FILE.exists():
    login = json.loads(SECRET_FILE.read_text())
elif exists:
    raise SystemExit("argos_viewer already exists but its local login file is missing.")
else:
    login = {"server": "postgres", "username": "argos_viewer",
             "password": secrets.token_urlsafe(32), "database": "argos"}
    fd = os.open(SECRET_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as handle:
        json.dump(login, handle)

if not exists:
    password = login["password"].replace("'", "''")
    sql("postgres", "CREATE ROLE argos_viewer LOGIN NOSUPERUSER NOCREATEDB "
        "NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD '" + password + "';")
sql("postgres", "ALTER ROLE argos_viewer SET default_transaction_read_only=on;\n"
    "ALTER ROLE argos_viewer SET statement_timeout='30s';")
for database in ("argos",):
    sql(database, f'GRANT CONNECT ON DATABASE "{database}" TO argos_viewer;\n'
        "GRANT USAGE ON SCHEMA app TO argos_viewer;\n"
        "GRANT SELECT ON ALL TABLES IN SCHEMA app TO argos_viewer;\n"
        "ALTER DEFAULT PRIVILEGES FOR ROLE root IN SCHEMA app "
        "GRANT SELECT ON TABLES TO argos_viewer;")

print("Read-only login stored at " + str(SECRET_FILE))
