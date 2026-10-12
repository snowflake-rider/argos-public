#!/usr/bin/env python3
"""Install the pinned Beszel hub and provision the Argos Pis from the Mac."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import secrets
import shlex
import shutil
import subprocess
import tarfile
import time
import urllib.error
import urllib.request

VERSION = "0.21.0"
BASE = Path(__file__).resolve().parent
WORKSPACE = BASE.parent.parent
PRIVATE = Path.home() / ".config/argos/beszel"
RUNTIME = Path.home() / ".local/share/argos/beszel"
CACHE = Path.home() / ".cache/argos/beszel" / f"v{VERSION}"
URL = "http://127.0.0.1:8090"
LABEL = "com.argos.beszel"
HOSTS = {
    "pi0805": "100.64.10.1",
    "pi2304": "100.64.10.2",
    "pi2305": "100.64.10.3",
}
# The owner confirmed that pi2305 uses pi0805's retained login.
SUDO_CREDENTIAL_HOSTS = {"pi2305": "pi0805"}
ASSETS = {
    "beszel_darwin_arm64.tar.gz": "696c57303bdda666839b691da53647ffeae8acc71d1aee5e06300f0e88c7fac3",
    "beszel-agent_linux_arm64.tar.gz": "82804205a370a790679e836c3c3d658bc804205517e1c3f676dba9fad064ade5",
}


def run(args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def private_write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as target:
        target.write(content)
    path.chmod(0o600)


def asset(name):
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / name
    if not path.exists():
        urllib.request.urlretrieve(
            f"https://github.com/henrygd/beszel/releases/download/v{VERSION}/{name}", path
        )
    if hashlib.sha256(path.read_bytes()).hexdigest() != ASSETS[name]:
        raise RuntimeError(f"Release checksum mismatch: {name}")
    return path


def api(path, data=None, token=None, method=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = token
    request = urllib.request.Request(
        URL + path,
        data=None if data is None else json.dumps(data).encode(),
        headers=headers,
        method=method,
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def login():
    return api("/api/collections/users/auth-with-password", {
        "identity": (PRIVATE / "admin-email").read_text().strip(),
        "password": (PRIVATE / "admin-password").read_text().strip(),
    })


def install_hub():
    os.umask(0o077)
    for directory in (PRIVATE, RUNTIME, RUNTIME / "bin", RUNTIME / "data", RUNTIME / "logs"):
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    binary = RUNTIME / "bin/beszel"
    staged_binary = binary.with_suffix(".new")
    with tarfile.open(asset("beszel_darwin_arm64.tar.gz")) as archive:
        with archive.extractfile("beszel") as source, staged_binary.open("wb") as target:
            shutil.copyfileobj(source, target)
    staged_binary.chmod(0o755)
    staged_binary.replace(binary)
    if not (PRIVATE / "admin-email").exists():
        private_write(PRIVATE / "admin-email", "admin@argos.local\n")
    if not (PRIVATE / "admin-password").exists():
        private_write(PRIVATE / "admin-password", secrets.token_urlsafe(24) + "\n")
    plist_path = Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
    plist = {
        "Label": LABEL,
        "ProgramArguments": [str(binary), "serve", "--http", "127.0.0.1:8090", "--dir", str(RUNTIME / "data")],
        "WorkingDirectory": str(RUNTIME),
        "EnvironmentVariables": {"APP_URL": URL, "CHECK_UPDATES": "false"},
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 10,
        "StandardOutPath": str(RUNTIME / "logs/hub.log"),
        "StandardErrorPath": str(RUNTIME / "logs/hub-error.log"),
    }
    plist_path.parent.mkdir(parents=True, exist_ok=True)
    plist_path.write_bytes(plistlib.dumps(plist))
    run(["plutil", "-lint", str(plist_path)])
    domain = f"gui/{os.getuid()}"
    loaded = subprocess.run(["launchctl", "print", f"{domain}/{LABEL}"], capture_output=True).returncode == 0
    if loaded:
        run(["launchctl", "bootout", f"{domain}/{LABEL}"])
    run(["launchctl", "bootstrap", domain, str(plist_path)])
    for _ in range(30):
        try:
            api("/api/health")
            break
        except (urllib.error.URLError, TimeoutError):
            time.sleep(0.5)
    else:
        raise RuntimeError("Hub did not become ready; inspect the private hub logs")
    if api("/api/beszel/first-run")["firstRun"]:
        api("/api/beszel/create-user", {
            "email": (PRIVATE / "admin-email").read_text().strip(),
            "password": (PRIVATE / "admin-password").read_text().strip(),
        })
    register_systems(HOSTS)
    print(f"Hub ready: {URL}; login password: {PRIVATE / 'admin-password'}", flush=True)


def register_systems(hosts):
    """Register selected Pis on the running hub without restarting it."""
    auth = login()
    token = auth["token"]
    info = api("/api/beszel/info", token=token)
    systems = api("/api/collections/systems/records?perPage=100", token=token)["items"]
    fingerprints = api("/api/collections/fingerprints/records?perPage=100", token=token)["items"]
    for host, address in hosts.items():
        system = next((item for item in systems if item["name"] == host), None)
        if system is None:
            system = api("/api/collections/systems/records", {
                "name": host, "host": address, "port": "45876", "users": [auth["record"]["id"]],
            }, token)
        elif system["host"] != address or str(system["port"]) != "45876":
            raise RuntimeError(f"Existing {host} registration has different connection settings")
        fingerprint = next((item for item in fingerprints if item["system"] == system["id"]), None)
        if fingerprint is None:
            fingerprint = api("/api/collections/fingerprints/records", {
                "system": system["id"], "token": secrets.token_urlsafe(32),
            }, token)
        private_write(PRIVATE / f"{host}.env", (
            f'LISTEN="{address}:45876"\nKEY="{info["key"]}"\n'
            f'TOKEN="{fingerprint["token"]}"\nPRIMARY_SENSOR="cpu_thermal"\n'
        ))
        print(f"Registered {host}: {address}:45876", flush=True)


def sudo_password(host):
    text = (WORKSPACE / "AGENTS.md").read_text()
    credential_host = SUDO_CREDENTIAL_HOSTS.get(host, host)
    match = re.search(r"`" + re.escape(credential_host) + r"`\s*:\s*password:\s*`([^`]+)`", text)
    if not match:
        raise RuntimeError(f"No stored sudo credential found for {host}")
    return match.group(1)


def deploy_agents(hosts):
    archive = asset("beszel-agent_linux_arm64.tar.gz")
    for host in hosts:
        password = sudo_password(host)
        stage = "/home/pi/.cache/argos-beszel-install"
        run(["ssh", "-o", "BatchMode=yes", host, f"umask 077; mkdir -p {shlex.quote(stage)}"])
        run(["scp", "-q", str(archive), str(BASE / "install-agent.sh"), str(BASE / "beszel-agent.service"), f"{host}:{stage}/"])
        run(["scp", "-q", str(PRIVATE / f"{host}.env"), f"{host}:{stage}/agent.env"])
        command = f"sudo -S -p '' /bin/sh {shlex.quote(stage)}/install-agent.sh {shlex.quote(stage)}"
        run(["ssh", "-o", "BatchMode=yes", host, command], input=password + "\n", text=True)
        run(["ssh", "-o", "BatchMode=yes", host, f"rm -f -- {stage}/agent.env"])
        print(f"Installed Beszel agent on {host}", flush=True)


def status():
    auth = login()
    systems = api("/api/collections/systems/records?perPage=100", token=auth["token"])["items"]
    print(json.dumps([{key: system.get(key) for key in ("id", "name", "host", "port", "status", "info", "updated")} for system in systems], indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("hub", "register", "agents", "status"))
    parser.add_argument("--host", choices=HOSTS, help="Limit register or agents to one Pi (default: all)")
    args = parser.parse_args()
    if args.host and args.action not in ("register", "agents"):
        parser.error("--host applies only to register and agents")
    if args.action in ("register", "agents"):
        hosts = {args.host: HOSTS[args.host]} if args.host else HOSTS
        {"register": register_systems, "agents": deploy_agents}[args.action](hosts)
    else:
        {"hub": install_hub, "status": status}[args.action]()
