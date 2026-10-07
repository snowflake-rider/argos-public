#!/usr/bin/env python3
"""Native Qt smoke tests. Run inside Xvfb for mouse automation; no network needed.
Tests the actual app; physical touchscreen and Pi GPU still require device checks.
"""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'build/argos-dashboard'
OUT = ROOT / 'results/map-ui'
OUT.mkdir(parents=True, exist_ok=True)
ENV = os.environ.copy()
ENV['QT_QPA_PLATFORM'] = 'xcb'

def launch(name, args, seconds):
    folder = Path(tempfile.mkdtemp(prefix=name+'-', dir=OUT))
    log = (folder/'app.log').open('w')
    proc = subprocess.Popen([str(APP), '--run-seconds', str(seconds), '--metrics', str(folder/'metrics.jsonl'), '--recordings-dir', str(folder/'tracks'), *args], env=ENV, stdout=log, stderr=subprocess.STDOUT)
    return proc, folder, log

def finish(proc, folder, log):
    try:
        assert proc.wait(timeout=35) == 0, (folder/'app.log').read_text()
    finally:
        if proc.poll() is None:
            proc.kill(); proc.wait()
        log.close()
    text = (folder/'app.log').read_text()
    for bad in ('Unable to add', 'CRITICAL', 'ReferenceError', 'TypeError', 'binding loop', 'secret-test'):
        assert bad not in text, text
    return [json.loads(line) for line in (folder/'metrics.jsonl').read_text().splitlines()]

def mouse(*args):
    subprocess.run(['xdotool', *map(str,args)], check=True)

def click(x,y):
    mouse('mousemove', x,y,'click',1)

def main():
    proc, folder, log = launch('controls', ['--demo','--record','--route',str(ROOT/'assets/demo/planned.gpx'),'--screenshot',str(OUT/'map.png')],24)
    try:
        time.sleep(4)
        mouse('mousemove',430,220,'mousedown',1,'mousemove',550,250,'sleep',.25,'mouseup',1)
        time.sleep(2)
        click(700,390) # Recenter
        time.sleep(2)
        click(80,310) # Pause
        time.sleep(2)
        click(80,310) # Resume
        time.sleep(2)
        click(80,420) # Camera
        time.sleep(5)
        click(75,417) # Back
        time.sleep(2)
        click(55,366) # Stop
        rows=finish(proc,folder,log)
    except BaseException:
        proc.kill();proc.wait();log.close();raise
    assert any(not r['map_following'] for r in rows)
    assert rows[-1]['map_following']
    assert any(r['recording_state']=='paused' for r in rows)
    assert rows[-1]['recording_state']=='stopped'
    active=[r for r in rows if r['preview_active']]
    assert len(active)>=2 and active[-1]['recorded_samples']>active[0]['recorded_samples'], rows
    assert any(r['video_rendered']>=4 for r in active)
    assert not rows[-1]['pipeline_present']
    assert all(r['display_points']<=2048 for r in rows)
    assert any(r['map_status'].startswith('Offline demo') for r in rows)
    db=sqlite3.connect(folder/'tracks/tracks.sqlite3')
    track_id,state=db.execute('SELECT id,state FROM tracks').fetchone()
    assert state=='stopped'
    recorded=db.execute('SELECT count(*) FROM points').fetchone()[0]
    assert db.execute('SELECT count(DISTINCT segment) FROM points').fetchone()[0]>=2
    subprocess.run([str(ROOT/'build/argos-track'),'--recordings-dir',str(folder/'tracks'),'--export',track_id,'--output',str(folder/'export.gpx')],check=True)
    assert len(ET.parse(folder/'export.gpx').findall('.//{*}trkpt'))==recorded
    print('PASS pan/recenter, pause/resume/stop, camera/back recording continuity, teardown, full GPX export',flush=True)

    config=OUT/'unavailable.local.json'
    config.write_text(json.dumps({'style_url':'http://127.0.0.1:18999/secret-test.json','attribution':'Unavailable test provider'}))
    # Replay overrides GPS hardware independently of the provider mode.
    replay=OUT/'gps.jsonl'
    import datetime
    start=datetime.datetime(2026,10,7,12,tzinfo=datetime.timezone.utc)
    replay.write_text(''.join(json.dumps({'timestamp':(start+datetime.timedelta(seconds=i)).isoformat(),'latitude':37.5665+i*.00003,'longitude':126.978,'valid':True})+'\n' for i in range(30)))
    proc,folder,log=launch('provider-failure',['--map-config',str(config),'--replay',str(replay),'--record'],18)
    rows=finish(proc,folder,log)
    assert any('unavailable' in r['map_status'] for r in rows)
    assert rows[-1]['recorded_samples']>=15
    print('PASS provider failure remains visible while GPS recording continues',flush=True)
    proc,folder,log=launch('stationary',['--demo','--stationary'],8)
    rows=finish(proc,folder,log)
    # Event-driven map must not run a continuous 60-Hz rendering loop at rest.
    assert sum(r['present_count'] for r in rows[3:])<=12,rows
    print('PASS stationary rendering settles',flush=True)

if __name__=='__main__':
    main()
