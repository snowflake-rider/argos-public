#!/usr/bin/env python3
"""Runs the real Wayland/QML/GStreamer executable with bounded timeouts."""
import json
import datetime
import os
from pathlib import Path
import subprocess
import sys
import time
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from benchmark import sample_phase, summarize
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'results' / 'integration'
OUT.mkdir(parents=True, exist_ok=True)


def run(name, args, uri=None, seconds=10):
    env = os.environ.copy()
    env.pop('ARGOS_VIDEO_URI', None)
    if uri is not None:
        env['ARGOS_VIDEO_URI'] = uri
    cmd = [str(ROOT/'scripts/run.sh'), '--run-seconds', str(seconds), '--metrics', str(OUT/f'{name}.jsonl'), '--recordings-dir', str(OUT/f'{name}-tracks'), *args]
    with (OUT/f'{name}.log').open('w') as log:
        result = subprocess.run(cmd, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=seconds+20)
    text = (OUT/f'{name}.log').read_text()
    assert result.returncode == 0, (name, result.returncode, text)
    assert 'secret-test' not in text, 'credentials leaked'
    assert not any(word in text for word in ('CRITICAL', 'binding loop', 'ReferenceError', 'TypeError')), text
    rows = [json.loads(line) for line in (OUT/f'{name}.jsonl').read_text().splitlines()]
    assert rows and any(row['renderer'] != 'uninitialized' for row in rows), name
    print(f'PASS {name}', flush=True)
    return rows


def server(codec='h264'):
    log = (OUT/f'fixture-{codec}.log').open('a')
    proc = subprocess.Popen([str(ROOT/'build/rtsp-fixture'), codec], stdout=log, stderr=subprocess.STDOUT)
    log.close()
    time.sleep(1)
    assert proc.poll() is None, 'fixture failed'
    return proc


def stop(proc):
    proc.terminate()
    proc.wait(timeout=10)


def lifecycle(name, args):
    # Real RTSP video can use the independent deterministic GPS file adapter.
    if '--demo' not in args:
        replay = OUT / f'{name}-gps.ndjson'
        epoch = datetime.datetime(2026, 10, 7, 12, tzinfo=datetime.timezone.utc)
        replay.write_text(''.join(json.dumps({
            'timestamp': (epoch + datetime.timedelta(seconds=i)).isoformat(),
            'valid': True, 'latitude': 37.5665 + i * .00001, 'longitude': 126.978,
        }) + '\n' for i in range(300)))
        args = [*args, '--replay', str(replay)]
    # The process exits only after all 50 cycles and the final idle interval.
    rows = sample_phase(name, 240, OUT, [*args, '--record', '--recordings-dir', str(OUT/f'{name}-tracks'), '--cycles', '50', '--expect-video'], allow_early_exit=True)
    (OUT/f'{name}-summary.json').write_text(json.dumps(summarize(rows), indent=2)+'\n')
    metrics = [json.loads(line) for line in (OUT/f'{name}.jsonl').read_text().splitlines()]
    assert max(r['cycles_completed'] for r in metrics) == 50
    camera = [r for r in metrics if r['preview_active']]
    assert camera and camera[-1]['recorded_samples'] > camera[0]['recorded_samples']
    assert all(r['recording_state'] == 'recording' for r in metrics[:-1])
    hidden = [r for r in metrics if r['cycles_completed'] > 0 and not r['preview_requested'] and not r['pipeline_present']]
    assert len(hidden) >= 30, 'insufficient completed teardown samples'
    # RSS includes allocator caching; compare idle samples after warmup.
    idle_rss = [min(rows, key=lambda row: abs(row['elapsed_s'] - r['elapsed_s']))['rss_mib'] for r in hidden]
    import statistics
    growth = statistics.mean(idle_rss[-10:]) - statistics.mean(idle_rss[10:20])
    assert growth < 16, f'idle RSS grew {growth:.1f} MiB after warmup'
    print(f'PASS {name}: 50 preview cycles; late idle RSS growth {growth:.2f} MiB', flush=True)

if __name__ == '__main__':
    run('map', ['--demo', '--screenshot', str(OUT/'map.png')], seconds=5)
    run('demo-video', ['--demo', '--camera', '--expect-video', '--screenshot', str(OUT/'camera.png')])
    run('missing-uri', ['--camera', '--expect-error'], seconds=5)
    run('invalid-uri', ['--camera', '--expect-error'], uri='https://user:secret-test@example.invalid/video', seconds=5)
    run('unavailable', ['--camera', '--expect-error'], uri='rtsp://user:secret-test@127.0.0.1:18555/preview', seconds=12)
    for codec in ('h264', 'h265'):
        fixture = server(codec)
        try:
            run(codec, ['--camera', '--expect-video'], uri='rtsp://127.0.0.1:18554/preview', seconds=10)
        finally:
            stop(fixture)
    fixture = server()
    env = os.environ.copy()
    env['ARGOS_VIDEO_URI'] = 'rtsp://127.0.0.1:18554/preview'
    try:
        with (OUT/'recovery.log').open('w') as log:
            app = subprocess.Popen([str(ROOT/'scripts/run.sh'), '--camera', '--expect-video', '--expect-error', '--expect-recovery', '--run-seconds', '32', '--metrics', str(OUT/'recovery.jsonl'), '--recordings-dir', str(OUT/'recovery-tracks')], env=env, stdout=log, stderr=subprocess.STDOUT)
            time.sleep(7); stop(fixture); fixture = None
            time.sleep(10); fixture = server()
            assert app.wait(timeout=35) == 0, (OUT/'recovery.log').read_text()
        print('PASS connection-loss/recovery', flush=True)
    finally:
        if fixture: stop(fixture)
        if app.poll() is None: stop(app)
    lifecycle('cycles', ['--demo'])
    fixture = server()
    previous_uri = os.environ.get('ARGOS_VIDEO_URI')
    os.environ['ARGOS_VIDEO_URI'] = 'rtsp://127.0.0.1:18554/preview'
    try:
        lifecycle('rtsp-cycles', [])
    finally:
        stop(fixture)
        if previous_uri is None:
            os.environ.pop('ARGOS_VIDEO_URI', None)
        else:
            os.environ['ARGOS_VIDEO_URI'] = previous_uri
