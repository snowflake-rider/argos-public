"""Isolated GPSD wire feeds exercise real libgps and the C recorder.

Build gps-recorder first. All recordings use temporary directories.
"""
import json
from pathlib import Path
import socket
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/linux/arm64/release/gps-recorder'
DEVICE = '/dev/test'


def wire(*reports):
    return ''.join(json.dumps(r, separators=(',', ':')) + '\n' for r in reports).encode()


def tpv(**changes):
    return {'class': 'TPV', 'device': DEVICE, 'mode': 3, 'status': 3,
            'lat': 37.5, 'lon': 127.0, 'altMSL': 15.5, 'speed': 2.5,
            'track': 90, 'time': '2026-10-09T05:00:00.250Z', **changes}


def sky(**changes):
    return {'class': 'SKY', 'device': DEVICE, 'hdop': 0.8, 'nSat': 3,
            'satellites': [{'PRN': 1, 'used': True}, {'PRN': 2, 'used': True},
                           {'PRN': 3, 'used': False}], **changes}


class ReaderTests(unittest.TestCase):
    def accept(self, listener):
        conn, _ = listener.accept()
        self.addCleanup(conn.close)
        conn.settimeout(8)
        command = b''
        while b'\n' not in command:
            chunk = conn.recv(4096)
            self.assertTrue(chunk)
            command += chunk
        watch = json.loads(command.decode().split('=', 1)[1].strip().rstrip(';'))
        self.assertTrue(watch['enable'])
        self.assertTrue(watch['json'])
        self.assertEqual(watch['device'], DEVICE)
        self.assertFalse(watch.get('raw', 0))
        self.assertFalse(watch.get('nmea', False))
        return conn

    def run_feed(self, count, feed):
        with tempfile.TemporaryDirectory(prefix='argos-gpsd-reader-') as temp, socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen()
            listener.settimeout(8)
            proc = subprocess.Popen([str(BINARY), '--no-uwb', '--count', str(count), '--gpsd-device', DEVICE,
                                     '--gpsd-port', str(listener.getsockname()[1])],
                                    cwd=temp, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                conn = self.accept(listener)
                conn = feed(conn, listener) or conn
                stdout, stderr = proc.communicate(timeout=count + 5)
                self.assertEqual(proc.returncode, 0, stdout + stderr)
                # Graceful shutdown cancels the JSON watch before closing.
                self.assertIn(b'"enable":false', conn.recv(4096))
                rows = json.loads((Path(temp) / 'gps.json').read_text())
                self.assertEqual(len(rows), count)
                return rows
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate()

    def test_fragmented_coalesced_reports_and_missing_fields(self):
        def feed(conn, _):
            data = wire(tpv(), sky())
            conn.sendall(data[:17])
            time.sleep(.15)
            conn.sendall(data[17:])
            time.sleep(1.2)
            # DOP-only SKY must work without a satellite array.
            conn.sendall(wire({'class': 'TPV', 'device': DEVICE, 'mode': 2, 'lat': 0, 'lon': 0},
                              {'class': 'SKY', 'device': DEVICE, 'hdop': 1.2}))
            time.sleep(1.2)
            conn.sendall(wire({'class': 'TPV', 'device': DEVICE, 'mode': 1}))
        rows = self.run_feed(4, feed)
        full = next(r for r in rows if r['latitude'] == 37.5)
        self.assertEqual((full['altitude_m'], full['speed_kmh'], full['fix_quality']), (15.5, 9, 4))
        self.assertEqual((full['satellites_used'], full['hdop']), (2, .8))
        sparse = next(r for r in rows if r['latitude'] == 0)
        for key in ('altitude_m', 'speed_kmh', 'course_deg', 'gps_datetime_utc'):
            self.assertIsNone(sparse[key], key)
        self.assertEqual(sparse['hdop'], 1.2)
        self.assertEqual(sparse['fix_quality'], 0)
        self.assertFalse(rows[-1]['fix_valid'])

    def test_sky_and_other_devices_cannot_refresh_position(self):
        def feed(conn, _):
            conn.sendall(wire(tpv(), sky()))
            for _ in range(10):
                time.sleep(.45)
                conn.sendall(wire(sky(), tpv(device='/dev/other', lat=50),
                                  {'class': 'WATCH', 'enable': True, 'json': True}))
        rows = self.run_feed(5, feed)
        self.assertTrue(rows[0]['fix_valid'])
        self.assertTrue(all(r['latitude'] in (37.5, None) for r in rows))
        self.assertFalse(rows[-1]['fix_valid'])

    def test_partial_packet_cannot_block_sampling(self):
        def feed(conn, _):
            conn.sendall(wire(tpv(), sky()))
            time.sleep(1.2)
            conn.sendall(b'{"class":"TPV","device":')
        rows = self.run_feed(5, feed)
        self.assertTrue(rows[0]['fix_valid'])
        self.assertFalse(rows[-1]['fix_valid'])

    def test_legacy_numeric_removal_expires_even_if_libgps_ignores_it(self):
        def feed(conn, _):
            conn.sendall(wire(tpv()))
            time.sleep(1.2)
            # API 14 does not set DEVICE_SET for this legacy representation.
            conn.sendall(wire({'class': 'DEVICE', 'path': DEVICE, 'activated': 0}))
        rows = self.run_feed(5, feed)
        self.assertTrue(rows[0]['fix_valid'])
        self.assertFalse(rows[-1]['fix_valid'])

    def test_disconnect_reconnect_and_device_removal(self):
        def feed(conn, listener):
            conn.sendall(wire(tpv(), sky()))
            time.sleep(1.2)
            conn.close()
            conn = self.accept(listener)
            conn.sendall(wire(tpv(lat=38)))
            time.sleep(1.2)
            conn.sendall(wire({'class': 'DEVICE', 'path': DEVICE}))
            return conn
        rows = self.run_feed(6, feed)
        self.assertTrue(rows[0]['fix_valid'])
        self.assertTrue(any(not r['fix_valid'] for r in rows[1:3]))
        self.assertTrue(any(r['latitude'] == 38 for r in rows))
        self.assertFalse(rows[-1]['fix_valid'])
        recovered = next(r for r in rows if r['latitude'] == 38)
        self.assertEqual(recovered['satellites_used'], 0)
        self.assertIsNone(recovered['hdop'])


if __name__ == '__main__':
    unittest.main()
