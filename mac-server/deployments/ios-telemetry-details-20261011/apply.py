"""Apply the approved device and latest-reading API adapter, preserving a rollback copy on each Pi."""
import hashlib
import json
from pathlib import Path
import subprocess
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
BASELINE = '12d075ad7e42591af047093577eb51afc55e13826e663479bdcdfe52dcf14295'
SOURCES = {name: (ROOT / 'gps-api/argos_gps' / name).read_text() for name in ('server.py', 'telemetry.py')}
TAG = 'ios-telemetry-details-' + datetime.now(ZoneInfo('Asia/Seoul')).strftime('%Y%m%d-%H%M%S')

REMOTE = r'''
import hashlib, json, pathlib, shutil, subprocess, time
from urllib.request import Request, urlopen
from urllib.error import HTTPError
payload = json.loads(PAYLOAD)
app = pathlib.Path.home() / '.local/share/argos-gps/app/gps-api/argos_gps'
backup = pathlib.Path.home() / '.local/state/argos-gps' / payload['tag']
original = (app / 'server.py').read_bytes()
assert hashlib.sha256(original).hexdigest() == payload['baseline'], 'Server changed; inspect before applying'
assert not (app / 'telemetry.py').exists(), 'Telemetry adapter already exists; inspect before applying'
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
    for name in ('telemetry.py', 'server.py'):
        temporary = app / (name + '.telemetry-next')
        temporary.write_text(payload['sources'][name])
        temporary.replace(app / name)
    subprocess.run(['systemctl', '--user', 'restart', 'argos-gps-api.service'], check=True, timeout=20)
    result = None
    for attempt in range(15):
        try:
            result = get('v1/telemetry')
            break
        except OSError:
            time.sleep(.2)
    assert result and result[0] == 200, 'Telemetry API did not return a snapshot'
    code, snapshot = result
    assert snapshot['device'] == payload['host'] and set(snapshot['data']['sensors']) == {'gps', 'uwb', 'radar', 'lora'}
    assert get('v1/telemetry', False)[0] == 401, 'Telemetry endpoint must require the owner token'
    assert get('v1/state')[0] == 200, 'GPS API regression'
    radar_code, radar = get('v1/rear-radar')
    after = pids()
    assert after == before, 'A sensor process changed during the API update'
    sensors = snapshot['data']['sensors']
    report.update(status='applied', sensor_pids_after=after,
                  telemetry_http=code, unauthenticated_http=401, gps_http=200, radar_http=radar_code,
                  inventory={name: item['state'] for name, item in snapshot['data']['inventory'].items() if isinstance(item, dict) and 'state' in item},
                  sensors={name: {'state': item['state'], 'freshness': item['freshness'], 'age_ms': item.get('age_ms')} for name, item in sensors.items()},
                  lora_http=get('v1/lora')[0],
                  source_sha256={name: hashlib.sha256((app / name).read_bytes()).hexdigest() for name in payload['sources']})
except BaseException:
    shutil.copy2(backup / 'server.py', app / 'server.py')
    (app / 'telemetry.py').unlink(missing_ok=True)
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
