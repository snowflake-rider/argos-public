"""Hardware-free simulator and protobuf checks.

Build gps-sensor-c first, then run python3 tests/test_sim.py.
"""
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / 'build/linux/arm64/release'
FIXTURE = ROOT / 'fixtures/ride-stop-outage.json'


class SimulatorTests(unittest.TestCase):
    def test_fixture_stream(self):
        expected = json.loads(FIXTURE.read_text())
        with tempfile.TemporaryDirectory() as temp:
            # An unusable device path also proves --sim-file opens no GPSD or receiver.
            env = {**os.environ, 'GPS_SENSOR_DEVICE': '/no-such-gps-device', 'GPS_TELEMETRY': '1'}
            stream = subprocess.run([str(BIN / 'gps-sensor-c'), '--dry-run', '7',
                '--gpsd-device', '/no-such-gps-device', '--sim-file', str(FIXTURE)], cwd=temp, env=env,
                capture_output=True, text=True, timeout=15)
            self.assertEqual(stream.returncode, 0, stream.stderr)
            points = [p for line in stream.stdout.splitlines() if (p := json.loads(line))['event'] == 'point']
            self.assertEqual(len(points), len(expected))
            self.assertIn('8 points encoded, 0 transmitted', stream.stderr)
            for actual, wanted in zip(points, expected):
                self.assertEqual(actual['valid'], wanted['latitude_deg'] is not None)
                if actual['valid']:
                    self.assertAlmostEqual(actual['lat'], wanted['latitude_deg'])
                    self.assertAlmostEqual(actual['lon'], wanted['longitude_deg'])
            self.assertEqual(list(Path(temp).iterdir()), [])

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


if __name__ == '__main__':
    unittest.main()
