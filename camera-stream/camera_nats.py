#!/usr/bin/env python3
"""Bounded MJPEG/NATS camera experiment. No GPS code or stream is modified."""
import argparse
import asyncio
import contextlib
import json
import math
import shutil
import signal
import struct
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from recording import Mp4Recorder

from features import require_legacy_nats
require_legacy_nats()

import nats
from nats.js.api import AckPolicy, ConsumerConfig, DeliverPolicy, StorageType, StreamConfig

HEADER = struct.Struct('!QQq')  # sequence, Pi frame-ready monotonic ns, estimated Mac-Pi offset ns
HTML = '''<!doctype html><meta charset="utf-8"><title>Argos camera latency</title>
<style>body{background:#111820;color:#e4edf6;font:16px system-ui;margin:32px;max-width:1080px}img{width:100%;max-width:960px;background:#000}pre{line-height:1.6}small{color:#acbfd1}</style>
<h1>Argos · pi0805 camera</h1><p id="status">Connecting…</p><img id="camera" alt="Live webcam feed"><pre id="stats"></pre>
<small>Transport age starts when a complete JPEG reaches the Pi publisher. It excludes camera exposure, USB/FFmpeg buffering, JPEG decoding and display. One-way age uses a clock-offset estimate. Echo RTT needs no clock synchronization.</small>
<script>
const img=document.querySelector('#camera');let old;
async function frame(){try{const r=await fetch('/frame.jpg',{cache:'no-store'});if(r.ok){const u=URL.createObjectURL(await r.blob());await new Promise(resolve=>{img.onload=resolve;img.onerror=resolve;img.src=u});if(old)URL.revokeObjectURL(old);old=u}}catch(e){}setTimeout(frame,33)}frame();
setInterval(async()=>{try{const r=await fetch('/stats');const s=await r.json();document.querySelector('#status').textContent=s.mode+' · '+s.resolution+' · '+(s.frame_age_seconds<2?'LIVE':'WAITING / STOPPED');document.querySelector('#stats').textContent=JSON.stringify(s,null,2)}catch(e){document.querySelector('#status').textContent='Stream stopped'}},1000);
</script>'''


def summary(values):
    v = sorted(values)
    if not v:
        return None
    return {'samples': len(v), 'p50_ms': round(v[len(v)//2], 3),
            'p95_ms': round(v[min(len(v)-1, int(len(v)*.95))], 3),
            'max_ms': round(v[-1], 3)}


class CameraError(RuntimeError):
    """An operational error with an actionable CLI message."""


async def connect(url):
    nc = nats.NATS()
    last_error = None

    async def on_error(error):
        nonlocal last_error
        last_error = error
        if nc.is_connected:
            print(f'NATS warning: {error}', file=sys.stderr)

    try:
        # In nats-py, max_reconnect_attempts=0 does NOT bound initial retries.
        # Also bound the entire handshake (including a stalled SSH forward).
        await asyncio.wait_for(nc.connect(url, connect_timeout=3,
            allow_reconnect=False, max_reconnect_attempts=1, reconnect_time_wait=.2,
            error_cb=on_error, pending_size=2*1024*1024), timeout=5)
        return nc
    except (OSError, nats.errors.Error, asyncio.TimeoutError) as error:
        await nc.close()
        endpoint = urlsplit(url)
        address = f'{endpoint.hostname}:{endpoint.port or 4222}'
        cause = last_error or error
        reason = 'connection refused' if isinstance(cause, ConnectionRefusedError) else type(cause).__name__
        hint = 'Check that the NATS broker is running and the URL/credentials are correct.'
        if endpoint.hostname in ('127.0.0.1', 'localhost') and endpoint.port == 14223:
            hint = ('On the Mac, check NATS at 127.0.0.1:4222, then keep this running:\n'
                    '  ssh -N -o ExitOnForwardFailure=yes '
                    '-R 127.0.0.1:14223:127.0.0.1:4222 pi0805')
        raise CameraError(f'Cannot connect to NATS at {address}: {reason}.\n{hint}') from error
    except BaseException:
        await nc.close()
        raise


async def require_jetstream(nc):
    try:
        await nc.jetstream().account_info()
    except (nats.errors.Error, asyncio.TimeoutError) as error:
        raise CameraError('NATS is reachable, but JetStream is unavailable to this connection. '
                          'Check the Mac broker/account configuration, or use --mode core on both ends.') from error


async def calibrate_clock(nc, a, probes=20):
    offsets = []
    for _ in range(probes):
        before = time.monotonic_ns()
        try:
            reply = await nc.request('argos.camera.test.' + a.run + '.clock', b'', timeout=3)
        except (nats.errors.NoRespondersError, nats.errors.TimeoutError) as error:
            raise CameraError(f'NATS is reachable, but the camera receiver for run {a.run!r} did not answer. '
                              f'Start the Mac receiver first with --run {a.run} --mode {a.mode}; '
                              'wait for its ready message, then retry.') from error
        after = time.monotonic_ns()
        try:
            remote_time = int(reply.data)
        except ValueError as error:
            raise CameraError('The receiver returned an invalid clock reply.') from error
        offsets.append((after-before, remote_time-(before+after)//2))
    return min(offsets)


async def check_connection(a):
    nc = await connect(a.url)
    try:
        if a.mode != 'core':
            await require_jetstream(nc)
        if a.role == 'publish':
            await calibrate_clock(nc, a, probes=1)
        print(json.dumps({'check': 'ok', 'role': a.role, 'run': a.run,
                          'mode': a.mode, 'receiver_ready': a.role == 'publish'}), flush=True)
    finally:
        await nc.close()


async def receive(a):
    nc = await connect(a.url)
    js = nc.jetstream()
    stream = 'CAM_TEST_' + a.run
    subject = 'argos.camera.test.' + a.run
    state = {'mode': a.mode, 'resolution': a.size, 'frames': 0, 'bytes': 0,
             'latest': b'', 'last': 0, 'last_display': 0, 'first': 0, 'start': time.monotonic(), 'publisher': {}}
    ages = deque(maxlen=100000)
    arrivals = deque(maxlen=60)
    owned = False
    server = None
    sub = None
    recorder = Mp4Recorder(a.record, a.fps) if a.record else None

    async def clock_reply(msg):
        await msg.respond(str(time.monotonic_ns()).encode())

    async def stats_reply(msg):
        state['publisher'] = json.loads(msg.data)

    async def frame(msg):
        now = time.monotonic_ns()
        if len(msg.data) < HEADER.size + 4:
            return
        seq, sent, offset = HEADER.unpack_from(msg.data)
        jpeg = msg.data[HEADER.size:]
        if not jpeg.startswith(b'\xff\xd8') or not jpeg.endswith(b'\xff\xd9'):
            return
        age = (now - sent - offset) / 1e6
        ages.append(age)
        state['frames'] += 1
        state['bytes'] += len(jpeg)
        state['last'] = time.monotonic()
        if recorder:
            recorder.submit(jpeg)
        if not state['first']:
            state['first'] = state['last']
        arrivals.append(state['last'])
        # Discard stale images; retain one current frame for all browser clients.
        if age < 250:
            state['latest'] = jpeg
            state['last_display'] = time.monotonic()
        await nc.publish(subject + '.echo', struct.pack('!QQ', seq, sent))

    def stats():
        return {k: v for k, v in state.items() if k not in ('latest', 'last', 'last_display', 'first', 'start')} | {
            'frame_age_seconds': round(time.monotonic()-state['last_display'], 2) if state['last_display'] else 999,
            'average_receive_fps': round((state['frames']-1)/(state['last']-state['first']), 2) if state['frames']>1 else 0,
            'receive_fps': round((len(arrivals)-1)/(arrivals[-1]-arrivals[0]), 2) if len(arrivals)>1 else 0,
            'estimated_frame_ready_to_mac': summary(ages),
            'recording': recorder.stats() if recorder else None}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == '/':
                data, content = HTML.encode(), 'text/html; charset=utf-8'
            elif self.path == '/stats':
                data, content = json.dumps(stats()).encode(), 'application/json'
            elif self.path.startswith('/frame.jpg'):
                data, content = state['latest'], 'image/jpeg'
                if not data or time.monotonic()-state['last_display'] > 2:
                    self.send_error(503)
                    return
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', content)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                self.wfile.write(data)
        def log_message(self, *args):
            pass

    try:
        if a.mode != 'core':
            await require_jetstream(nc)
        if recorder:
            await recorder.start()
        await nc.subscribe(subject + '.clock', cb=clock_reply)
        await nc.subscribe(subject + '.stats', cb=stats_reply)
        if a.mode == 'core':
            sub = await nc.subscribe(subject + '.frame', cb=frame, pending_msgs_limit=8)
        else:
            await js.add_stream(config=StreamConfig(name=stream, subjects=[subject+'.frame'],
                storage=StorageType.MEMORY if a.mode == 'js-memory' else StorageType.FILE,
                max_age=2, max_bytes=32*1024*1024, max_msgs=60, max_msg_size=1024*1024,
                num_replicas=1))
            owned = True
            # Ephemeral push consumer, no historical replay and no stale-frame retries.
            sub = await js.subscribe(subject+'.frame', stream=stream, cb=frame,
                config=ConsumerConfig(deliver_policy=DeliverPolicy.NEW, ack_policy=AckPolicy.NONE,
                                      inactive_threshold=10), pending_msgs_limit=8)
        await nc.flush()
        server = ThreadingHTTPServer(('127.0.0.1', a.port), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        print(json.dumps({'ready': True, 'viewer': f'http://127.0.0.1:{a.port}', 'run': a.run}), flush=True)
        if recorder:
            # Propagate encoder failures instead of silently continuing a test.
            done, _ = await asyncio.wait([recorder.task], timeout=a.seconds)
            if done:
                await recorder.task
        else:
            await asyncio.sleep(a.seconds)
    finally:
        try:
            if server:
                server.shutdown()
                server.server_close()
            if sub:
                await sub.unsubscribe()
        finally:
            try:
                if recorder:
                    await recorder.close()
            finally:
                try:
                    result = stats()
                    print(json.dumps({'receiver': result}), flush=True)
                    if a.output:
                        Path(a.output).write_text(json.dumps(result, indent=2)+'\n')
                finally:
                    try:
                        if owned:
                            await js.delete_stream(stream)
                    finally:
                        await nc.close()


async def publish(a):
    nc = await connect(a.url)
    js = nc.jetstream()
    subject = 'argos.camera.test.' + a.run
    echo_times = deque(maxlen=100000)
    publish_times = deque(maxlen=100000)
    q = asyncio.Queue(maxsize=1)
    metrics = {'captured': 0, 'published': 0, 'capture_drops': 0, 'oversize_drops': 0}
    proc = None
    capture = None
    reporting = None

    async def echo(msg):
        _, sent = struct.unpack('!QQ', msg.data)
        echo_times.append((time.monotonic_ns()-sent)/1e6)

    try:
        if a.mode != 'core':
            await require_jetstream(nc)
        await nc.subscribe(subject+'.echo', cb=echo)
        await nc.flush()
        best_rtt, offset = await calibrate_clock(nc, a)
    except BaseException:
        await nc.close()
        raise

    async def read_camera():
        buffer = bytearray()
        while chunk := await proc.stdout.read(65536):
            buffer.extend(chunk)
            while True:
                start = buffer.find(b'\xff\xd8')
                end = buffer.find(b'\xff\xd9', max(0, start)+2)
                if start < 0 or end < 0:
                    break
                jpeg = bytes(buffer[start:end+2])
                del buffer[:end+2]
                metrics['captured'] += 1
                item = (metrics['captured'], time.monotonic_ns(), jpeg)
                if q.full():
                    q.get_nowait()
                    metrics['capture_drops'] += 1
                q.put_nowait(item)
            if len(buffer) > 4*1024*1024:
                raise RuntimeError('Camera JPEG exceeds 4 MiB or is malformed')
        raise RuntimeError(f'FFmpeg ended unexpectedly (exit {await proc.wait()})')

    def stats():
        return metrics | {'echo_round_trip': summary(echo_times),
                          'publish_ack' if a.mode != 'core' else 'publish_flush': summary(publish_times),
                          'clock_best_rtt_ms': round(best_rtt/1e6, 3),
                          'clock_offset_uncertainty_ms': round(best_rtt/2e6, 3)}

    async def report():
        while True:
            await nc.publish(subject+'.stats', json.dumps(stats()).encode())
            await asyncio.sleep(1)

    try:
        proc = await asyncio.create_subprocess_exec('ffmpeg', '-hide_banner', '-loglevel', 'error',
            '-f', 'v4l2', '-input_format', 'mjpeg', '-video_size', a.size, '-framerate', str(a.fps),
            '-i', a.device, '-an', '-c:v', 'copy', '-f', 'image2pipe', '-flush_packets', '1', 'pipe:1',
            stdout=asyncio.subprocess.PIPE)
        capture = asyncio.create_task(read_camera())
        reporting = asyncio.create_task(report())
        deadline = time.monotonic()+a.seconds
        while time.monotonic() < deadline:
            if capture.done():
                await capture
            try:
                seq, sent, jpeg = await asyncio.wait_for(q.get(), timeout=1)
            except asyncio.TimeoutError:
                if capture.done():
                    await capture
                continue
            payload = HEADER.pack(seq, sent, offset)+jpeg
            if len(payload) > nc.max_payload:
                metrics['oversize_drops'] += 1
                continue
            started = time.monotonic_ns()
            if a.mode == 'core':
                await nc.publish(subject+'.frame', payload)
                await nc.flush(timeout=2)
            else:
                await js.publish(subject+'.frame', payload, timeout=2)
            publish_times.append((time.monotonic_ns()-started)/1e6)
            metrics['published'] += 1
        await asyncio.sleep(.2)
    finally:
        for task in (reporting, capture):
            if task:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        if proc and proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.communicate(), 3)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.communicate()
        print(json.dumps({'publisher': stats()}), flush=True)
        try:
            if nc.is_connected:
                await nc.publish(subject+'.stats', json.dumps(stats()).encode())
                await nc.flush()
        finally:
            await nc.close()


async def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('role', choices=['publish', 'receive'])
    p.add_argument('--url', help='NATS URL (publish: localhost:14223; receive: localhost:4222)')
    p.add_argument('--run', required=True)
    p.add_argument('--mode', choices=['core', 'js-memory', 'js-file'], default='js-file')
    p.add_argument('--seconds', type=float, default=30)
    p.add_argument('--size', default='1280x720')
    p.add_argument('--fps', type=int, default=30)
    p.add_argument('--device', default='/dev/video0')
    p.add_argument('--port', type=int, default=8765)
    p.add_argument('--output')
    p.add_argument('--record', metavar='PATH.mp4', help='receive only: save incoming webcam frames as H.264 MP4')
    p.add_argument('--check', action='store_true', help='check NATS, JetStream, and publisher receiver readiness without opening the camera or recording')
    a = p.parse_args()
    if a.url is None:
        a.url = 'nats://127.0.0.1:' + ('14223' if a.role == 'publish' else '4222')
    try:
        endpoint = urlsplit(a.url)
        port = endpoint.port if endpoint.port is not None else 4222
        if endpoint.scheme not in ('nats', 'tls') or not endpoint.hostname or not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        p.error('--url must be a valid nats://HOST:PORT or tls://HOST:PORT URL')
    if not a.run.isalnum() or not math.isfinite(a.seconds) or a.seconds <= 0 or a.fps <= 0:
        p.error('run must be alphanumeric; seconds and fps must be positive')
    if a.record and (a.role != 'receive' or Path(a.record).suffix.lower() != '.mp4'):
        p.error('--record requires the receive role and an .mp4 output path')
    task = asyncio.current_task()
    for sig in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sig, task.cancel)
    if a.check:
        await check_connection(a)
        return
    if shutil.which('ffmpeg') is None and (a.role == 'publish' or a.record):
        raise CameraError('FFmpeg is required for camera capture/MP4 recording. Install ffmpeg on this machine.')
    if a.role == 'publish' and not Path(a.device).exists():
        raise CameraError(f'Camera device {a.device} does not exist. Run publish on the Pi or select --device PATH.')
    await (publish(a) if a.role == 'publish' else receive(a))


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    except (CameraError, OSError, nats.errors.Error, asyncio.TimeoutError, RuntimeError) as error:
        print(f'Error: {error}', file=sys.stderr)
        sys.exit(1)
