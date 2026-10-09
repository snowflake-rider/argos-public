#!/usr/bin/env python3
"""Local-only simulator: SQLite route -> local GPSD JSON feed -> real C application."""
import argparse
from collections import deque
from datetime import datetime, timedelta, timezone
import fcntl
import json
import math
import os
from pathlib import Path
import socket
import re
import shutil
import signal
import sqlite3
import struct
import subprocess
import termios
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from simulator.route import make_route, seed_database, load_database, gpsd_reports
from simulator.metrics import ProcessMeter, system_memory, fingerprint

ROOT = Path(__file__).resolve().parents[1]
WEB = Path(__file__).parent / 'web'


class Simulation:
    def __init__(self, binary, runtime):
        self.binary = Path(binary).resolve()
        self.runtime = Path(runtime).resolve()
        self.runtime.mkdir(parents=True, exist_ok=True)
        self.output_dir = self.runtime / 'app-workdir'
        self.output_dir.mkdir(exist_ok=True)
        self.database = self.runtime / 'gps_sim.db'
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.ready = threading.Event()
        self.closed = threading.Event()
        self.worker = None
        self.proc = None
        self.app_pid = None
        self.monitor_meter = ProcessMeter(os.getpid())
        self.points, self.route = make_route()
        seed_database(self.database, self.points)
        self.history = deque(maxlen=900)
        self.logs = deque(maxlen=60)
        self.reset()
        self.sampler = threading.Thread(target=self.sample_loop, daemon=True)
        self.sampler.start()

    def reset(self):
        self.state = {'status': 'ready', 'sent': 0, 'received': 0, 'encoded_bytes': 0,
                      'elapsed': 0, 'position': None, 'app': None, 'monitor': None,
                      'system': {}, 'gpsd_buffer_bytes': 0, 'queue_points': 0,
                      'protobuf_capacity_bytes': 8875, 'trace_available': bool(shutil.which('strace')),
                      'sqlite_write_calls': 0, 'sqlite_write_bytes': 0, 'sqlite_paths': [],
                      'files_changed': None, 'audit': 'Not run', 'error': None,
                      'max_schedule_lag_ms': 0, 'observed_hz': None, 'exit_code': None}
        self.started = None
        self.last_sent = None
        self.first_sent = None
        self.app_meter = None
        self.feed_fd = None
        self.before = None

    def snapshot(self):
        with self.lock:
            stride = max(1, len(self.points)//700)
            preview = self.points[::stride]
            if preview[-1] != self.points[-1]:
                preview = preview + [self.points[-1]]
            return json.loads(json.dumps({**self.state, 'route': {**self.route, 'preview': preview},
                        'history': list(self.history), 'logs': list(self.logs),
                        'database': {'path': str(self.database), 'table': 'gps_sim',
                                     'columns': ['lat', 'lon'], 'rows': len(self.points),
                                     'bytes': self.database.stat().st_size}}))

    def start(self, settings):
        with self.lock:
            if self.worker and self.worker.is_alive():
                raise ValueError('A ride is already running')
            if not self.binary.is_file():
                raise ValueError('Build the C application with xmake first')
            hz = float(settings.get('hz', 1))
            if hz != 1:
                raise ValueError('The GPSD monitor supports 1 Hz output.')
            speed = float(settings.get('speed_kmh', 18))
            stop = float(settings.get('stop_seconds', 15))
            if not math.isfinite(stop):
                raise ValueError('Stop duration must be finite')
            self.points, self.route = make_route(hz, speed, stop)
            seed_database(self.database, self.points)
            self.points = load_database(self.database)
            self.history.clear()
            self.logs.clear()
            self.reset()
            self.cancel.clear()
            self.ready.clear()
            self.app_pid = None
            self.proc = None
            self.before = fingerprint(self.output_dir)
            self.state['status'] = 'starting'
            self.worker = threading.Thread(target=self.run, daemon=True)
            self.worker.start()

    def stop(self):
        self.cancel.set()
        with self.lock:
            if self.state['status'] in ('starting', 'running'):
                self.state['status'] = 'stopping'

    def stdout_reader(self, stream):
        for line in stream:
            try:
                event = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            with self.lock:
                if event.get('event') == 'ready':
                    self.app_pid = int(event['pid'])
                    self.app_meter = ProcessMeter(self.app_pid)
                    self.state['app'] = self.app_meter.sample()
                    self.ready.set()
                elif event.get('event') == 'point':
                    self.state['received'] = event['count']
                    self.state['position'] = [event['lat'], event['lon']]
                    self.state['queue_points'] = event['queue_points']
                    self.state['protobuf_capacity_bytes'] = event['protobuf_capacity_bytes']

    def stderr_reader(self, stream):
        for line in stream:
            with self.lock:
                self.logs.append(line.rstrip())
                match = re.search(r'encoded \((\d+) bytes\)', line)
                if match:
                    self.state['encoded_bytes'] += int(match[1])

    def trace_reader(self, fd):
        with os.fdopen(fd, 'r') as stream:
            for line in stream:
                # -yy annotates the actual descriptor path; count only successful writes.
                call = re.search(r'\b(write|writev|pwrite64|pwritev|pwritev2)\(\d+<([^>]+)>.*= (\d+)', line)
                if not call or int(call[3]) <= 0:
                    continue
                path = call[2]
                if re.search(r'\.(?:db|sqlite|sqlite3)(?:-(?:wal|journal|shm))?(?: \(deleted\))?$', path):
                    with self.lock:
                        self.state['sqlite_write_calls'] += 1
                        self.state['sqlite_write_bytes'] += int(call[3])
                        if path not in self.state['sqlite_paths']:
                            self.state['sqlite_paths'].append(path)

    def sample(self):
        with self.lock:
            self.state['monitor'] = self.monitor_meter.sample()
            self.state['system'] = system_memory()
            if self.app_meter:
                app = self.app_meter.sample()
                if app:
                    self.state['app'] = app
            if self.started and self.state['status'] in ('running', 'stopping'):
                self.state['elapsed'] = time.monotonic() - self.started
            if self.feed_fd is not None:
                try:
                    self.state['gpsd_buffer_bytes'] = struct.unpack('i', fcntl.ioctl(
                        self.feed_fd, termios.TIOCOUTQ, struct.pack('i', 0)))[0]
                except OSError:
                    pass
            if self.state['status'] in ('running', 'stopping'):
                self.history.append({'elapsed': self.state['elapsed'],
                                     'app': self.state['app'], 'monitor': self.state['monitor']})

    def sample_loop(self):
        while not self.closed.is_set():
            self.sample()
            self.closed.wait(1)

    def shutdown(self):
        self.stop()
        if self.worker:
            self.worker.join(timeout=8)
        self.closed.set()
        self.sampler.join(timeout=2)

    def run(self):
        listener = connection = None
        readers = []
        trace_write = trace_read = None
        completed = False
        try:
            listener = socket.socket()
            listener.bind(('127.0.0.1', 0))
            listener.listen(1)
            listener.settimeout(5)
            env = {**os.environ, 'GPS_TELEMETRY': '1'}
            command = [str(self.binary), '--dry-run', '7', '--gpsd-port',
                       str(listener.getsockname()[1]), '--gpsd-device', '/dev/simulator']
            pass_fds = ()
            if self.state['trace_available']:
                trace_read, trace_write = os.pipe()
                pass_fds = (trace_write,)
                command = ['strace', '-f', '-qq', '-yy', '-s', '160',
                           '-e', 'trace=write,writev,pwrite64,pwritev,pwritev2',
                           '-o', f'/proc/self/fd/{trace_write}', *command]
            self.proc = subprocess.Popen(command, cwd=self.output_dir, env=env,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         text=True, bufsize=1, pass_fds=pass_fds, start_new_session=True)
            if trace_write is not None:
                os.close(trace_write)
                trace_write = None
                readers.append(threading.Thread(target=self.trace_reader, args=(trace_read,), daemon=True))
                trace_read = None
            readers.extend([threading.Thread(target=self.stdout_reader, args=(self.proc.stdout,), daemon=True),
                            threading.Thread(target=self.stderr_reader, args=(self.proc.stderr,), daemon=True)])
            for reader in readers:
                reader.start()
            deadline = time.monotonic() + 5
            while not self.ready.wait(0.02):
                if self.cancel.is_set():
                    return
                if self.proc.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError('Application did not become ready: ' + ' '.join(self.logs))
            if self.cancel.is_set():
                return
            connection, _ = listener.accept()
            connection.settimeout(2)
            watch = b''
            while b'\n' not in watch:
                chunk = connection.recv(4096)
                if not chunk:
                    raise RuntimeError('Application disconnected before WATCH')
                watch += chunk
            if b'?WATCH=' not in watch:
                raise RuntimeError('Application did not request GPSD reports')
            with self.lock:
                self.feed_fd = connection.fileno()
            self.started = time.monotonic()
            stamp = datetime.now(timezone.utc)
            hz = self.route['hz']
            with self.lock:
                self.state['status'] = 'running'
            for index, point in enumerate(self.points):
                target = self.started + index / hz
                if self.cancel.wait(max(0, target - time.monotonic())):
                    break
                if self.proc.poll() is not None:
                    raise RuntimeError('Application exited during replay')
                payload = gpsd_reports(point, self.points[index-1] if index else None,
                                       stamp + timedelta(seconds=index/hz), hz)
                connection.sendall(payload)
                now = time.monotonic()
                with self.lock:
                    self.state['sent'] = index + 1
                    if self.first_sent is None:
                        self.first_sent = now
                    self.last_sent = now
                    self.state['max_schedule_lag_ms'] = max(self.state['max_schedule_lag_ms'],
                                                            (now-target)*1000)
                    if index and now > self.first_sent:
                        self.state['observed_hz'] = index/(now-self.first_sent)
                # Backpressure: never silently let the receiver miss simulated samples.
                until = time.monotonic() + 1.5
                while self.state['received'] < index + 1 and not self.cancel.is_set():
                    if self.proc.poll() is not None or time.monotonic() > until:
                        raise RuntimeError(f'Application did not acknowledge point {index+1}')
                    self.cancel.wait(0.002)
            else:
                completed = True
        except Exception as error:
            with self.lock:
                self.state['error'] = str(error)
        finally:
            self.sample()
            if self.proc and self.proc.poll() is None:
                try:
                    if self.app_pid:
                        os.kill(self.app_pid, signal.SIGTERM)
                    else:
                        os.killpg(self.proc.pid, signal.SIGTERM)
                    self.proc.wait(timeout=4)
                except (ProcessLookupError, subprocess.TimeoutExpired):
                    if self.proc.poll() is None:
                        os.killpg(self.proc.pid, signal.SIGKILL)
                        self.proc.wait(timeout=2)
            for reader in readers:
                reader.join(timeout=2)
            if self.proc:
                self.proc.stdout.close()
                self.proc.stderr.close()
            with self.lock:
                self.feed_fd = None
            for sock in (connection, listener):
                if sock is not None:
                    sock.close()
            for fd in (trace_write, trace_read):
                if fd is not None:
                    os.close(fd)
            after = fingerprint(self.output_dir)
            with self.lock:
                self.state['elapsed'] = time.monotonic()-self.started if self.started else 0
                self.state['exit_code'] = self.proc.returncode if self.proc else None
                self.state['files_changed'] = sorted(name for name in set(self.before or {}) | set(after)
                    if (self.before or {}).get(name) != after.get(name))
                self.state['files_before'] = self.before
                self.state['files_after'] = after
                if self.state['sqlite_write_calls'] or self.state['files_changed']:
                    self.state['audit'] = 'Local writes detected'
                elif self.state['received'] == 0:
                    self.state['audit'] = 'No samples processed'
                elif self.state['trace_available']:
                    self.state['audit'] = 'No SQLite writes observed'
                else:
                    self.state['audit'] = 'Files unchanged; syscall tracing unavailable'
                if self.state['error'] or self.state['exit_code'] not in (None, 0):
                    self.state['status'] = 'error'
                else:
                    self.state['status'] = 'completed' if completed else 'stopped'
                if self.state['app']:
                    self.state['app']['alive'] = False


def handler_for(sim):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send(self, status, data, kind='application/json'):
            if not isinstance(data, bytes):
                data = json.dumps(data, allow_nan=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = urlsplit(self.path).path
            if path in ('/api/state', '/api/report'):
                self.send(200, sim.snapshot())
            elif path in ('/', '/app.js', '/style.css'):
                name, kind = {'/': ('index.html', 'text/html; charset=utf-8'),
                              '/app.js': ('app.js', 'text/javascript'),
                              '/style.css': ('style.css', 'text/css')}[path]
                self.send(200, (WEB/name).read_bytes(), kind)
            else:
                self.send(404, {'error': 'Not found'})

        def do_POST(self):
            origin = self.headers.get('Origin')
            if origin and urlsplit(origin).netloc != self.headers.get('Host'):
                self.send(403, {'error': 'Cross-origin control requests are not allowed'})
                return
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 <= length <= 4096 or self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                    raise ValueError('Expected a small JSON request')
                data = json.loads(self.rfile.read(length) or b'{}')
                if not isinstance(data, dict):
                    raise ValueError('Expected a JSON object')
                if self.path == '/api/start':
                    sim.start(data)
                elif self.path == '/api/stop':
                    sim.stop()
                else:
                    self.send(404, {'error': 'Not found'})
                    return
                self.send(200, sim.snapshot())
            except (ValueError, TypeError, OverflowError) as error:
                self.send(400, {'error': str(error)})
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=9977)
    parser.add_argument('--binary', type=Path, default=ROOT/'build/linux/arm64/release/gps-sensor-c')
    parser.add_argument('--runtime', type=Path, default=ROOT/'simulator/runtime')
    args = parser.parse_args()
    sim = Simulation(args.binary, args.runtime)
    server = ThreadingHTTPServer(('127.0.0.1', args.port), handler_for(sim))
    print(f'GPS simulator monitor: http://127.0.0.1:{args.port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        sim.shutdown()
        server.server_close()


if __name__ == '__main__':
    main()
