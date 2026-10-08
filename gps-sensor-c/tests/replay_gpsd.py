#!/usr/bin/env python3
"""Test orchestration only: real gpsd -> compiled C recorder -> C SQLite/JSON.
No Python GPS backend is loaded. No live receiver or existing DB is touched.
"""
import argparse
from datetime import datetime
import json
from pathlib import Path
import socket
import sqlite3
import subprocess
import threading
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    project = Path(__file__).resolve().parent.parent
    runtime = Path.home() / '.local/share/argos-gps/gpsd/runtime'
    args.output.mkdir(parents=True, exist_ok=False)
    archive = Path.home() / 'argos-pi/gps-logger/validation/gpsd-replay-20261008-2/input.json'
    inputs = json.loads(archive.read_text())
    (args.output / 'input.json').write_text(json.dumps(inputs, indent=2))
    reference_path = args.output / 'direct-c-reference.json'
    stream = '\r\n'.join(line for row in inputs['valid'] for line in row['raw_nmea']) + '\r\n'
    subprocess.run([str(project / 'build/linux/arm64/release/nmea-reference'), str(reference_path)],
                   input=stream.encode(), check=True)
    reference = {row['gps_datetime_utc']: row for row in json.loads(reference_path.read_text())}
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen()
    listener.settimeout(0.2)
    device = f'tcp://127.0.0.1:{listener.getsockname()[1]}'
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    finished = threading.Event()
    phase = 'valid'

    def feed():
        index = 0
        while not finished.is_set():
            try:
                conn, _ = listener.accept()
            except socket.timeout:
                continue
            with conn:
                while not finished.is_set():
                    if phase != 'silence':
                        row = inputs['invalid'] if phase == 'invalid' else inputs['valid'][index % len(inputs['valid'])]
                        index += 1
                        try:
                            conn.sendall(('\r\n'.join(row['raw_nmea']) + '\r\n').encode())
                        except (BrokenPipeError, ConnectionResetError):
                            break
                    finished.wait(1)

    thread = threading.Thread(target=feed, daemon=True)
    thread.start()
    daemon = recorder = None
    daemon_log = (args.output / 'gpsd.log').open('w')
    recorder_log = (args.output / 'c-recorder.log').open('w')
    phases = []

    def launch():
        return subprocess.Popen([str(runtime / 'usr/sbin/gpsd'), '-N', '-b', '-n', '-S', str(port), device],
                                stdout=daemon_log, stderr=daemon_log)

    def stop(proc):
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    try:
        daemon = launch()
        recorder = subprocess.Popen([str(project / 'build/linux/arm64/release/gps-recorder'),
            '--backend', 'gpsd', '--gpsd-port', str(port), '--gpsd-device', device,
            '--count', '60', '--db', str(args.output / 'gps.db'), '--json', str(args.output / 'gps.json')],
            stdout=recorder_log, stderr=recorder_log)
        started = time.monotonic()
        for name, duration in [('valid', 15), ('invalid', 7), ('silence', 6), ('disconnected', 6), ('reconnected', 13)]:
            if name == 'disconnected':
                stop(daemon)
                daemon = None
                phase = 'silence'
            elif name == 'reconnected':
                phase = 'valid'
                daemon = launch()
            else:
                phase = name
            start = time.monotonic() - started
            time.sleep(duration)
            phases.append({'name': name, 'start_seconds': start, 'end_seconds': time.monotonic() - started})
            assert recorder.poll() is None, 'C recorder exited early'
        assert recorder.wait(timeout=20) == 0, 'C recorder failed'
    finally:
        stop(recorder)
        stop(daemon)
        finished.set()
        thread.join(timeout=3)
        listener.close()
        daemon_log.close()
        recorder_log.close()
        (args.output / 'phases.json').write_text(json.dumps(phases, indent=2))

    rows = json.loads((args.output / 'gps.json').read_text())
    assert len(rows) == 60, 'Full 60-row batch must also write the JSON snapshot'
    with sqlite3.connect(args.output / 'gps.db') as db:
        db.row_factory = sqlite3.Row
        stored = [dict(row) for row in db.execute('SELECT * FROM fix ORDER BY rowid')]
        assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    assert len(stored) == len(rows)
    for row, sql in zip(rows, stored):
        assert row['fix_valid'] == bool(sql['fix_valid'])
        for key, tolerance in [('latitude', 1e-8), ('longitude', 1e-8), ('altitude_m', .051),
                               ('speed_kmh', .00051), ('course_deg', .051), ('hdop', .0051),
                               ('fix_quality', 0), ('satellites_used', 0)]:
            if row[key] is None:
                assert sql[key] is None, key
            else:
                assert sql[key] is not None and abs(row[key] - sql[key]) <= tolerance, key
        if not row['fix_valid']:
            assert all(row[key] is None for key in ('latitude', 'longitude', 'altitude_m', 'speed_kmh', 'course_deg'))
        else:
            assert abs(int(datetime.fromisoformat(row['gps_datetime_utc'].replace('Z', '+00:00')).timestamp() * 1000) - sql['ts_ms']) <= 5
    phase_results = {}
    for entry in phases:
        # Exclude boundaries and allow the specified three-second freshness window.
        selected = rows[int(entry['start_seconds']) + 4:int(entry['end_seconds']) - 1]
        assert selected, entry
        valid = sum(row['fix_valid'] for row in selected)
        if entry['name'] in ('invalid', 'silence', 'disconnected'):
            assert valid == 0, (entry, selected)
        else:
            assert valid >= 3, (entry, selected)
        phase_results[entry['name']] = {'checked_samples': len(selected), 'valid_fixes': valid}
    compared = 0
    maxima = {key: 0 for key in ('latitude', 'longitude', 'altitude_m', 'speed_kmh')}
    for row in rows:
        if not row['fix_valid']:
            continue
        expected = reference[row['gps_datetime_utc']]
        for key, tolerance in [('latitude', 1e-7), ('longitude', 1e-7), ('altitude_m', .01), ('speed_kmh', .005)]:
            if expected[key] is not None:
                assert row[key] is not None, (key, row)
                delta = abs(row[key] - expected[key])
                assert delta <= tolerance, (key, delta)
                maxima[key] = max(maxima[key], delta)
        assert row['fix_quality'] == expected['fix_quality'], row
        assert row['satellites_used'] == expected['satellites_used'], row
        compared += 1
    assert compared >= 20
    summary = {'result': 'PASS', 'implementation': 'C / libgps', 'mode': 'ARCHIVED NMEA REPLAY',
               'sqlite_rows': len(stored), 'json_rows': len(rows), 'valid_fixes_compared_to_direct_c': compared,
               'max_absolute_differences': maxima, 'phase_checks': phase_results,
               'sqlite_integrity': 'ok', 'existing_databases_modified': False}
    (args.output / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
