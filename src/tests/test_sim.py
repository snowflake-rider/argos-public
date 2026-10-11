"""Hardware-free simulator, protobuf, and SQLite integration checks.

Build gps-sensor-c and gps-recorder first, then run python3 tests/test_sim.py.
"""
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / 'build/linux/arm64/release'
FIXTURE = ROOT / 'fixtures/ride-stop-outage.json'


class SimulatorTests(unittest.TestCase):
    def test_fixture_stream_and_database(self):
        expected = json.loads(FIXTURE.read_text())
        with tempfile.TemporaryDirectory() as temp:
            # An unusable device path also proves --sim-file opens no GPSD or receiver.
            env = {**os.environ, 'GPS_SENSOR_DEVICE': '/no-such-gps-device', 'GPS_TELEMETRY': '1'}
            stream = subprocess.Popen([str(BIN / 'gps-sensor-c'), '--dry-run', '7',
                '--gpsd-device', '/no-such-gps-device', '--sim-file', str(FIXTURE)], cwd=temp, env=env,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                recorder = subprocess.run([str(BIN / 'gps-recorder'), '--sim-file', str(FIXTURE),
                    '--db', str(Path(temp) / 'test.db'), '--json', str(Path(temp) / 'test.json')],
                    cwd=temp, capture_output=True, text=True, timeout=15)
                stdout, stderr = stream.communicate(timeout=5)
                self.assertEqual(recorder.returncode, 0, recorder.stderr)
                self.assertEqual(stream.returncode, 0, stderr)
                points = [p for line in stdout.splitlines() if (p := json.loads(line))['event'] == 'point']
                self.assertEqual(len(points), len(expected))
                self.assertIn('8 points encoded, 0 transmitted', stderr)
                for actual, wanted in zip(points, expected):
                    self.assertEqual(actual['valid'], wanted['latitude_deg'] is not None)
                    if actual['valid']:
                        self.assertAlmostEqual(actual['lat'], wanted['latitude_deg'])
                        self.assertAlmostEqual(actual['lon'], wanted['longitude_deg'])
                with sqlite3.connect(Path(temp) / 'test.db') as db:
                    rows = db.execute('SELECT ts_ms, latitude, longitude, altitude_m, speed_kmh, '
                        'course_deg, satellites_used, fix_quality, hdop FROM fix ORDER BY rowid').fetchall()
                keys = ('time_ms', 'latitude_deg', 'longitude_deg', 'altitude_m', 'speed_kmh',
                        'course_deg', 'satellites_used', 'fix_quality', 'hdop')
                self.assertEqual(rows, [tuple(p[k] for k in keys) for p in expected])
                snapshot = json.loads((Path(temp) / 'test.json').read_text())
                self.assertEqual(len(snapshot), len(expected))
                self.assertIsNone(snapshot[5]['latitude'])
                self.assertEqual(snapshot[3]['speed_kmh'], 0)
            finally:
                if stream.poll() is None:
                    stream.kill()
                    stream.communicate()

    def test_invalid_fixtures(self):
        valid = json.loads(FIXTURE.read_text())[0]
        cases = ['[]', '{}', '[', '[{}]', json.dumps([valid, valid]),
                 json.dumps([dict(valid, latitude_deg=91)]),
                 json.dumps([dict(valid, longitude_deg=None)]),
                 json.dumps([dict(valid, speed_kmh=-1)]),
                 json.dumps([dict(valid, time_ms=1.5)]),
                 json.dumps([dict(valid, extra=1)]),
                 json.dumps([valid]) + ' trailing',
                 json.dumps([valid]).replace('"time_ms":', '"time_ms": 1, "time_ms":')]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'bad.json'
            for case in cases:
                path.write_text(case)
                result = subprocess.run([str(BIN / 'gps-recorder'), '--sim-file', str(path)],
                    cwd=temp, capture_output=True, text=True, timeout=3)
                self.assertNotEqual(result.returncode, 0, case)
                self.assertFalse((Path(temp) / 'gps.db').exists())

    def test_generated_stream_shutdown_and_no_files(self):
        with tempfile.TemporaryDirectory() as temp:
            proc = subprocess.Popen([str(BIN / 'gps-sensor-c'), '--dry-run', '--sim'],
                cwd=temp, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                time.sleep(2.3)
                proc.send_signal(signal.SIGTERM)
                _, stderr = proc.communicate(timeout=3)
                self.assertEqual(proc.returncode, 0, stderr)
                self.assertIn('point 2 encoded', stderr)
                self.assertEqual(list(Path(temp).iterdir()), [])
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate()

    def test_recorder_flushes_on_interrupt(self):
        with tempfile.TemporaryDirectory() as temp:
            proc = subprocess.Popen([str(BIN / 'gps-recorder'), '--sim'], cwd=temp,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                time.sleep(1.3)
                proc.send_signal(signal.SIGTERM)
                _, stderr = proc.communicate(timeout=3)
                self.assertEqual(proc.returncode, 0, stderr)
                with sqlite3.connect(Path(temp) / 'gps.db') as db:
                    self.assertEqual(db.execute('SELECT count(*) FROM fix').fetchone()[0], 1)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate()


if __name__ == '__main__':
    unittest.main()
