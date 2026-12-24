"""Exercise Grafana's PostGIS view in the same disposable database as ride history."""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import unittest

import psycopg
import test_journey_sessions as journey_fixture


@unittest.skipUnless(os.getenv('ARGOS_TEST_ADMIN_DSN'), 'requires disposable database')
class RidePathTests(unittest.TestCase):
    cleanup = journey_fixture.JourneyTests.cleanup

    def setUp(self):
        journey_fixture.JourneyTests.setUp(self)
        self.db = psycopg.connect(self.dsn)
        self.addCleanup(self.db.close)
        self.db.execute((Path(__file__).resolve().parents[2] /
                         'postgres/sql/roles/grafana_reader.sql').read_text())
        self.start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.db.execute("""INSERT INTO app.sessions(session_id,user_id,device,started_at,stopped_at)
            VALUES ('stats',1,'pi0805',%s,%s)""", (self.start, self.start + timedelta(minutes=1)))

    def add(self, second, offset, device='pi0805', *, raw=True, accuracy=None):
        self.db.execute("""INSERT INTO app.gps_points
            (user_id,device,source_session_id,is_raw,point_time,lat,lon,satellites_used,
             fix_quality,horizontal_accuracy_m)
            VALUES (1,%s,'test',%s,%s,37,%s,9,1,%s)""",
            (device, raw, self.start + timedelta(seconds=second), 127 + offset * .00001, accuracy))

    def read(self):
        self.db.execute('SET LOCAL ROLE grafana_reader')
        row = self.db.execute("""SELECT device, points, distance_m, moving_s,
                public.ST_GeometryType(path), public.ST_NumGeometries(path),
                public.ST_IsValid(path), public.ST_Length(path::public.geography)
            FROM app.ride_paths WHERE session_id='stats'""").fetchone()
        self.db.execute('RESET ROLE')
        return row

    def test_pause_outage_and_jump_break_the_line_and_the_totals_together(self):
        for second, offset in [(0,0), (1,1), (4,4), (5,5), (18,18), (19,19), (20,1000), (21,1001)]:
            self.add(second, offset)
        self.db.execute("""UPDATE app.sessions SET pauses=tstzmultirange(tstzrange(%s,%s,'[)'))
                           WHERE session_id='stats'""",
                        (self.start + timedelta(seconds=2), self.start + timedelta(seconds=4)))
        self.add(3, 3)  # delivered after resume, but measured during the pause
        self.add(6, 6, raw=False)
        device, points, metres, moving, kind, parts, valid, length = self.read()
        self.assertEqual((device, points, moving), ('pi0805', 8, 4))
        self.assertEqual((kind, parts, valid), ('ST_MultiLineString', 4, True))
        self.assertAlmostEqual(metres, 3.56, places=2)
        self.assertAlmostEqual(length, metres, places=5)

    def test_no_line_until_there_is_an_actual_segment(self):
        for count in range(3):
            with self.subTest(count=count):
                self.assertEqual(self.read()[1:], (count, 0, 0, None, None, None, None))
            self.add(count, 0)
        self.add(3, 1)
        self.add(3, 1)  # a repeated delivery splits neither time nor distance
        self.add(4, 2)
        _, points, metres, moving, kind, parts, valid, length = self.read()
        self.assertEqual((points, moving, kind, parts, valid), (6, 2, 'ST_LineString', 1, True))
        self.assertAlmostEqual(metres, 1.78, places=2)
        self.assertAlmostEqual(length, metres, places=5)

    def test_best_source_and_moving_speed_threshold_are_unchanged(self):
        for second in range(13):
            self.add(second, second)
        for second in range(10):
            self.add(second, second / 2, 'iphone08', accuracy=5)
        self.add(11, 11, 'iphone08', accuracy=50)
        self.assertEqual(self.read()[:2], ('pi0805', 13))
        self.add(10, 5, 'iphone08', accuracy=25)
        device, points, metres, moving, *_ = self.read()
        self.assertEqual((device, points, moving), ('iphone08', 11, 0))
        self.assertAlmostEqual(metres, 4.45, places=2)
