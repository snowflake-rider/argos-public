from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest.mock import Mock, patch

import psycopg
import test_journey_sessions as journey_fixture

from argos_api.app import create_app


TOKEN = "a" * 64
AUTH = {"Authorization": "Bearer " + TOKEN}


class FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 10, 11, 6, 0, tzinfo=timezone.utc).astimezone(tz)


NOW = FrozenDatetime.now(timezone.utc)


class LatestBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.store = Mock()
        self.client = create_app(self.store, TOKEN).test_client()
        self.row = {
            "user_id": 1, "session_id": "sample", "batch_id": 9007199254740993,
            "point_index": 0, "recorded_at": NOW, "received_at": NOW,
            "latitude_deg": 0.0, "longitude_deg": 0.0, "altitude_m": None,
            "speed_kmh": 0.0, "course_deg": None, "satellites_used": 8,
            "fix_quality": 1, "hdop": None,
        }
        self.store.latest.return_value = self.row

    def get(self, query="user_id=1"):
        return self.client.get("/v1/gps/latest?" + query, headers=AUTH)

    def test_required_integer_filter_and_no_extra_parameters(self):
        for query in ("", "user_id=", "user_id=0", "user_id=-1", "user_id=1.0",
                      "user_id=2147483648", "user_id=1&user_id=2", "user_id=1&limit=1",
                      "user_id=1&cursor=x", "user_id=1%20OR%20true", "user_id=" + "9" * 30):
            with self.subTest(query=query):
                self.assertEqual(self.get(query).status_code, 400)
        self.store.latest.assert_not_called()

    def test_unknown_and_empty_users_are_distinct(self):
        self.store.latest.return_value = None
        response = self.get()
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json["error"]["code"], "not_found")
        self.store.latest.return_value = {"user_id": 2, "batch_id": None}
        response = self.get("user_id=2")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {"user_id": 2, "point": None, "has_fix": False,
                                         "age_seconds": None, "stale": True})
        self.store.latest.assert_called_with(2)

    def test_freshness_zero_coordinates_and_large_batch_ids(self):
        with patch("argos_api.app.datetime", FrozenDatetime):
            for age, expected in ((0, False), (9.999, False), (10, True), (3600, True), (-1, True)):
                with self.subTest(age=age):
                    self.row["recorded_at"] = NOW - timedelta(seconds=age)
                    response = self.get()
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json["age_seconds"], age)
                    self.assertEqual(response.json["stale"], expected)
                    self.assertTrue(response.json["has_fix"])
                    self.assertEqual(response.json["point"]["latitude_deg"], 0)
                    self.assertEqual(response.json["point"]["speed_kmh"], 0)
                    self.assertEqual(response.json["point"]["batch_id"], "9007199254740993")
                    self.assertTrue(response.json["point"]["recorded_at"].endswith("Z"))

    def test_missing_time_and_missing_fix_remain_explicit(self):
        self.row.update(recorded_at=None, latitude_deg=None, longitude_deg=None,
                        speed_kmh=None, fix_quality=0)
        response = self.get()
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json["age_seconds"])
        self.assertTrue(response.json["stale"])
        self.assertFalse(response.json["has_fix"])
        self.assertIsNone(response.json["point"]["recorded_at"])
        self.assertIsNone(response.json["point"]["latitude_deg"])

    def test_auth_methods_head_and_cache(self):
        for headers in ({}, {"Authorization": "Bearer wrong"}):
            response = self.client.get("/v1/gps/latest?user_id=1", headers=headers)
            self.assertEqual(response.status_code, 401)
        for method in ("post", "put", "patch", "delete", "options"):
            self.assertEqual(getattr(self.client, method)("/v1/gps/latest?user_id=1", headers=AUTH).status_code, 405)
        self.store.latest.assert_not_called()
        head = self.client.head("/v1/gps/latest?user_id=1", headers=AUTH)
        self.assertEqual(head.status_code, 200)
        self.assertEqual(head.data, b"")
        self.assertEqual(head.headers["Cache-Control"], "no-store")

    def test_pi_filter_needs_the_reader_token_and_only_accepts_one_source(self):
        url = "/v1/gps/latest?user_id=1&source=pi"
        for headers in ({}, {"X-Argos-User-Email": "rider@example.com"},
                        {"Authorization": "Bearer google-token"}):
            self.assertEqual(self.client.get(url, headers=headers).status_code, 401)
        self.assertEqual(self.client.get(url, headers=AUTH).status_code, 403)
        for source in ("", "phone", "pi&source=pi"):
            self.assertEqual(self.get("user_id=1&source=" + source).status_code, 400)
        self.store.latest.assert_not_called()

    def test_database_errors_do_not_expose_connection_details(self):
        self.store.latest.side_effect = psycopg.OperationalError("secret connection details")
        response = self.get()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.headers["Retry-After"], "5")
        self.assertNotIn("secret", response.text)


@unittest.skipUnless(os.getenv("ARGOS_TEST_ADMIN_DSN"), "requires disposable database")
class AssignedPiTests(unittest.TestCase):
    setUp = journey_fixture.JourneyTests.setUp
    cleanup = journey_fixture.JourneyTests.cleanup
    url = "/v1/gps/latest?user_id=2&source=pi"
    reader = {"Authorization": "Bearer " + "t" * 64}
    headers_pi = {**reader, "X-Argos-User-Email": journey_fixture.FakeIdentity().verify("google-two")}

    def test_database_clock_rollback_cannot_hide_a_new_fix_or_no_fix(self):
        with psycopg.connect(self.dsn) as db:
            db.execute("""INSERT INTO app.gps_points
                (source_session_id,user_id,device,is_raw,point_time,received_at,lat,lon,satellites_used,fix_quality)
                VALUES ('wrong-clock',2,'pi2305',true,now()+interval '1 hour',now()+interval '1 hour',1,2,9,1)""")
        only = self.client.get(self.url, headers=self.headers_pi).json
        self.assertEqual(only['point']['source_session_id'], 'wrong-clock')
        self.assertTrue(only['stale'])
        for source, quality in [('after-reset', 1), ('lost', 0)]:
            with psycopg.connect(self.dsn) as db:
                db.execute("""INSERT INTO app.gps_points
                    (source_session_id,user_id,device,is_raw,point_time,lat,lon,satellites_used,fix_quality)
                    VALUES (%s,2,'pi2305',true,%s,37,127,8,%s)""",
                    (source, datetime.now(timezone.utc) if quality else None, quality))
            for url in (self.url, '/v1/gps/latest?user_id=2'):
                result = self.client.get(url, headers=self.headers_pi).json
                self.assertEqual(result['point']['source_session_id'], source)
                self.assertEqual(result['has_fix'], bool(quality))
                self.assertEqual(result['stale'], not quality)

    def test_environment_ignores_receipts_from_before_a_clock_correction(self):
        def latest():
            return self.client.get('/v1/environment/latest', headers=self.headers).json['environment']
        with psycopg.connect(self.dsn) as db:
            db.execute("""INSERT INTO app.environment(device,temperature_c,humidity_pct,received_at)
                          VALUES ('stm32',26,50,now()+interval '1 hour')""")
        self.assertIsNone(latest())
        with psycopg.connect(self.dsn) as db:
            db.execute("INSERT INTO app.environment(device,temperature_c,humidity_pct) VALUES ('stm32',23,50)")
        reading = latest()
        self.assertEqual(reading['temperature_c'], 23)
        self.assertGreaterEqual(reading['age_seconds'], 0)

    def test_current_pi_only_even_when_phone_and_old_device_have_newer_fixes(self):
        empty = self.client.get(self.url, headers=self.headers_pi)
        self.assertEqual(empty.status_code, 200, empty.text)
        self.assertEqual(empty.json["device"], "pi2305")
        self.assertIsNone(empty.json["point"])
        with psycopg.connect(self.dsn) as db:
            db.execute("""INSERT INTO app.gps_points
                (source_session_id,user_id,device,is_raw,point_time,lat,lon,
                 satellites_used,fix_quality,horizontal_accuracy_m,details)
                VALUES ('current',2,'pi2305',true,now()-interval '3 seconds',0,0,9,1,NULL,'{}'),
                       ('retired',2,'pi2304',true,now()-interval '2 seconds',1,1,9,1,NULL,'{}'),
                       ('synthetic',2,'pi2305',true,now()-interval '1 second',2,2,9,1,NULL,'{"synthetic":true}'),
                       ('matched',2,'pi2305',false,now(),3,3,NULL,NULL,NULL,'{}'),
                       ('phone',2,'iphone23',true,now(),4,4,NULL,NULL,3,'{}')""")
        pi = self.client.get(self.url, headers=self.headers_pi)
        self.assertEqual(pi.json["point"]["source_session_id"], "current")
        self.assertEqual(pi.json["device"], "pi2305")
        default = self.client.get("/v1/gps/latest?user_id=2", headers=self.reader)
        self.assertEqual(default.json["point"]["source_session_id"], "phone")
        self.assertNotIn("device", default.json)

    def test_viewer_check_and_position_require_the_same_active_assignment(self):
        self.assertEqual(self.client.head(self.url, headers=self.headers_pi).status_code, 200)
        other = {**self.reader, "X-Argos-User-Email": journey_fixture.FakeIdentity().verify("google-one")}
        self.assertEqual(self.client.get(self.url, headers=other).status_code, 403)
        for active, device in ((False, "pi2305"), (True, "pi2304"), (True, None)):
            with psycopg.connect(self.dsn) as db:
                db.execute("UPDATE app.users SET user_active=%s, userpi=%s WHERE user_id=2", (active, device))
            for method in (self.client.get, self.client.head):
                self.assertEqual(method(self.url, headers=self.headers_pi).status_code, 403)
