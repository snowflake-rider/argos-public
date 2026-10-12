#!/usr/bin/env python3
"""Pair the two project Pis for opt-in GPS sharing. Run on the Mac; no secrets logged."""
import json
from pathlib import Path
import secrets
import subprocess

ROOT = Path(__file__).resolve().parents[2]
PAIRS = [('pi0805', 'rider2', 'Rider 2', '100.64.10.2'),
         ('pi2304', 'rider1', 'Rider 1', '100.64.10.1')]

def ssh(host, command, data=None):
    return subprocess.run(['ssh', '-o', 'ConnectTimeout=5', host, command],
                          input=data, text=True, capture_output=True, check=True).stdout

# Each deployment rotates the scoped peer credential; the owners' API keys are untouched.
secret = secrets.token_urlsafe(32)
for host, peer_id, peer_name, peer_ip in PAIRS:
    # Stage changes before restarting; retain recoverable copies of replaced files.
    payload = dict(files={name: (ROOT/'gps-api/argos_gps'/name).read_text()
                          for name in ['team.py', 'server.py', 'uwb.py']},
                   config=dict(peer_id=peer_id, peer_name=peer_name,
                               peer_url=f'http://{peer_ip}:8766', peer_token=secret, gps_source='gpsd',
                               peer_uwb_address='AA02' if host == 'pi0805' else 'AA01',
                               uwb_db='~/argos-pi/gps-sensor-c/gps.db' if host == 'pi0805'
                               else '~/.local/state/argos-gps/gps.db'))
    script = '''import json, os, pathlib, shutil, sys, time
p=json.load(sys.stdin)
home=pathlib.Path.home()
app=home/'.local/share/argos-gps/app/gps-api/argos_gps'
backup=home/'.local/state/argos-team'/str(time.time_ns())
backup.mkdir(parents=True, mode=0o700)
config=home/'.config/argos-gps/team.json'
for file in [app/'server.py', app/'__main__.py', app/'team.py', app/'uwb.py', config]:
    if file.exists(): shutil.copy2(file, backup/file.name)
main=(app/'__main__.py').read_text()
if 'from .team import Team' not in main:
    main=main.replace('from .server import create_server', 'from .team import Team\\nfrom .server import create_server')
    main=main.replace('router=Router(args.osrm_url))', 'router=Router(args.osrm_url), team=Team.load(store))')
assert 'team=Team.load(store)' in main
for name, content in dict(p['files'], **{'__main__.py': main}).items():
    compile(content, name, 'exec')
    (app/name).write_text(content)
os.umask(0o077)
config.write_text(json.dumps(p['config']))
config.chmod(0o600)
'''
    # Shell command contains code only. Credentials travel exclusively over SSH stdin.
    import shlex
    ssh(host, 'python3 -c '+shlex.quote(script), json.dumps(payload))
for host, *_ in PAIRS:
    ssh(host, 'systemctl --user restart argos-gps-api && systemctl --user is-active argos-gps-api')
    print(host+': team API deployed; sharing defaults off')
