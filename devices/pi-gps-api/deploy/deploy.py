#!/usr/bin/env python3
"""Install the Pi phone API (gps-api) on both rider Pis and pair them.

Run on the Mac. Copies devices/pi-gps-api/argos_gps to each Pi, removes modules that no
longer exist in the source, writes each Pi's pairing file with a fresh shared
credential, and restarts argos-gps-api. No secret is printed or logged.
"""
import json
from pathlib import Path
import secrets
import shlex
import subprocess

SOURCE = Path(__file__).resolve().parents[1] / 'argos_gps'
# (host, the peer's id, the peer's display name, the peer's Tailscale IPv4)
PAIRS = [('pi0805', 'rider2', 'Rider 2', '100.64.10.3'),
         ('pi2305', 'rider1', 'Rider 1', '100.64.10.1')]

# Runs on the Pi. Replaced files are kept under ~/.local/state/argos-team/<time>/.
INSTALL = '''import json, os, pathlib, shutil, sys, time
p = json.load(sys.stdin)
home = pathlib.Path.home()
app = home/'.local/share/argos-gps/app/gps-api/argos_gps'
config = home/'.config/argos-gps/team.json'
backup = home/'.local/state/argos-team'/str(time.time_ns())
backup.mkdir(parents=True, mode=0o700)
for file in [*app.glob('*.py'), config]:
    if file.exists():
        shutil.copy2(file, backup/file.name)
for name, content in p['files'].items():
    compile(content, name, 'exec')
for file in app.glob('*.py'):
    if file.name not in p['files']:
        file.unlink()
for name, content in p['files'].items():
    (app/name).write_text(content)
os.umask(0o077)
config.write_text(json.dumps(p['config']))
config.chmod(0o600)
'''


def ssh(host, command, data=None):
    return subprocess.run(['ssh', '-o', 'ConnectTimeout=5', host, command],
                          input=data, text=True, capture_output=True, check=True).stdout


def main():
    files = {path.name: path.read_text() for path in sorted(SOURCE.glob('*.py'))}
    # Each deployment rotates the credential the two Pis use with each other;
    # the phones' API tokens are untouched.
    secret = secrets.token_urlsafe(32)
    for host, peer_id, peer_name, peer_ip in PAIRS:
        config = dict(peer_id=peer_id, peer_name=peer_name,
                      peer_url=f'http://{peer_ip}:8766', peer_token=secret, gps_source='gpsd')
        # The command holds code only; the credential travels over SSH stdin.
        ssh(host, 'python3 -c ' + shlex.quote(INSTALL), json.dumps(dict(files=files, config=config)))
    for host, *_ in PAIRS:
        ssh(host, 'systemctl --user restart argos-gps-api && systemctl --user is-active argos-gps-api')
        print(host + ': phone API deployed')


if __name__ == '__main__':
    main()
