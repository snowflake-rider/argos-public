import copy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import unittest
import uuid

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from argos_ingest import match_store

T0 = 1700000000000


def fixes(session="ride", device=None):
    return [
        {"row": 10, "ts_ms": T0, "latitude": 37, "longitude": 127,
         "session": session, "device": device},
        {"row": 12, "ts_ms": T0 + 10000, "latitude": 37, "longitude": 127.0001,
         "session": session, "device": device},
    ]


def points():
    return [{"point_index": i, "after_row": 10, "before_row": 12, "ts_ms": T0 + i * 5000,
             "latitude": 37, "longitude": lon}
            for i, lon in enumerate([127, 127.00001, 127.0001])]


class CheckTests(unittest.TestCase):
    def rejected(self, fix_list, confidence, point_list):
        with self.assertRaises(match_store.InvalidMatch):
            match_store.check(fix_list, confidence, point_list)

    def test_accepts_a_consistent_path(self):
        match_store.check(fixes(), 0.95, points())
        match_store.check(fixes(), 0.5, points())
        match_store.check(fixes(), 1, points())

    def test_confidence(self):
        for confidence in (float("nan"), 0.49, 1.01, "0.9", True, None):
            with self.subTest(confidence=confidence):
                self.rejected(fixes(), confidence, points())

    def test_source_session_allows_what_the_gps_decoder_allows(self):
        match_store.check(fixes(session="x" * 512), 0.95, points())
        for session in ("", "x" * 513, None):
            with self.subTest(session=session):
                self.rejected(fixes(session=session), 0.95, points())

    def test_fixes_are_ordered_and_close_in_time(self):
        for field, value in [("row", 10), ("row", 9), ("ts_ms", T0), ("ts_ms", T0 + 120001),
                             ("ts_ms", float(T0 + 10000))]:
            with self.subTest(field=field, value=value):
                changed = fixes()
                changed[1][field] = value
                self.rejected(changed, 0.95, points())
        self.rejected(fixes()[:1], 0.95, points())

    def test_point_validation(self):
        for field, value in [("ts_ms", T0 + 99999), ("after_row", 11), ("latitude", float("nan")),
                             ("point_index", True), ("longitude", 181), ("ts_ms", T0 - 1)]:
            with self.subTest(field=field, value=value):
                changed = points()
                changed[1][field] = value
                self.rejected(fixes(), 0.95, changed)

    def test_point_times_never_go_back(self):
        changed = points()
        changed[1]["ts_ms"], changed[2]["ts_ms"] = T0 + 10000, T0 + 9999
        self.rejected(fixes(), 0.95, changed)

    def test_path_starts_and_ends_at_the_gps_times(self):
        for index, value in [(0, T0 + 1), (2, T0 + 9999)]:
            with self.subTest(index=index):
                changed = points()
                changed[index]["ts_ms"] = value
                self.rejected(fixes(), 0.95, changed)

    def test_point_count(self):
        self.rejected(fixes(), 0.95, points()[:1])
        self.rejected(fixes(), 0.95, [])

    def test_every_pair_of_fixes_has_points_in_order(self):
        three = fixes() + [dict(fixes()[1], row=13, ts_ms=T0 + 20000)]
        self.rejected(three, 0.95, points())
        both = points() + [{"point_index": 3, "after_row": 12, "before_row": 13,
                            "ts_ms": T0 + 20000, "latitude": 37, "longitude": 127.0002}]
        match_store.check(three, 0.95, both)
        self.rejected(three, 0.95, [dict(p, point_index=i) for i, p in enumerate(reversed(both))])

    def test_equal_rounded_times_use_point_index(self):
        close = fixes()
        close[1]["ts_ms"] = T0 + 1
        changed = points()
        changed[1]["ts_ms"] = changed[2]["ts_ms"] = T0 + 1
        match_store.check(close, 0.95, changed)


class RowTests(unittest.TestCase):
    def test_event_id_names_rider_session_and_rows(self):
        self.assertEqual(match_store.event_id(1, fixes()), "r1:ride:10:12:bike-v2")

    def test_row_format(self):
        received = datetime(2026, 10, 12, tzinfo=timezone.utc)
        rows = match_store.point_rows(1, "iphone08", "stored-session", received,
                                      fixes(), 0.95, points())
        self.assertEqual(len(rows), 3)
        user, device, session, point_time, row_received, lat, lon, details = rows[1]
        self.assertEqual((user, device, session, row_received, lat, lon),
                         (1, "iphone08", "stored-session", received, 37, 127.00001))
        self.assertEqual(point_time, datetime.fromtimestamp(1700000005, timezone.utc))
        # Ride history reads after_row, before_row and synthetic from these details.
        self.assertEqual(details.obj, {
            "event_id": "r1:ride:10:12:bike-v2", "source_session": "ride", "point_index": 1,
            "after_row": 10, "before_row": 12, "ts_ms": T0 + 5000, "confidence": 0.95,
            "synthetic": False, "timestamp_method": "uniform_index_v1"})


MATCHED_COLUMNS = """user_id, device, source_session_id, point_time, lat, lon, details,
    altitude_m, ground_speed_kmh, course_deg, satellites_used, fix_quality, hdop"""


@unittest.skipUnless(os.environ.get("ARGOS_MATCH_TEST_POSTGRES") == "1",
                     "requires disposable PostgreSQL database")
class PostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.database = "argos_matched_test_" + uuid.uuid4().hex[:12]
        # The maintenance database is used only to create and drop the test database.
        cls.admin_dsn = make_conninfo(dbname="postgres", user=os.environ["POSTGRES_USER"],
                                      password=os.environ["POSTGRES_PASSWORD"])
        cls.dsn = make_conninfo(cls.admin_dsn, dbname=cls.database)
        with psycopg.connect(cls.admin_dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(cls.database)))
        try:
            with psycopg.connect(cls.dsn, autocommit=True) as conn:
                conn.execute(Path(os.environ["ARGOS_MATCH_SCHEMA"]).read_text())
                conn.execute("UPDATE app.users SET userpi='pi0805' WHERE user_id=1")
        except BaseException:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(cls.admin_dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(cls.database)))

    def setUp(self):
        with psycopg.connect(self.dsn) as conn:
            conn.execute("DELETE FROM app.gps_points")

    def store(self, fix_list=None, point_list=None):
        return match_store.store(self.dsn, 1, fix_list or fixes(), 0.95, point_list or points())

    def raw_row(self, session, user=1):
        with psycopg.connect(self.dsn) as conn:
            conn.execute("""INSERT INTO app.gps_points
                (user_id, source_session_id, is_raw, satellites_used, fix_quality)
                VALUES (%s, %s, true, 0, 0)""", (user, session))

    def matched_rows(self):
        with psycopg.connect(self.dsn) as conn:
            return conn.execute(f"""SELECT {MATCHED_COLUMNS} FROM app.gps_points
                WHERE NOT is_raw ORDER BY point_id""").fetchall()

    def test_exact_storage_and_repeats_append(self):
        self.raw_row("ride")
        for _ in range(2):
            self.assertEqual(self.store(), "r1:ride:10:12:bike-v2")
        rows = self.matched_rows()
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[1], (
            1, "pi0805", "ride", datetime.fromtimestamp(1700000005, timezone.utc), 37, 127.00001,
            {"event_id": "r1:ride:10:12:bike-v2", "source_session": "ride", "point_index": 1,
             "after_row": 10, "before_row": 12, "ts_ms": T0 + 5000, "confidence": 0.95,
             "synthetic": False, "timestamp_method": "uniform_index_v1"},
            None, None, None, None, None, None))
        self.assertEqual([row[6]["point_index"] for row in rows], [0, 1, 2, 0, 1, 2])
        changed = points()
        changed[1]["longitude"] = 127.00002
        self.store(point_list=changed)
        self.assertEqual(len(self.matched_rows()), 9)

    def test_rows_keep_the_device_they_were_matched_from(self):
        self.store(fix_list=fixes(session="iphone-ride", device="iphone08"))
        self.assertEqual({row[1] for row in self.matched_rows()}, {"iphone08"})

    def test_read_only_viewer_can_read_matched_rows(self):
        self.store()
        with psycopg.connect(self.dsn) as conn:
            if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname='argos_viewer'").fetchone():
                self.skipTest("this PostgreSQL server has no argos_viewer role")
            conn.execute("SET LOCAL ROLE argos_viewer")
            count = conn.execute("SELECT count(*) FROM app.gps_points WHERE NOT is_raw").fetchone()[0]
        self.assertEqual(count, 3)

    def test_invalid_match_stores_nothing(self):
        changed = points()
        changed[1]["ts_ms"] = T0 + 99999
        with self.assertRaises(match_store.InvalidMatch):
            self.store(point_list=changed)
        self.assertEqual(self.matched_rows(), [])

    def test_raw_session_id_is_kept(self):
        self.raw_row("ride")
        self.store()
        self.assertEqual({row[2] for row in self.matched_rows()}, {"ride"})

    def test_existing_prefixed_raw_session_is_reused(self):
        self.raw_row("r1-ride")
        self.store()
        self.assertEqual({row[2] for row in self.matched_rows()}, {"r1-ride"})

    def test_session_without_rows_gets_the_rider_prefix(self):
        self.store()
        self.assertEqual({row[2] for row in self.matched_rows()}, {"r1-ride"})

    def test_session_of_another_user_is_refused(self):
        self.raw_row("ride", user=2)
        with self.assertRaises(match_store.InvalidMatch):
            self.store()
        self.assertEqual(self.matched_rows(), [])

    def test_atomic_rollback_then_retry(self):
        with psycopg.connect(self.dsn) as conn:
            conn.execute("""ALTER TABLE app.gps_points ADD CONSTRAINT simulate_full_disk
                CHECK((details->>'point_index')::integer<>1)""")
        try:
            with self.assertRaises(psycopg.errors.CheckViolation):
                self.store()
            self.assertEqual(self.matched_rows(), [])
        finally:
            with psycopg.connect(self.dsn) as conn:
                conn.execute("ALTER TABLE app.gps_points DROP CONSTRAINT simulate_full_disk")
        self.store()
        self.assertEqual(len(self.matched_rows()), 3)

    def test_pi_fixture_end_to_end(self):
        """Matches recorded from the former Pi matcher still pass the check and store."""
        fixture = os.environ.get("ARGOS_MATCH_PI_EVENTS")
        if not fixture:
            self.skipTest("requires actual Pi matcher fixture output")
        expected = []
        for event in json.loads(Path(fixture).read_text()):
            if event["status"] != "matched":
                continue
            fix_list = [{"row": o["source_row"], "ts_ms": o["ts_ms"], "latitude": o["latitude"],
                         "longitude": o["longitude"], "session": event["source_session"]}
                        for o in event["observations"]]
            point_list = copy.deepcopy(event["timed_points"])
            for _ in range(2):
                stored = match_store.store(self.dsn, event["rider_id"], fix_list,
                                           event["confidence"], point_list)
                self.assertEqual(stored, event["event_id"])
            expected.extend((event["event_id"], p["point_index"], p["ts_ms"],
                             p["latitude"], p["longitude"])
                            for p in point_list for _ in range(2))
        with psycopg.connect(self.dsn) as conn:
            actual = conn.execute("""SELECT details->>'event_id', (details->>'point_index')::integer,
                    (details->>'ts_ms')::bigint, lat, lon
                FROM app.gps_points WHERE NOT is_raw""").fetchall()
        self.assertGreater(len(expected), 100)
        self.assertEqual(sorted(actual), sorted(expected))


if __name__ == "__main__":
    unittest.main()
