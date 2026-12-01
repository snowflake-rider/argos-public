#!/usr/bin/env python3
"""Create the ingest role, the one database login of the argos-ingest container.

The role is argos_matched_ingest, defined in ../postgres/sql/roles/. Its
password is generated once into ~/.config/argos/matched-ingest/ingest.env,
which nats/compose.yaml passes to the container. Safe to run again: it repeats
the same grants and password.
"""
import os
from pathlib import Path
import re
import secrets
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "postgres"))
import roles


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
    if not roles.ensure("argos_matched_ingest", password):
        raise SystemExit("Ingest role setup failed; check that PostgreSQL runs and the app schema exists")
    print(f"Ingest role ready. Credentials: {secret_file} (mode 0600).")


if __name__ == "__main__":
    main()
