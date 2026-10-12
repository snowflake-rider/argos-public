#!/usr/bin/env python3
"""Provision a local, read-only database browser without logging credentials."""
import json
import os
from pathlib import Path
import secrets
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "postgres"))
import roles

SECRET_DIR = Path.home() / ".config/argos/db-viewer"
SECRET_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
os.chmod(SECRET_DIR, 0o700)
SECRET_FILE = SECRET_DIR / "login.json"

if SECRET_FILE.exists():
    login = json.loads(SECRET_FILE.read_text())
elif roles.exists("argos_viewer"):
    raise SystemExit("argos_viewer already exists but its local login file is missing.")
else:
    login = {"server": "postgres", "username": "argos_viewer",
             "password": secrets.token_urlsafe(32), "database": "argos"}
    fd = os.open(SECRET_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as handle:
        json.dump(login, handle)

if not roles.ensure("argos_viewer", login["password"]):
    raise SystemExit("Database viewer provisioning failed; no credentials logged.")
print("Read-only login stored at " + str(SECRET_FILE))
