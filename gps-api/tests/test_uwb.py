import sqlite3
import tempfile
import unittest
from pathlib import Path
from argos_gps.uwb import range_snapshot


class UWBTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)/'ranges.db'
        with sqlite3.connect(self.path) as db:
            db.execute('CREATE TABLE uwb_range (peer_address TEXT, distance_m REAL, received_at_ms INTEGER, monotonic_ms INTEGER)')

    def add(self, peer='AA02', distance=2.75, wall=999000, mono=99000):
        with sqlite3.connect(self.path) as db:
            db.execute('INSERT INTO uwb_range VALUES (?,?,?,?)', (peer, distance, wall, mono))

    def read(self, peer='AA02'):
        return range_snapshot(str(self.path), peer, wall_clock=lambda: 1000, monotonic_clock=lambda: 100)

    def test_fresh_expected_peer_zero_and_filtering(self):
        self.add()
        self.add(peer='AA01', distance=77)
        self.assertEqual(self.read()['distance_m'], 2.75)
        self.assertEqual(self.read()['sample_age_s'], 1)
        self.add(distance=0)
        self.assertEqual(self.read()['distance_m'], 0)

    def test_no_data_is_not_zero_and_does_not_create_database(self):
        self.assertEqual(self.read()['status'], 'waiting')
        missing = Path(self.temp.name)/'missing.db'
        self.assertIsNone(range_snapshot(str(missing), 'AA02')['distance_m'])
        self.assertFalse(missing.exists())

    def test_old_future_previous_boot_invalid_ranges_hidden(self):
        for overrides in [dict(wall=990000), dict(mono=90000), dict(wall=1001000),
                          dict(mono=101000), dict(distance=-1), dict(distance=float('inf'))]:
            self.add(**overrides)
            self.assertIsNone(self.read()['distance_m'])

    def test_age_uses_more_conservative_clock(self):
        self.add(wall=996000, mono=93000)
        self.assertEqual(self.read()['sample_age_s'], 7)
        self.assertIsNone(self.read("AA02' OR 1=1--")['distance_m'])
