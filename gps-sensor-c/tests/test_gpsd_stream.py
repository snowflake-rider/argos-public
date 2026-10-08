"""Exercise the GPSD-to-protobuf application with an isolated JSON feed."""
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import threading
import time

root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix='argos-gpsd-stream-') as temp:
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen()
        listener.settimeout(5)
        proc = subprocess.Popen([
            str(root/'build/linux/arm64/release/gps-sensor-c'),
            '--dry-run', '7', '--backend', 'gpsd', '--gpsd-port',
            str(listener.getsockname()[1]), '--gpsd-device', '/dev/replay'],
            cwd=temp, env={**os.environ, 'GPS_TELEMETRY':'1'},
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            conn, _ = listener.accept()
            with conn:
                started = time.monotonic()
                while time.monotonic() - started < 6:
                    valid = time.monotonic() - started < 3
                    report = {'class':'TPV', 'device':'/dev/replay', 'mode':3 if valid else 1}
                    if valid:
                        report.update(time='2026-10-08T05:00:00.250Z', lat=37.5,
                                      lon=127.0, altMSL=15.5, speed=2.5, track=90.0)
                    conn.sendall((json.dumps(report, separators=(',', ':'))+'\n').encode())
                    time.sleep(.1)
            proc.terminate()
            stdout, stderr = proc.communicate(timeout=5)
            assert proc.returncode == 0, stderr
            rows = [json.loads(line) for line in stdout.splitlines()]
            points = [row for row in rows if row['event']=='point']
            assert len(points) >= 4, (stdout, stderr)
            assert any(p['valid'] and p['lat']==37.5 and p['speed_kmh']==9.0 for p in points), (stdout, stderr)
            assert any(not p['valid'] for p in points)
            assert len(list(Path(temp).iterdir()))==0, 'Streaming must not create recording files'
            assert stderr.count('not transmitted.')==len(points)
            print('GPSD -> protobuf dry run: valid/no-fix reports, clean shutdown, no file writes passed.')
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
