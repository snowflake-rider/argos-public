"""Apply the approved LoRa API adapter, preserving a rollback copy on each Pi."""
import hashlib
import json
from pathlib import Path
import subprocess
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
BASELINE = '48a1bf3d89e70b8c9808eb090e7bf3fb49b0a2d0b23df2b0e7c9b6f5790b8857'
SOURCES = {name: (ROOT / 'gps-api/argos_gps' / name).read_text() for name in ('server.py', 'lora.py')}
TAG = 'ios-telemetry-lora-' + datetime.now(ZoneInfo('Asia/Seoul')).strftime('%Y%m%d-%H%M%S')

REMOTE = r'''
import hashlib, json, pathlib, shutil, subprocess, time
from urllib.request import Request, urlopen
from urllib.error import HTTPError
payload = json.loads(PAYLOAD)
app = pathlib.Path.home() / '.local/share/argos-gps/app/gps-api/argos_gps'
backup = pathlib.Path.home() / '.local/state/argos-gps' / payload['tag']
original = (app / 'server.py').read_bytes()
assert hashlib.sha256(original).hexdigest() == payload['baseline'], 'Server changed; inspect before applying'
assert not (app / 'lora.py').exists(), 'LoRa adapter already exists; inspect before applying'
for name, source in payload['sources'].items():
    compile(source, name, 'exec')
units = ['argos-lora.service', 'argos-gpsd.service', 'argos-rear-radar.service',
         'gps-sensor-gpsd.service' if payload['host'] == 'pi0805' else 'argos-gps-jetstream.service']
def pids():
    return {unit: subprocess.check_output(['systemctl', '--user', 'show', unit, '-p', 'MainPID', '--value'], text=True).strip() for unit in units}
before = pids()
token = (pathlib.Path.home() / '.config/argos-gps/api-token').read_text().strip()
def get(path, authenticated=True):
    request = Request('http://' + payload['address'] + ':8766/' + path,
                      headers={'Authorization': 'Bearer ' + token} if authenticated else {})
    try:
        with urlopen(request, timeout=4) as reply:
            return reply.status, json.load(reply)
    except HTTPError as error:
        with error:
            return error.code, json.load(error)
assert get('v1/state')[0] == 200, 'Baseline GPS API is unavailable'
backup.mkdir(parents=True, exist_ok=False)
shutil.copy2(app / 'server.py', backup / 'server.py')
report = {'device': payload['host'], 'backup': str(backup), 'sensor_pids_before': before}
try:
    for name in ('lora.py', 'server.py'):
        temporary = app / (name + '.telemetry-next')
        temporary.write_text(payload['sources'][name])
        temporary.replace(app / name)
    subprocess.run(['systemctl', '--user', 'restart', 'argos-gps-api.service'], check=True, timeout=20)
    result = None
    for attempt in range(15):
        try:
            result = get('v1/lora')
            break
        except OSError:
            time.sleep(.2)
    assert result and result[0] == 200, 'LoRa API did not return a snapshot'
    code, snapshot = result
    assert snapshot['device'] == payload['host'] and snapshot['data']['sensor'] == 'lora'
    assert get('v1/lora', False)[0] == 401, 'LoRa endpoint must require the owner token'
    assert get('v1/state')[0] == 200, 'GPS API regression'
    radar_code, radar = get('v1/rear-radar')
    after = pids()
    assert after == before, 'A sensor process changed during the API update'
    sample = snapshot['data'].get('sample') or {}
    report.update(status='applied', sensor_pids_after=after,
                  lora_http=code, unauthenticated_http=401, gps_http=200, radar_http=radar_code,
                  lora_state=snapshot['data']['state'], lora_age_ms=snapshot['data'].get('age_ms'),
                  connected=sample.get('connected'), delivery_confirmed=sample.get('delivery_confirmed'),
                  fix_valid=sample.get('fix_valid'),
                  source_sha256={name: hashlib.sha256((app / name).read_bytes()).hexdigest() for name in payload['sources']})
except BaseException:
    shutil.copy2(backup / 'server.py', app / 'server.py')
    (app / 'lora.py').unlink(missing_ok=True)
    subprocess.run(['systemctl', '--user', 'restart', 'argos-gps-api.service'], check=True, timeout=20)
    raise
print(json.dumps(report))
'''

for host, address in [('pi0805', '100.64.10.1'), ('pi2304', '100.64.10.2')]:
    payload = json.dumps(dict(host=host, address=address, sources=SOURCES, tag=TAG, baseline=BASELINE))
    script = REMOTE.replace('PAYLOAD', repr(payload), 1)
    result = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5', host, 'python3', '-'],
                            input=script, text=True, capture_output=True, timeout=60, check=True)
    report = json.loads(result.stdout)
    (HERE / (host + '.json')).write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report), flush=True)
