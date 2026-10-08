#!/usr/bin/env python3
"""Pi integration test: archived NMEA -> actual GPSD -> recorder -> JSON/CSV.

All outputs are isolated from the live GPS API's input directory. No GPS hardware
is opened. Run with the local Debian GPSD runtime installed as documented.
"""
import argparse
import csv
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time

from logger import FIELDS, Receiver


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def stop(process):
    if process is not None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path.home() / 'argos-pi/gps-logger/data')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    rows = []
    invalid = None
    for path in sorted(args.source.glob('*_*.json')):
        for row in json.loads(path.read_text()):
            if row.get('fix_valid') and len(rows) < 24:
                rows.append(row)
            elif not row.get('fix_valid') and invalid is None and any('GGA,' in s for s in row.get('raw_nmea', [])):
                invalid = row
        if len(rows) >= 24 and invalid:
            break
    assert len(rows) == 24 and invalid, 'Need archived valid and no-fix NMEA samples'
    (args.output / 'input.json').write_text(json.dumps({'valid': rows, 'invalid': invalid}, indent=2))
    runtime = Path.home() / '.local/share/argos-gps/gpsd/runtime'
    binary = runtime / 'usr/sbin/gpsd'
    port = free_port()
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen()
    listener.settimeout(0.2)
    source = f'tcp://127.0.0.1:{listener.getsockname()[1]}'
    phase = 'valid'
    finished = threading.Event()

    def feed():
        index = 0
        while not finished.is_set():
            try:
                connection, _ = listener.accept()
            except socket.timeout:
                continue
            with connection:
                while not finished.is_set():
                    if phase != 'silence':
                        row = invalid if phase == 'invalid' else rows[index % len(rows)]
                        index += 1
                        try:
                            connection.sendall(('\r\n'.join(row['raw_nmea']) + '\r\n').encode('ascii'))
                        except (BrokenPipeError, ConnectionResetError):
                            break
                    finished.wait(1)

    thread = threading.Thread(target=feed, daemon=True)
    thread.start()
    daemon = recorder = None
    log = (args.output / 'gpsd.log').open('w')
    recorder_log = (args.output / 'recorder.log').open('w')
    observations = {}

    def launch():
        return subprocess.Popen([str(binary), '-N', '-b', '-n', '-S', str(port), source],
                                stdout=log, stderr=log)

    def collect(seconds):
        result = []
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            latest = args.output / 'recordings/latest.json'
            if latest.exists():
                row = json.loads(latest.read_text())
                if not result or result[-1]['recorded_at'] != row['recorded_at']:
                    result.append(row)
            time.sleep(0.2)
        return result

    try:
        daemon = launch()
        env = os.environ.copy()
        env['PYTHONPATH'] = str(runtime / 'usr/lib/python3/dist-packages')
        recorder = subprocess.Popen([sys.executable, str(Path(__file__).with_name('logger.py')),
                                     '--backend', 'gpsd', '--gpsd-port', str(port),
                                     '--device', source, '--output', str(args.output / 'recordings')],
                                    env=env, stdout=recorder_log, stderr=recorder_log)
        observations['valid'] = collect(15)
        phase = 'invalid'
        observations['invalid'] = collect(7)
        phase = 'silence'
        observations['silence'] = collect(6)
        stop(daemon)
        daemon = None
        observations['disconnected'] = collect(6)
        phase = 'valid'
        daemon = launch()
        observations['reconnected'] = collect(13)
        assert recorder.poll() is None, 'Recorder exited unexpectedly'
        assert daemon.poll() is None, 'GPSD exited unexpectedly'
    finally:
        stop(recorder)
        stop(daemon)
        finished.set()
        thread.join(timeout=3)
        listener.close()
        log.close()
        recorder_log.close()
        (args.output / 'observations.json').write_text(json.dumps(observations, indent=2))

    valid = [row for row in observations['valid'] if row['fix_valid']]
    reconnected = [row for row in observations['reconnected'] if row['fix_valid']]
    assert len(valid) >= 5, f'Only {len(valid)} valid fixes'
    assert len(reconnected) >= 3, 'Did not recover after daemon restart'
    for name in ('invalid', 'silence', 'disconnected'):
        tail = observations[name][-2:]
        assert len(tail) == 2 and all(not row['fix_valid'] and row['latitude'] is None and
                                     row['longitude'] is None and row['speed_kmh'] is None for row in tail), name
    assert not observations['silence'][-1]['nmea_fresh']
    assert not observations['disconnected'][-1]['connected']
    deltas = {'latitude': 0, 'longitude': 0, 'speed_kmh': 0, 'altitude_m': 0}
    compared = 0
    for row in valid + reconnected:
        reference = Receiver()
        for line in row['raw_nmea']:
            reference.feed(line, 0)
        direct = reference.reading(0, True)
        # GPSD and raw NMEA may straddle an epoch at a one-second sample boundary.
        if not direct['fix_valid'] or direct['gps_time_utc'][:6] != row['gps_time_utc'][:6]:
            continue
        for key, tolerance in [('latitude', 1e-7), ('longitude', 1e-7), ('speed_kmh', 0.005), ('altitude_m', 0.01)]:
            if direct[key] is not None:
                assert row[key] is not None, (key, row)
                delta = abs(row[key] - direct[key])
                deltas[key] = max(deltas[key], delta)
                assert delta <= tolerance, (key, delta)
        assert row['fix_quality'] == direct['fix_quality']
        assert row['satellites_used'] == direct['satellites_used']
        compared += 1
    assert compared >= 5, 'Insufficient aligned fixes for comparison'
    all_rows = []
    for path in sorted((args.output / 'recordings').glob('*_*.json')):
        batch = json.loads(path.read_text())
        all_rows.extend(batch)
        with path.with_suffix('.csv').open() as handle:
            reader = csv.DictReader(handle)
            csv_rows = list(reader)
            assert reader.fieldnames == FIELDS
        assert len(csv_rows) == len(batch)
        for csv_row, row in zip(csv_rows, batch):
            assert set(FIELDS).issubset(row)
            for key in FIELDS:
                expected = '' if row[key] is None else str(row[key])
                assert csv_row[key] == expected, (key, csv_row[key], expected)
    summary = {'result': 'PASS', 'mode': 'REPLAY — archived NMEA, not live reception',
               'gpsd_version': subprocess.check_output([str(binary), '-V'], text=True).strip(),
               'recorded_rows': len(all_rows), 'aligned_fixes_compared': compared,
               'max_absolute_differences_from_direct_parser': deltas,
               'phases': {name: {'samples': len(batch), 'valid_fixes': sum(r['fix_valid'] for r in batch),
                                 'last_fix_valid': batch[-1]['fix_valid'],
                                 'last_connected': batch[-1]['connected'],
                                 'last_nmea_fresh': batch[-1]['nmea_fresh']}
                          for name, batch in observations.items()},
               'checks': ['GPSD decoding', 'raw NMEA preservation', 'speed and altitude units',
                          'NMEA fix quality', 'no-fix nulls', 'stale nulls', 'disconnect nulls',
                          'daemon reconnection', 'JSON/CSV parity', 'legacy field schema']}
    (args.output / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
