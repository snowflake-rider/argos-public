#!/usr/bin/env python3
"""Stage one sensor release, test it, and install without activating services."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import shlex
import subprocess
import tarfile
from datetime import datetime, timezone

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = ROOT / 'argos-pi'
HOSTS = ('pi0805', 'pi2304')
BINARIES = (
    'src/build/linux/arm64/release/gps-recorder',
    'src/build/linux/arm64/release/find-modules',
    'src/build/linux/arm64/release/uwb-sensor',
    'jetstream/build/argos-sensor-stream',
    'jetstream/build/argos-gps-jetstream',
    'jetstream/build/argos-gps-live',
    'jetstream/build/argos-gps-matcher',
    'cli/build/argosctl',
    'cli/build/find-modules',
    'lora/build/argos-lora',
    'rear-radar-c/build/argos-radar',
)
TEST_BINARIES = (
    'src/build/linux/arm64/release/test-find-module',
    'src/build/linux/arm64/release/test-uwb-recorder',
    'src/build/linux/arm64/release/test-uwb-sensor',
    'src/build/linux/arm64/release/test-gpsd',
    'src/build/linux/arm64/release/test-db-writer',
    'src/build/linux/arm64/release/test-gps-protobuf',
    'src/build/linux/arm64/release/test-osrm-client',
    'jetstream/build/test-forwarder',
    'jetstream/build/test-match',
    'jetstream/build/test-matcher',
    'jetstream/build/test-live',
    'jetstream/build/test-sensor-stream',
    'cli/build/test-argosctl',
    'lora/build/test-protocol',
    'rear-radar-c/build/test-protocol',
)
UNITS = (
    'gps-sensor-gpsd.service', 'argos-gps-jetstream.service',
    'argos-gps-live.service', 'argos-gps-matcher.service',
    'argos-lora.service', 'argos-rear-radar.service',
)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_json(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, indent=2) + '\n')


def ssh(host: str, command: str, *, data: bytes | None = None,
        check: bool = True) -> subprocess.CompletedProcess:
    result = subprocess.run(['ssh', '-o', 'BatchMode=yes', host, command],
                            input=data, capture_output=True)
    if check and result.returncode:
        raise RuntimeError(f'{host}: command failed ({result.returncode}): '
                           + result.stderr.decode(errors='replace')[-3000:])
    return result


def meta() -> dict:
    return json.loads((HERE / 'release.json').read_text())


def stage(m: dict) -> str:
    return '/home/pi/.local/state/argos-releases/' + m['release_id']


def prepare() -> None:
    if (HERE / 'release.json').exists():
        raise RuntimeError('Snapshot already exists; preserve it rather than overwrite.')
    names = [line.strip() for line in (SOURCE / 'config/sensors-package.files').read_text().splitlines()
             if line.strip() and not line.startswith('#')]
    if len(names) != len(set(names)) or any(Path(n).is_absolute() or '..' in Path(n).parts for n in names):
        raise RuntimeError('Invalid package allowlist')
    files = {name: (SOURCE / name).read_bytes() for name in sorted(names)}
    manifest = ''.join(f'{digest(data)}  {name}\n' for name, data in files.items())
    source_hash = digest(manifest.encode())
    release_id = 'paired-20261011-' + source_hash[:12]
    with tarfile.open(HERE / 'source.tar.gz', 'w:gz') as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = (SOURCE / name).stat().st_mode & 0o777
            info.mtime = 0
            archive.addfile(info, io.BytesIO(data))
    (HERE / 'source.sha256').write_text(manifest)
    (HERE / 'source.files').write_text('\n'.join(files) + '\n')
    (HERE / 'binaries.files').write_text('\n'.join(BINARIES) + '\n')
    write_json(HERE / 'release.json', {
        'release_id': release_id,
        'created_at_utc': datetime.now(timezone.utc).isoformat(),
        'source_manifest_sha256': source_hash,
        'source_archive_sha256': digest((HERE / 'source.tar.gz').read_bytes()),
        'source_file_count': len(files),
        'compiled_source_manifest': 'source.sha256',
        'build_host': 'pi0805',
        'target_architecture': 'aarch64',
        'policy': 'Common source and native binaries; per-device live config and ingestion modes preserved; no service activation.',
    })
    print(release_id, flush=True)


def build() -> None:
    m = meta()
    base = stage(m)
    for host in HOSTS:
        ssh(host, 'umask 077; mkdir -p ' + shlex.quote(base + '/source'))
        ssh(host, 'tar -xzf - -C ' + shlex.quote(base + '/source'), data=(HERE / 'source.tar.gz').read_bytes())
        for name in ('source.sha256', 'source.files', 'binaries.files', 'release.json'):
            ssh(host, 'cat > ' + shlex.quote(base + '/' + name), data=(HERE / name).read_bytes())
        ssh(host, 'cd ' + shlex.quote(base + '/source') + ' && sha256sum -c ../source.sha256 >/dev/null')
    commands = '''set -eu
export PATH="$HOME/.local/bin:$PATH"
cd STAGE/source
make test-sensors
make -C jetstream test-direct
make -C lora all test
make -C rear-radar-c all test
'''.replace('STAGE', shlex.quote(base))
    log = HERE / 'build-and-native-tests.log'
    with log.open('wb') as output:
        result = subprocess.run(['ssh', '-o', 'BatchMode=yes', 'pi0805', 'sh -s'],
                                input=commands.encode(), stdout=output, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError(f'Build/tests failed; inspect {log}')
    print('Pi0805 build and native tests passed.', flush=True)
    names = list(BINARIES) + list(TEST_BINARIES)
    available = ssh('pi0805', 'cd ' + shlex.quote(base + '/source') + ' && for p in '
                    + ' '.join(shlex.quote(n) for n in names) + '; do test -f "$p" || { printf "Missing: %s\\n" "$p"; exit 1; }; done')
    del available
    archive = ssh('pi0805', 'cd ' + shlex.quote(base + '/source') + ' && tar -czf - -- '
                  + ' '.join(shlex.quote(n) for n in names)).stdout
    (HERE / 'binaries-and-tests.tar.gz').write_bytes(archive)
    hashes = ssh('pi0805', 'cd ' + shlex.quote(base + '/source') + ' && sha256sum -- '
                 + ' '.join(shlex.quote(n) for n in BINARIES)).stdout
    (HERE / 'binaries.sha256').write_bytes(hashes)
    for host in HOSTS:
        if host != 'pi0805':
            ssh(host, 'tar -xzf - -C ' + shlex.quote(base + '/source'), data=archive)
        ssh(host, 'cat > ' + shlex.quote(base + '/binaries.sha256'), data=hashes)
        ssh(host, 'cd ' + shlex.quote(base + '/source') + ' && sha256sum -c ../binaries.sha256 >/dev/null')
        # Resolve every shared library before installing any executable.
        probe = 'set -eu; cd ' + shlex.quote(base + '/source') + '; for p in ' + ' '.join(shlex.quote(n) for n in BINARIES)
        probe += '; do printf "%s\\n" "$p"; ldd "$p"; done'
        linked = ssh(host, probe).stdout
        (HERE / f'{host}-library-resolution.txt').write_bytes(linked)
        if b'not found' in linked:
            raise RuntimeError(f'{host}: missing native dependency')
    # The Pi2 run exercises fixture tests only. It never opens hardware or live stores.
    test_script = 'set -eu\ncd ' + shlex.quote(base + '/source') + '\n'
    test_script += '\n'.join('./' + shlex.quote(n) for n in TEST_BINARIES) + '\n'
    with (HERE / 'pi2304-native-tests.log').open('wb') as output:
        result = subprocess.run(['ssh', '-o', 'BatchMode=yes', 'pi2304', 'sh -s'],
                                input=test_script.encode(), stdout=output, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError('Pi2304 native fixture tests failed; binaries not installed.')
    m['binary_archive_sha256'] = digest(archive)
    m['binary_manifest_sha256'] = digest(hashes)
    m['binary_count'] = len(BINARIES)
    m['native_fixture_tests_passed_on'] = list(HOSTS)
    toolchain = ssh('pi0805', 'cc --version | head -1; uname -m; sha256sum /home/pi/.local/share/argos-stream-test/nats-build/lib/libnats_static.a /home/pi/.local/share/argos-gps/gpsd/runtime/usr/lib/aarch64-linux-gnu/libgps.so.30').stdout.decode()
    m['build_toolchain_and_dependency_hashes'] = toolchain.splitlines()
    write_json(HERE / 'release.json', m)
    print('All common binaries resolve and native fixture tests pass on both Pis.', flush=True)


def service_state(host: str) -> list[dict]:
    rows = []
    for unit in UNITS:
        raw = ssh(host, 'systemctl --user show ' + unit + ' -p MainPID -p ActiveState -p ExecStart').stdout.decode()
        props = dict(line.split('=', 1) for line in raw.splitlines() if '=' in line)
        found = re.search(r'path=([^ ;]+)', props.pop('ExecStart', ''))
        executable = found.group(1) if found else None
        row = {'unit': unit, 'main_pid': int(props.get('MainPID', '0')),
               'active_state': props.get('ActiveState'), 'executable': executable}
        pid = row['main_pid']
        if pid and executable and executable.startswith('/home/pi/argos-pi/') and '/.venv/' not in executable:
            result = ssh(host, 'sha256sum /proc/' + str(pid) + '/exe ' + shlex.quote(executable), check=False)
            values = result.stdout.decode().splitlines()
            if len(values) == 2:
                row['running_sha256'] = values[0].split()[0]
                row['installed_sha256'] = values[1].split()[0]
                row['running_matches_installed'] = row['running_sha256'] == row['installed_sha256']
        rows.append(row)
    return rows


def health(host: str) -> dict:
    result = subprocess.run([str(ROOT / 'mac-server/argosctl/argosctl'), '--host', host, 'status', '--json'], capture_output=True, text=True)
    envelope = json.loads(result.stdout)
    data = envelope.get('data', {})
    publishing = data.get('publishing', {})
    allowed = ('state', 'mode', 'buffer', 'queued_messages', 'queued_bytes', 'dropped_messages',
               'gps_acked', 'last_row', 'pending_row', 'row_id_gap', 'match_pending', 'match_dropped',
               'uwb_forwarding', 'downstream_commit')
    return {'observed_at_ms': envelope.get('observed_at_ms'), 'collection_exit': result.returncode,
            'health': data.get('health'),
            'publishing': {key: publishing[key] for key in allowed if key in publishing},
            'sensors': {name: {key: value for key, value in sensor.items()
                              if key in ('state', 'freshness', 'age_ms')}
                        for name, sensor in data.get('sensors', {}).items()},
            'errors': envelope.get('errors', [])}


def unit_hashes(host: str) -> dict:
    command = 'for unit in ' + ' '.join(shlex.quote(unit) for unit in UNITS + ('argos-gpsd.service',))
    command += '; do for unit_file in "$HOME/.config/systemd/user/$unit" "$HOME/.config/systemd/user/$unit.d/"*; do if test -f "$unit_file"; then sha256sum "$unit_file"; fi; done; done'
    result = ssh(host, 'sh -s', data=command.encode()).stdout.decode()
    return {line[66:]: line[:64] for line in result.splitlines() if len(line) > 66}


def install() -> None:
    m = meta()
    if m.get('native_fixture_tests_passed_on') != list(HOSTS):
        raise RuntimeError('Both native test runs must pass before installation')
    base = stage(m)
    for host in HOSTS:
        prior = ssh(host, 'test -e ' + shlex.quote(base + '/backup/replaced-source-and-binaries.tar.gz'), check=False)
        if prior.returncode == 0:
            raise RuntimeError(f'{host}: recovery archive already exists; refusing to overwrite it or reinstall automatically')
        ssh(host, 'cat > ' + shlex.quote(base + '/release.json'), data=(HERE / 'release.json').read_bytes())
        before = {'services': service_state(host), 'health': health(host), 'live_unit_file_hashes': unit_hashes(host)}
        write_json(HERE / f'{host}-before-install.json', before)
        # Record hashes of active unit files without reading or saving private environments.
        ssh(host, 'umask 077; mkdir -p ' + shlex.quote(base + '/backup/running'))
        running = [row for row in before['services'] if row.get('running_sha256')]
        for row in running:
            ssh(host, 'cp /proc/' + str(row['main_pid']) + '/exe '
                + shlex.quote(base + '/backup/running/' + row['unit']))
        script = '''set -eu
base=BASE
cd /home/pi/argos-pi
cat "$base/source.files" "$base/binaries.files" > "$base/backup/requested.files"
printf '%s\n' ARGOS_RELEASE.json >> "$base/backup/requested.files"
while IFS= read -r path; do
    if test -f "$path"; then printf '%s\n' "$path"; fi
done < "$base/backup/requested.files" > "$base/backup/existing.files"
tar -czf "$base/backup/replaced-source-and-binaries.tar.gz" -T "$base/backup/existing.files"
sha256sum "$base/backup/replaced-source-and-binaries.tar.gz" > "$base/backup/archive.sha256"
while IFS= read -r path; do
    test -f "$base/source/$path"
    mkdir -p "$(dirname "$path")"
    cp -p "$base/source/$path" "$path.argos-release-tmp"
    mv -f "$path.argos-release-tmp" "$path"
done < "$base/source.files"
while IFS= read -r path; do
    test -x "$base/source/$path"
    mkdir -p "$(dirname "$path")"
    cp -p "$base/source/$path" "$path.argos-release-tmp"
    mv -f "$path.argos-release-tmp" "$path"
done < "$base/binaries.files"
sha256sum -c "$base/source.sha256" >/dev/null
sha256sum -c "$base/binaries.sha256" >/dev/null
'''.replace('BASE', shlex.quote(base))
        ssh(host, 'sh -s', data=script.encode())
        marker = json.dumps(m, indent=2).encode() + b'\n'
        ssh(host, 'cat > /home/pi/argos-pi/ARGOS_RELEASE.json.argos-release-tmp && mv /home/pi/argos-pi/ARGOS_RELEASE.json.argos-release-tmp /home/pi/argos-pi/ARGOS_RELEASE.json', data=marker)
        # Save recovery copies in the Mac workspace as well as the protected Pi directory.
        backup = ssh(host, 'tar -czf - -C ' + shlex.quote(base) + ' backup').stdout
        (HERE / f'{host}-recovery.tar.gz').write_bytes(backup)
        after = {'services': service_state(host), 'health': health(host), 'live_unit_file_hashes': unit_hashes(host),
                 'release_id': m['release_id'], 'source_manifest_verified': True,
                 'binary_manifest_verified': True, 'remote_recovery_directory': base + '/backup',
                 'recovery_archive_sha256': digest(backup), 'services_restarted': []}
        after['live_unit_files_unchanged'] = before['live_unit_file_hashes'] == after['live_unit_file_hashes']
        if not after['live_unit_files_unchanged']:
            raise RuntimeError(f'{host}: live unit configuration changed during installation; inspect before activation')
        write_json(HERE / f'{host}-after-install.json', after)
        print(f'{host}: common files installed and verified; no services restarted.', flush=True)


def verify() -> None:
    m = meta()
    base = stage(m)
    for host in HOSTS:
        ssh(host, 'cd /home/pi/argos-pi && sha256sum -c ' + shlex.quote(base + '/source.sha256')
            + ' >/dev/null && sha256sum -c ' + shlex.quote(base + '/binaries.sha256') + ' >/dev/null')
        print(json.dumps({'host': host, 'release_id': m['release_id'],
                          'source_and_binaries_verified': True,
                          'services': service_state(host), 'health': health(host)}, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=('prepare', 'build', 'install', 'verify'))
    args = parser.parse_args()
    {'prepare': prepare, 'build': build, 'install': install, 'verify': verify}[args.phase]()
