#!/usr/bin/env python3
"""Install Mac-owned OSRM-only SSH forwards over verified Tailscale names."""
import argparse
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import time

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--include-legacy-port', action='store_true', help='Also forward Pi loopback 5000 after its local OSRM is stopped')
parser.add_argument('--backup-dir', type=Path, required=True)
args = parser.parse_args()
args.backup_dir.mkdir(parents=True, exist_ok=True)
domain = 'gui/' + str(os.getuid())
agent_dir = Path.home() / 'Library/LaunchAgents'
project = Path(__file__).resolve().parent
managed_dir = project / 'runtime/launchagents'
log_dir = project / 'runtime/logs'
agent_dir.mkdir(parents=True, exist_ok=True)
managed_dir.mkdir(parents=True, exist_ok=True)
log_dir.mkdir(parents=True, exist_ok=True)
ports = [15000, 5000] if args.include_legacy_port else [15000]

for host in ['pi0805', 'pi2304']:
    label = 'com.argos.osrm-' + host + '-tunnel'
    path = agent_dir / (label + '.plist')
    # macOS denies background log writes into CloudStorage. Use its system log;
    # make snapshot-logs saves service status and logs into the Dropbox project.
    ssh = ['/usr/bin/ssh', '-y', '-NT',
           '-o', 'HostName=' + host + '.example-tailnet.ts.net',
           '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
           '-o', 'ProxyCommand=none', '-o', 'ProxyJump=none',
           '-o', 'ControlMaster=no', '-o', 'ControlPath=none',
           '-o', 'ConnectTimeout=8', '-o', 'ExitOnForwardFailure=yes',
           '-o', 'ServerAliveInterval=10', '-o', 'ServerAliveCountMax=3']
    for port in ports:
        ssh.extend(['-R', f'127.0.0.1:{port}:127.0.0.1:15000'])
    ssh.append(host)
    unit = {'Label': label, 'ProgramArguments': ssh, 'RunAtLoad': True,
            'KeepAlive': True, 'ThrottleInterval': 10}
    before = args.backup_dir / (label + '.plist')
    if path.exists() and not before.exists():
        shutil.copy2(path, before)
    exists = subprocess.run(['launchctl', 'print', domain + '/' + label], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    if exists:
        subprocess.run(['launchctl', 'bootout', domain + '/' + label], check=True)
    managed_path = managed_dir / path.name
    managed_path.write_bytes(plistlib.dumps(unit))
    managed_path.chmod(0o644)
    if path.exists() or path.is_symlink():
        path.unlink()
    path.symlink_to(managed_path)
    subprocess.run(['plutil', '-lint', str(path)], check=True)
    subprocess.run(['launchctl', 'enable', domain + '/' + label], check=True)
    subprocess.run(['launchctl', 'bootstrap', domain, str(path)], check=True)
    command = "curl --fail --silent --show-error --max-time 3 'http://127.0.0.1:15000/nearest/v1/bike/126.832,37.6584?number=1'"
    for attempt in range(15):
        check = subprocess.run(['ssh', '-o', 'HostName=' + host + '.example-tailnet.ts.net',
                                '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
                                '-o', 'ControlMaster=no', '-o', 'ControlPath=none',
                                '-o', 'ConnectTimeout=8', host, command],
                               capture_output=True, text=True, timeout=15)
        if check.returncode == 0 and json.loads(check.stdout).get('code') == 'Ok':
            print(json.dumps({'host': host, 'ports': ports, 'label': label, 'nearest': 'Ok'}), flush=True)
            break
        time.sleep(1)
    else:
        raise RuntimeError('OSRM tunnel did not become ready: ' + host)
