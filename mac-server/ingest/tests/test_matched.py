import json
import os
from pathlib import Path
import unittest
import uuid

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from argos_ingest import matched as worker


def event():
    return {
        "schema_version": 2, "type": "gps.bicycle_match", "event_id": "r1:ride:10:12:bike-v2",
        "rider_id": 1, "source_session": "ride", "status": "matched", "synthetic": False,
        "inferred": True, "timestamps_inferred": True, "timestamp_method": "uniform_index_v1",
        "confidence": 0.95, "geometry": {"type": "LineString", "coordinates": [[127, 37], [127.0001, 37]]},
        "observations": [
            {"source_row": 10, "ts_ms": 1700000000000, "latitude": 37, "longitude": 127},
            {"source_row": 12, "ts_ms": 1700000010000, "latitude": 37, "longitude": 127.0001}],
        "timed_points": [
            {"point_index": i, "after_row": 10, "before_row": 12, "ts_ms": 1700000000000 + i * 5000,
             "latitude": 37, "longitude": lon} for i, lon in enumerate([127, 127.00001, 127.0001])],
    }


def encode(data):
    return json.dumps(data).encode()


class DecodeTests(unittest.TestCase):
    def test_preserves_pi_times(self):
        data = event()
        self.assertEqual(worker.decode(encode(data), "argos.rider1.gps.matched"), data)

    def test_rejects_wrong_rider_synthetic_and_legacy(self):
        for field, value in [("rider_id", 2), ("synthetic", True), ("schema_version", 1),
                             ("timestamps_inferred", False), ("timestamp_method", "distance"),
                             ("confidence", float("nan")), ("event_id", "wrong")]:
            with self.subTest(field=field):
                data = event(); data[field] = value
                with self.assertRaises(worker.InvalidMatch):
                    worker.decode(encode(data), "argos.rider1.gps.matched")

    def test_point_validation(self):
        for field, value in [("ts_ms", 1700000099999), ("after_row", 11), ("latitude", float("nan")),
                             ("point_index", True), ("longitude", 181)]:
            data = event(); data["timed_points"][1][field] = value
            with self.subTest(field=field), self.assertRaises(worker.InvalidMatch):
                worker.decode(encode(data), "argos.rider1.gps.matched")

    def test_rejected_match_has_no_points(self):
        data = event(); data.update(status="low_confidence", confidence=0.2, timestamps_inferred=False, timestamp_method="none")
        data.pop("timed_points"); data.pop("geometry")
        self.assertEqual(worker.decode(encode(data), "argos.rider1.gps.matched"), data)
        data["timed_points"] = event()["timed_points"]
        with self.assertRaises(worker.InvalidMatch):
            worker.decode(encode(data), "argos.rider1.gps.matched")

    def test_equal_rounded_times_use_point_index(self):
        data = event(); data["observations"][1]["ts_ms"] = data["observations"][0]["ts_ms"] + 1
        data["timed_points"][1]["ts_ms"] = data["timed_points"][2]["ts_ms"] = data["observations"][1]["ts_ms"]
        self.assertEqual(len(worker.decode(encode(data), "argos.rider1.gps.matched")["timed_points"]), 3)

    def test_test_subject_only(self):
        data = event(); data["synthetic"] = True
        worker.decode(encode(data), "argos.rider1.gps.match.test", allow_synthetic=True)
        with self.assertRaises(worker.InvalidMatch):
            worker.decode(encode(data), "argos.rider1.gps.matched", allow_synthetic=True)


@unittest.skipUnless(os.environ.get("ARGOS_MATCH_TEST_POSTGRES") == "1", "requires disposable PostgreSQL database")
class PostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.database = "argos_matched_test_" + uuid.uuid4().hex[:12]
        cls.admin_dsn = make_conninfo(dbname="argos", user=os.environ["POSTGRES_USER"], password=os.environ["POSTGRES_PASSWORD"])
        cls.dsn = make_conninfo(cls.admin_dsn, dbname=cls.database)
        with psycopg.connect(cls.admin_dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(cls.database)))
        try:
            with psycopg.connect(cls.dsn, autocommit=True) as conn:
                schema = Path(os.environ["ARGOS_MATCH_SCHEMA"]).read_text()
                conn.execute(schema)
        except BaseException:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(cls.admin_dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(cls.database)))

    def setUp(self):
        with psycopg.connect(self.dsn) as conn:
            conn.execute("DELETE FROM app.gps_points")

    def test_exact_storage_repeats_and_reader(self):
        payload=encode(event())
        for _ in range(2):
            self.assertEqual(worker.ingest(self.dsn,payload,"argos.rider1.gps.matched")['points'],3)
        with psycopg.connect(self.dsn) as conn:
            rows=conn.execute("SELECT ts_ms,latitude_deg,longitude_deg,inferred,timestamps_inferred,timestamp_method,ST_X(location),ST_Y(location) FROM app.matched_gps_points ORDER BY received_at,point_index").fetchall()
            self.assertEqual(len(rows),6)
            self.assertEqual(rows[1],(1700000005000,37,127.00001,True,True,'uniform_index_v1',127.00001,37))
            self.assertEqual(conn.execute("SELECT count(DISTINCT point_id) FROM app.gps_points").fetchone()[0],6)
            self.assertTrue(conn.execute("SELECT bool_and(altitude_m IS NULL AND ground_speed_kmh IS NULL AND fix_quality IS NULL) FROM app.gps_points").fetchone()[0])
            conn.execute("SET LOCAL ROLE argos_viewer")
            self.assertEqual(conn.execute("SELECT count(*) FROM app.matched_gps_points").fetchone()[0],6)
        changed=event(); changed['timed_points'][1]['longitude']=127.00002
        self.assertEqual(worker.ingest(self.dsn,encode(changed),'argos.rider1.gps.matched')['points'],3)

    def test_no_coordinate_result_is_logged_without_fake_points(self):
        data=event(); data.update(status='low_confidence',confidence=0.2,timestamps_inferred=False,timestamp_method='none')
        data.pop('timed_points'); data.pop('geometry')
        with self.assertLogs(worker.log,level='INFO') as logs:
            result=worker.ingest(self.dsn,encode(data),'argos.rider1.gps.matched')
        self.assertEqual(result['points'],0)
        self.assertIn('low_confidence',' '.join(logs.output))
        with psycopg.connect(self.dsn) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM app.gps_points').fetchone()[0],0)

    def test_existing_prefixed_raw_session_is_reused(self):
        with psycopg.connect(self.dsn) as conn:
            conn.execute("INSERT INTO app.gps_points(user_id,source_session_id,is_raw,satellites_used,fix_quality) VALUES (1,'r1-ride',true,0,0)")
        worker.ingest(self.dsn,encode(event()),'argos.rider1.gps.matched')
        with psycopg.connect(self.dsn) as conn:
            self.assertEqual(conn.execute('SELECT DISTINCT source_session_id FROM app.gps_points').fetchall(),[('r1-ride',)])

    def test_atomic_rollback_then_retry(self):
        with psycopg.connect(self.dsn) as conn:
            conn.execute("ALTER TABLE app.gps_points ADD CONSTRAINT simulate_full_disk CHECK((details->>'point_index')::integer<>1)")
        try:
            with self.assertRaises(psycopg.errors.CheckViolation):
                worker.ingest(self.dsn, encode(event()), "argos.rider1.gps.matched")
            with psycopg.connect(self.dsn) as conn:
                self.assertEqual(conn.execute("SELECT count(*) FROM app.gps_points").fetchone()[0], 0)
                self.assertEqual(conn.execute("SELECT count(*) FROM app.gps_points").fetchone()[0], 0)
        finally:
            with psycopg.connect(self.dsn) as conn:
                conn.execute("ALTER TABLE app.gps_points DROP CONSTRAINT simulate_full_disk")
        self.assertEqual(worker.ingest(self.dsn, encode(event()), "argos.rider1.gps.matched")["points"],3)

    def test_pi_fixture_end_to_end(self):
        fixture = os.environ.get("ARGOS_MATCH_PI_EVENTS")
        if not fixture:
            self.skipTest("requires actual Pi matcher fixture output")
        events = json.loads(Path(fixture).read_text())
        expected = []
        for data in events:
            payload = encode(data)
            worker.ingest(self.dsn, payload, "argos.rider1.gps.match.test", allow_synthetic=True)
            worker.ingest(self.dsn, payload, "argos.rider1.gps.match.test", allow_synthetic=True)
            expected.extend((data["event_id"], p["point_index"], p["ts_ms"], p["latitude"], p["longitude"])
                            for p in data.get("timed_points", []) for _ in range(2))
        with psycopg.connect(self.dsn) as conn:
            actual = conn.execute("SELECT event_id,point_index,ts_ms,latitude_deg,longitude_deg FROM app.matched_gps_points").fetchall()
        self.assertGreater(len(expected), 100)
        self.assertEqual(sorted(actual), sorted(expected))


if __name__ == "__main__":
    unittest.main()
