#!/usr/bin/env python3
"""Provision the existing local Postgres container without printing credentials."""
import os
from pathlib import Path
import re
import secrets
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "postgres"))
import roles


def main():
    secret_dir = Path(os.environ.get("ARGOS_API_SECRET_DIR", Path.home() / ".config/argos/api"))
    secret_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    secret_file = secret_dir / "api.env"
    if not secret_file.exists():
        with open(secret_file, "x", opener=lambda path, flags: os.open(path, flags, 0o600)) as f:
            f.write(f"PGPASSWORD={secrets.token_hex(32)}\nARGOS_API_TOKEN={secrets.token_hex(32)}\n")
    settings = dict(line.split("=", 1) for line in secret_file.read_text().splitlines() if line)
    for name in ("PGPASSWORD", "ARGOS_API_TOKEN"):
        if not re.fullmatch(r"[0-9a-f]{64}", settings.get(name, "")):
            raise SystemExit(f"Invalid {name} in secret file; expected a generated 64-character hex value")
    secret_file.chmod(0o600)
    if not roles.ensure("argos_api_reader", settings["PGPASSWORD"]):
        raise SystemExit("API role setup failed; check that Postgres and the ingestion schema are installed")
    print(f"API database role ready. Credentials stored at {secret_file} (mode 0600).")


if __name__ == "__main__":
    main()
