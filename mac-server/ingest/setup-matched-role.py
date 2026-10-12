#!/usr/bin/env python3
"""Create the ingest role, the one database login of the argos-ingest container.

The role is argos_matched_ingest: not a superuser, with full rights on the
application schema `app` and nothing outside it. Its password is generated once
into ~/.config/argos/matched-ingest/ingest.env, which nats/compose.yaml passes
to the container. Safe to run again: it repeats the same grants and password.
"""
import os
from pathlib import Path
import re
import secrets
import subprocess


def main():
    secret_dir = Path(os.environ.get("ARGOS_MATCH_SECRET_DIR", Path.home() / ".config/argos/matched-ingest"))
    secret_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    secret_file = secret_dir / "ingest.env"
    if not secret_file.exists():
        with open(secret_file, "x", opener=lambda path, flags: os.open(path, flags, 0o600)) as file:
            file.write(f"PGPASSWORD={secrets.token_hex(32)}\n")
    settings = dict(line.split("=", 1) for line in secret_file.read_text().splitlines() if line)
    password = settings.get("PGPASSWORD", "")
    if not re.fullmatch(r"[0-9a-f]{64}", password):
        raise SystemExit("Expected a generated 64-character hex database password")
    secret_file.chmod(0o600)
    sql = """
BEGIN;
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='argos_matched_ingest') THEN
        CREATE ROLE argos_matched_ingest LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
    END IF;
END $$;
GRANT CONNECT ON DATABASE argos TO argos_matched_ingest;
GRANT USAGE ON SCHEMA app TO argos_matched_ingest;
GRANT ALL ON ALL TABLES IN SCHEMA app TO argos_matched_ingest;
GRANT ALL ON ALL SEQUENCES IN SCHEMA app TO argos_matched_ingest;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA app TO argos_matched_ingest;
"""
    sql += f"ALTER ROLE argos_matched_ingest PASSWORD '{password}';\nCOMMIT;\n"
    result = subprocess.run(
        ["docker", "exec", "-i", "argos-postgres-postgres-1", "sh", "-c",
         'exec psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d argos'],
        input=sql, text=True, capture_output=True,
    )
    if result.returncode:
        raise SystemExit("Ingest role setup failed; check that PostgreSQL runs and the app schema exists")
    print(f"Ingest role ready. Credentials: {secret_file} (mode 0600).")


if __name__ == "__main__":
    main()
