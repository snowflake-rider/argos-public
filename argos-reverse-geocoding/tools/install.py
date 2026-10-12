"""Install the Mac API and provision a dedicated STM32 read token locally."""
import argparse
import ipaddress
import os
from pathlib import Path
import plistlib
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from argos_reverse.config import PRIVATE_DIR, read_env


def private_write(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(path, "w", opener=lambda p, flags: os.open(p, flags, 0o600)) as output:
        output.write(value)
    path.chmod(0o600)


def provision_database(path):
    """Insert-only login for app.environment; the password stays in the private directory."""
    def sql(database, statement):
        result = subprocess.run(
            ["docker", "exec", "-i", "argos-postgres-postgres-1", "sh", "-c",
             'exec psql -X -q -t -A -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$1"', "sh", database],
            input=statement, text=True, capture_output=True)
        if result.returncode:
            # SQL errors may include a password literal; do not print diagnostics.
            raise SystemExit("Environment database provisioning failed; apply "
                             "mac-server/postgres/migrations/20261012_018_environment.sql first.")
        return result.stdout.strip()

    exists = sql("postgres", "SELECT 1 FROM pg_roles WHERE rolname='argos_environment_writer';") == "1"
    if not path.exists():
        password = secrets.token_hex(32)
        sql("postgres", ("ALTER" if exists else "CREATE") + " ROLE argos_environment_writer LOGIN NOSUPERUSER "
            "NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD '" + password + "';")
        private_write(path, "ARGOS_ENVIRONMENT_DB_PASSWORD=" + password + "\n")
    path.chmod(0o600)
    sql("argos", "GRANT CONNECT ON DATABASE argos TO argos_environment_writer;\n"
        "GRANT USAGE ON SCHEMA app TO argos_environment_writer;\n"
        "GRANT INSERT ON app.environment TO argos_environment_writer;")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bind", required=True, help="Mac's private Wi-Fi/LAN IPv4 address")
    args = parser.parse_args()
    address = ipaddress.IPv4Address(args.bind)
    if not address.is_private or address.is_unspecified or address.is_loopback:
        parser.error("use the Mac's specific private LAN IPv4 address")
    PRIVATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    server = PRIVATE_DIR / "server.env"
    if not server.exists():
        private_write(server, "ARGOS_REVERSE_TOKEN=" + secrets.token_hex(32) + "\n")
    token = read_env(server).get("ARGOS_REVERSE_TOKEN", "")
    if not re.fullmatch(r"[0-9a-f]{64}", token):
        raise SystemExit("Invalid server.env token; expected 64 lowercase hexadecimal characters")
    server.chmod(0o600)
    naver = PRIVATE_DIR / "naver.env"
    if not naver.exists():
        private_write(naver, "NAVER_MAPS_CLIENT_ID=\nNAVER_MAPS_CLIENT_SECRET=\n")
    naver.chmod(0o600)
    provision_database(PRIVATE_DIR / "db.env")
    header = Path.home() / ".config/argos/stm32/argos_reverse_private.h"
    private_write(header, '#pragma once\n#define REVERSE_API_HOST "' + args.bind +
                  '"\n#define REVERSE_API_PORT 8768\n#define REVERSE_API_TOKEN "' + token + '"\n')
    runtime = Path.home() / ".local/share/argos/reverse-geocoding-venv"
    uv = shutil.which("uv")
    if not uv:
        raise SystemExit("Install uv before running this installer")
    if not (runtime / "bin/python").exists():
        subprocess.run([uv, "venv", "--python", "3.13", str(runtime)], check=True)
    subprocess.run([uv, "pip", "install", "--python", str(runtime / "bin/python"),
                    "-r", str(ROOT / "requirements.txt")], check=True)
    domain = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", domain + "/com.argos.reverse-geocoding"], capture_output=True)
    # Run a deployed copy outside the synced source directory. A launchd
    # process can otherwise stall resolving a CloudStorage working directory.
    deployed = Path.home() / ".local/share/argos/reverse-geocoding-service"
    deployed.mkdir(mode=0o700, parents=True, exist_ok=True)
    shutil.copytree(ROOT / "argos_reverse", deployed / "argos_reverse", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    plist = Path.home() / "Library/LaunchAgents/com.argos.reverse-geocoding.plist"
    plist.parent.mkdir(parents=True, exist_ok=True)
    config = {"Label": "com.argos.reverse-geocoding", "ProgramArguments": [str(runtime / "bin/python"),
              "-u", "-m", "argos_reverse", "--bind", args.bind], "WorkingDirectory": str(deployed),
              "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 10, "Umask": 63,
              "StandardOutPath": str(PRIVATE_DIR / "server.log"),
              "StandardErrorPath": str(PRIVATE_DIR / "server.log")}
    plist.write_bytes(plistlib.dumps(config))
    plist.chmod(0o600)
    subprocess.run(["launchctl", "bootstrap", domain, str(plist)], check=True)
    for attempt in range(20):
        try:
            with urllib.request.urlopen(f"http://{args.bind}:8768/health", timeout=1) as response:
                if response.status == 200:
                    break
        except (OSError, urllib.error.URLError):
            time.sleep(0.25)
    else:
        raise SystemExit("Service registered but health check failed; inspect the private server.log")
    print(f"API installed at http://{args.bind}:8768/v1/locations/latest")
    print(f"Naver key file: {naver}")
    print(f"STM32 configuration: {header} (mode 0600; keys not printed)")


if __name__ == "__main__":
    main()
