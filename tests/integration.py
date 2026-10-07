#!/usr/bin/env python3
"""Runs the real Wayland/QML/GStreamer executable with bounded timeouts."""
import json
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
    cmd = [str(ROOT/'scripts/run.sh'), '--run-seconds', str(seconds), '--metrics', str(OUT/f'{name}.jsonl'), *args]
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
        app = subprocess.Popen([str(ROOT/'scripts/run.sh'), '--camera', '--expect-video', '--expect-error', '--expect-recovery', '--run-seconds', '32', '--metrics', str(OUT/'recovery.jsonl')], env=env, stdout=log, stderr=subprocess.STDOUT)
        time.sleep(7); stop(fixture); fixture = None
        time.sleep(10); fixture = server()
        assert app.wait(timeout=35) == 0, (OUT/'recovery.log').read_text()
    print('PASS connection-loss/recovery', flush=True)
finally:
    if fixture: stop(fixture)
    if app.poll() is None: stop(app)
# The process self-checks all 50 cycles and exits after the final idle interval.
rows = sample_phase('cycles', 150, OUT, ['--demo', '--cycles', '50', '--expect-video'], allow_early_exit=True)
(OUT/'cycles-summary.json').write_text(json.dumps(summarize(rows), indent=2)+'\n')
metrics = [json.loads(line) for line in (OUT/'cycles.jsonl').read_text().splitlines()]
assert max(r['cycles_completed'] for r in metrics) == 50
hidden = [r for r in metrics if r['cycles_completed'] > 0 and not r['preview_requested'] and not r['pipeline_present']]
assert hidden, 'no complete teardown observed'
# Ignore initial GL allocator warmup; compare middle and late idle measurements.
idle_rss = [rows[min(len(rows)-1, int(r['elapsed_s']))]['rss_mib'] for r in hidden]
if len(idle_rss) >= 30:
    import statistics
    growth = statistics.mean(idle_rss[-10:]) - statistics.mean(idle_rss[10:20])
    assert growth < 16, f'idle RSS grew {growth:.1f} MiB after warmup'
print('PASS 50 preview cycles; pipeline released between cycles', flush=True)
