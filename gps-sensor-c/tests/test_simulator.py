"""Simulator, timing, GPSD streaming, and write-audit regression tests."""
import json
import os
from pathlib import Path
import sqlite3
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing
from unittest.mock import patch
from datetime import datetime, timezone

from simulator.route import make_route, seed_database, load_database, distance, nmea, gpsd_reports
from simulator.app import Simulation, ROOT


class RouteTests(unittest.TestCase):
    def test_waypoints_rate_and_table(self):
        points, meta = make_route()
        self.assertEqual(points[0], [37.5186875, 127.1065625])
        self.assertEqual(points[0], points[-1])
        stop = [37.5223125, 127.0993125]
        self.assertEqual(points[meta['stop_index']], stop)
        self.assertEqual(points[meta['resume_index']], stop)
        self.assertEqual(meta['resume_index']-meta['stop_index'], 15)
        self.assertLess(max(distance(a, b) for a, b in zip(points, points[1:])), 5.01)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'gps_sim.db'
            seed_database(path, points)
            self.assertEqual(load_database(path), points)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual([r[1] for r in db.execute('pragma table_info(gps_sim)')], ['lat','lon'])
                self.assertEqual(db.execute('select count(*) from gps_sim').fetchone()[0], len(points))

    def test_nmea_checksums_and_invalid_config(self):
        points, _ = make_route()
        payload = nmea(points[1], points[0], datetime(2026,10,8,1,2,3,tzinfo=timezone.utc), 1)
        lines = payload.decode().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith('$GNRMC,010203.000,A,'))
        for line in lines:
            body, expected = line[1:].split('*')
            check = 0
            for byte in body.encode(): check ^= byte
            self.assertEqual(check, int(expected, 16))
        for args in [(0,18,15), (1,0,15), (1,18,-1), (float('nan'),18,15)]:
            with self.assertRaises(ValueError): make_route(*args)

    def test_gpsd_json_units_and_diagnostics(self):
        a, b = [37.5, 127], [37.5001, 127]
        tpv, sky = map(json.loads, gpsd_reports(b, a,
            datetime(2026, 10, 9, tzinfo=timezone.utc), 1).splitlines())
        self.assertEqual(tpv['class'], 'TPV')
        self.assertEqual(tpv['status'], 8)
        self.assertAlmostEqual(tpv['speed'], distance(a, b))
        self.assertEqual(tpv['track'], 0)
        self.assertEqual(sky['hdop'], .8)
        self.assertEqual(sum(s['used'] for s in sky['satellites']), 12)

    def test_trace_counts_database_writes_but_not_logs(self):
        # Exercise parser without starting the permanent procfs sampler.
        sim = Simulation.__new__(Simulation)
        import threading
        sim.lock = threading.RLock()
        sim.state = {'sqlite_write_calls':0,'sqlite_write_bytes':0,'sqlite_paths':[]}
        read, write = os.pipe()
        os.write(write, b'12 write(2<pipe:[14]>, "hello", 5) = 5\n'
                       b'12 pwrite64(4</tmp/gps.db>, "bytes", 4096, 0) = 4096\n'
                       b'12 write(5</tmp/gps.db-wal>, "bytes", 32) = 32\n'
                       b'12 pwrite64(4</tmp/gps.db>, "bytes", 40, 0) = -1 ENOSPC\n')
        os.close(write)
        sim.trace_reader(read)
        self.assertEqual(sim.state['sqlite_write_calls'], 2)
        self.assertEqual(sim.state['sqlite_write_bytes'], 4128)

    @unittest.skipUnless(shutil.which('strace'), 'strace is required for positive control')
    def test_actual_sqlite_writes_are_detected(self):
        import threading
        sim = Simulation.__new__(Simulation)
        sim.lock = threading.RLock()
        sim.state = {'sqlite_write_calls':0,'sqlite_write_bytes':0,'sqlite_paths':[]}
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp)/'trace.txt'
            database = Path(tmp)/'positive-control.db'
            subprocess.run(['strace','-f','-qq','-yy','-e','trace=write,pwrite64,writev',
                '-o',str(trace),sys.executable,'-c',
                'import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); '
                'c.execute("create table example(value)"); '
                'c.execute("insert into example values (7)"); c.commit(); c.close()',
                str(database)], check=True)
            sim.trace_reader(os.open(trace, os.O_RDONLY))
            self.assertGreater(sim.state['sqlite_write_calls'], 0)
            self.assertGreater(sim.state['sqlite_write_bytes'], 0)
            self.assertIn(str(database), sim.state['sqlite_paths'])


class GPSDIntegrationTests(unittest.TestCase):
    def test_real_app_at_one_hz_and_no_file_writes(self):
        binary = ROOT/'build/linux/arm64/release/gps-sensor-c'
        if not binary.exists(): self.skipTest('Build application first with xmake')
        with tempfile.TemporaryDirectory() as tmp:
            sim = Simulation(binary, tmp)
            self.addCleanup(sim.shutdown)
            old_data = sim.output_dir/'gps.db'
            old_data.write_bytes(b'preexisting data must not change')
            points, meta = make_route()
            points = points[:4]
            meta.update(point_count=4, duration_seconds=3)
            with patch('simulator.app.make_route', return_value=(points,meta)):
                sim.start({'hz':1,'speed_kmh':18,'stop_seconds':15})
            sim.worker.join(timeout=10)
            self.assertFalse(sim.worker.is_alive())
            state = sim.snapshot()
            self.assertEqual(state['status'],'completed',state['error'])
            self.assertEqual(state['received'],4)
            self.assertEqual(state['sent'],4)
            self.assertAlmostEqual(state['observed_hz'],1,delta=.05)
            self.assertAlmostEqual(state['position'][0],points[-1][0],places=6)
            self.assertAlmostEqual(state['position'][1],points[-1][1],places=6)
            self.assertEqual(state['files_changed'],[])
            self.assertEqual(state['app']['write_bytes'],0)
            self.assertEqual(state['sqlite_write_calls'],0)
            self.assertEqual(old_data.read_bytes(),b'preexisting data must not change')


if __name__ == '__main__':
    unittest.main()
