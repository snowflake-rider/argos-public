#!/usr/bin/env python3
"""Mac-only bootstrap helper for the user-authorized pi2305 installation.

Read the remote shell script from stdin. No password is stored in this file;
--sudo uses the existing pi0805 credential explicitly confirmed by the owner.
Bootstrap completed; subsequent operations use the enrolled Tailscale name.
"""

import argparse
from pathlib import Path
import re
import shlex
import subprocess
import sys

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--host", default="pi2305.example-tailnet.ts.net")
parser.add_argument("--sudo", action="store_true")
args = parser.parse_args()
script = sys.stdin.read()
if not script.strip():
    parser.error("a shell script is required on stdin")

home_dir = Path.home()
command = [
    "ssh", "-F", "/dev/null",
    "-i", str(home_dir / ".ssh/pi2305_ed25519"),
    "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
    "-o", "StrictHostKeyChecking=yes", "-o", "HostKeyAlias=pi2305",
    "-o", "UserKnownHostsFile=" + str(home_dir / ".ssh/pi2305_known_hosts"),
    "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=15",
    "-o", "ServerAliveCountMax=3", "-o", "ClearAllForwardings=yes",
    "-o", "ForwardAgent=no", "pi@" + args.host,
]
password_input = None
remote_command = "sh -eu -c " + shlex.quote(script)
if args.sudo:
    instructions = Path(__file__).resolve().parents[3] / "devices/pi/AGENTS.md"
    match = re.search(
        r"SSH: `ssh pi0805` \(user `pi`\), password `([^`]+)`",
        instructions.read_text(),
    )
    if not match:
        raise SystemExit("The confirmed bootstrap credential is unavailable.")
    password_input = match.group(1) + "\n"
    remote_command = "sudo -S -p '' " + remote_command
command.append(remote_command)
result = subprocess.run(command, input=password_input, text=True)
raise SystemExit(result.returncode)
