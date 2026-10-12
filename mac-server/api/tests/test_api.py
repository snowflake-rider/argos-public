import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest
from unittest.mock import Mock
import uuid

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb
from psycopg.conninfo import make_conninfo

from argos_api.app import create_app, encode_cursor
from argos_api.store import Store

TOKEN = "a" * 64
AUTH = {"Authorization": "Bearer " + TOKEN}


class BoundaryTests(unittest.TestCase):
    def setUp(self):
        self.store = Mock()
        self.client = create_app(self.store, TOKEN).test_client()

    def test_authentication_and_read_only_http(self):
        for path in ("/v1/users", "/v1/gps/sessions", "/v1/gps/points", "/v1/gps/latest?user_id=1", "/missing"):
            for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer é"}):
                self.assertEqual(self.client.get(path, headers=headers).status_code, 401)
        for method in ("post", "put", "patch", "delete", "options"):
            self.assertEqual(getattr(self.client, method)("/v1/users", headers=AUTH).status_code, 405)
        self.store.users.assert_not_called()
        self.assertEqual(self.client.get("/health").json, {"status": "ok"})

    def test_environment_requires_google_rider_and_is_read_only(self):
        identity = Mock()
        identity.verify.return_value = "rider@example.com"
        self.store.rider_for_email.return_value = {"user_id": 1, "userpi": "pi0805"}
        reading = {"device": "stm32", "temperature_c": 25.3, "humidity_pct": 41, "light_pct": None,
                   "received_at_ms": 1791737600000, "age_seconds": 4.2}
        self.store.environment.return_value = reading
        client = create_app(self.store, TOKEN, identity).test_client()
        google = {"Authorization": "Bearer google-token"}
        self.assertEqual(client.get("/v1/environment/latest", headers=google).json, {"environment": reading})
        self.store.environment.return_value = None
        self.assertEqual(client.get("/v1/environment/latest", headers=google).json, {"environment": None})
        self.assertEqual(client.get("/v1/environment/latest?device=x", headers=google).status_code, 400)
        self.assertEqual(client.post("/v1/environment/latest", headers=google, json={}).status_code, 405)
        self.store.rider_for_email.return_value = None
        self.assertEqual(client.get("/v1/environment/latest", headers=google).status_code, 403)
        # The shared reader token is not an iOS identity.
        self.assertEqual(self.client.get("/v1/environment/latest", headers=AUTH).status_code, 503)

    def test_phone_points_are_validated_before_storage(self):
        identity = Mock()
        identity.verify.return_value = "rider@example.com"
        self.store.rider_for_email.return_value = {"user_id": 1, "userpi": "pi0805"}
        client = create_app(self.store, TOKEN, identity).test_client()
        google = {"Authorization": "Bearer google-token"}
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        session = str(uuid.uuid4())
        good = {"t_ms": now_ms, "lat": 37.5, "lon": 126.9, "accuracy_m": 5}
        def post(points, session_id=session, **extra):
            return client.post("/v1/session/points", headers=google,
                               json={"session_id": session_id, "points": points, **extra})
        for points in ([], [good] * 201, "x", [{}], [{**good, "lat": 91}], [{**good, "lon": "126.9"}],
                       [{**good, "accuracy_m": -1}], [{k: v for k, v in good.items() if k != "accuracy_m"}],
                       [{**good, "t_ms": now_ms + 600000}], [{**good, "t_ms": now_ms - 8 * 86400000}],
                       [{**good, "t_ms": 1.5}], [{**good, "speed_mps": -1}], [{**good, "course_deg": 361}],
                       [{**good, "lat": float("nan")}], [{**good, "extra": 1}]):
            self.assertEqual(post(points).status_code, 400, points)
        self.assertEqual(post([good], session_id="not-a-uuid").status_code, 400)
        self.assertEqual(post([good], other=1).status_code, 400)
        self.assertEqual(client.get("/v1/session/points", headers=google).status_code, 405)
        self.assertEqual(self.client.post("/v1/session/points", headers=AUTH, json={}).status_code, 503)
        # 200 points with every field fit the per-route body limit.
        full = {**good, "altitude_m": 12.5, "speed_mps": 6.25, "course_deg": 271.5, "lat": 37.123456, "lon": 126.123456}
        self.assertNotEqual(post([full] * 200).status_code, 413)

    def test_query_validation(self):
        for query in ("limit=0", "limit=501", "limit=-1", "limit=1.5", "limit=1&limit=2",
                      "surprise=1", "cursor=", "cursor=!", "limit=" + "9" * 30):
            self.assertEqual(self.client.get("/v1/users?" + query, headers=AUTH).status_code, 400, query)
        for params in ({}, {"session_id": ""}, {"session_id": "\0"}, {"session_id": "é" * 257}):
            self.assertEqual(self.client.get("/v1/gps/points", query_string=params, headers=AUTH).status_code, 400)
        for value in ([], ["1"], [True, "0"], ["1", "-1"], ["9223372036854775808", "0"]):
            cursor = encode_cursor(["points", "s"], value)
            self.assertEqual(self.client.get("/v1/gps/points", query_string={"session_id": "s", "cursor": cursor}, headers=AUTH).status_code, 400)
        self.store.points.assert_not_called()
        cursor = encode_cursor(["sessions", None], "\ud800")
        self.assertEqual(self.client.get("/v1/gps/sessions", query_string={"cursor": cursor}, headers=AUTH).status_code, 400)

    def test_errors_and_cache(self):
        self.store.users.side_effect = psycopg.OperationalError("secret connection details")
        response = self.client.get("/v1/users", headers=AUTH)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("secret", response.text)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.headers["Retry-After"], "5")
        self.assertNotIn("Access-Control-Allow-Origin", response.headers)
        self.assertEqual(self.client.get("/missing", headers=AUTH).json["error"]["code"], "not_found")

    def test_startup_requires_token(self):
        for token in (None, "", "short", "é" * 64, "a " * 32):
            with self.assertRaises(ValueError):
                create_app(self.store, token)


@unittest.skipUnless(os.getenv("ARGOS_TEST_ADMIN_DSN"), "set ARGOS_TEST_ADMIN_DSN to enable disposable database tests")
class DatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.name = "argos_api_test_" + uuid.uuid4().hex
        cls.admin = psycopg.connect(os.environ["ARGOS_TEST_ADMIN_DSN"], autocommit=True)
        cls.admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(cls.name)))
        cls.addClassCleanup(cls.cleanup_database)
        cls.dsn = make_conninfo(os.environ["ARGOS_TEST_ADMIN_DSN"], dbname=cls.name)
        root = Path(__file__).resolve().parents[2] / "postgres/sql"
        with psycopg.connect(cls.dsn, autocommit=True) as conn:
            conn.execute((root / "schema.sql").read_text())
            conn.execute("BEGIN")
            conn.execute("UPDATE app.users SET userpi=CASE user_id WHEN 1 THEN 'pi0805' ELSE 'pi2304' END")
            conn.execute("INSERT INTO app.sessions(session_id,user_id,device,started_at,stopped_at) VALUES ('a/서울?x',1,'pi0805','2026-01-01','2027-01-01'),('b',2,'pi2304','2026-01-01','2027-01-01'),('empty',1,'pi0805','2027-01-01','2028-01-01')")
            conn.execute("""INSERT INTO app.gps_points(user_id,source_session_id,point_time,is_raw,lat,lon,satellites_used,fix_quality,ground_speed_kmh,details)
                         VALUES (1,'a/서울?x','2026-10-08 12:00:59.123456+00',true,37.5,127,8,1,0,'{"utc":[2026,10,8,12,0,59.123456]}'),
                                (1,'a/서울?x',NULL,true,NULL,NULL,0,0,NULL,'{}'),
                                (1,'a/서울?x','2026-10-08 12:01:00.5+00',true,0,0,4,1,0,'{"utc":[2026,10,8,12,0,60.5]}'),
                                (2,'b',NULL,true,1,2,3,1,4,'{}')""")
            conn.execute("COMMIT")
        cls.store = Store(cls.dsn)
        cls.addClassCleanup(cls.store.close)
        cls.client = create_app(cls.store, TOKEN).test_client()

    @classmethod
    def cleanup_database(cls):
        cls.admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(cls.name)))
        cls.admin.close()

    def get(self, path, **params):
        response = self.client.get(path, query_string=params, headers=AUTH)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json

    def test_health_users_sessions(self):
        self.assertEqual(self.get("/health"), {"status": "ok"})
        users = self.get("/v1/users", limit=1)
        self.assertTrue(users["more"])
        self.assertEqual(users["users"][0]["user_id"], 1)
        self.assertEqual(self.get("/v1/users", cursor=users["next_cursor"])["users"][0]["user_id"], 2)
        sessions = self.get("/v1/gps/sessions", user_id=1, limit=1)
        self.assertEqual(sessions["sessions"][0]["session_id"], "a/서울?x")
        self.assertTrue(sessions["sessions"][0]["first_received_at"].endswith("Z"))
        self.assertEqual(self.get("/v1/gps/sessions", user_id=1, cursor=sessions["next_cursor"])["sessions"][0]["session_id"], "empty")
        self.assertEqual(self.client.get("/v1/gps/sessions", query_string={"user_id": 2, "cursor": sessions["next_cursor"]}, headers=AUTH).status_code, 400)

    def test_points_pagination_nulls_and_precision(self):
        result = self.get("/v1/gps/points", session_id="a/서울?x", limit=2)
        self.assertTrue(result["more"])
        first, missing = result["points"]
        self.assertEqual(first["batch_id"], "1")
        self.assertEqual(first["utc_second"], 59.123456)
        self.assertEqual(first["speed_kmh"], 0)
        self.assertIsNone(missing["latitude_deg"])
        self.assertIsNone(missing["utc_second"])
        self.assertIsNone(missing["speed_kmh"])
        last = self.get("/v1/gps/points", session_id="a/서울?x", cursor=result["next_cursor"])
        self.assertEqual(len(last["points"]), 1)
        self.assertEqual(last["points"][0]["utc_second"], 60.5)
        self.assertFalse(last["more"])
        tail = self.get("/v1/gps/points", session_id="a/서울?x", cursor=last["next_cursor"])
        self.assertEqual(tail["points"], [])
        self.assertEqual(tail["next_cursor"], last["next_cursor"])
        self.assertEqual(self.get("/v1/gps/points", session_id="empty")["points"], [])
        self.assertEqual(self.client.get("/v1/gps/points", query_string={"session_id": "b", "cursor": last["next_cursor"]}, headers=AUTH).status_code, 400)

    def test_missing_session_and_sql_injection(self):
        for session in ("missing", "' OR true --"):
            self.assertEqual(self.client.get("/v1/gps/points", query_string={"session_id": session}, headers=AUTH).status_code, 404)

    def test_new_batch_after_cursor(self):
        initial = self.get("/v1/gps/points", session_id="b")
        with psycopg.connect(self.dsn) as conn:
            batch = conn.execute("""INSERT INTO app.gps_points(user_id,source_session_id,is_raw,satellites_used,fix_quality)
                                  VALUES (2,'b',true,0,0) RETURNING point_id""").fetchone()[0]
        result = self.get("/v1/gps/points", session_id="b", cursor=initial["next_cursor"])
        self.assertEqual([p["batch_id"] for p in result["points"]], [str(batch)])

    def test_store_transactions_are_read_only(self):
        with self.assertRaises(psycopg.errors.ReadOnlySqlTransaction):
            with self.store.connection() as conn:
                conn.execute("DELETE FROM app.users WHERE false")
        self.get("/health")  # Failed transactions don't poison the next request.

    @staticmethod
    def latest_batch(conn, session, received_at, points):
        for recorded_at,latitude,longitude in points:
            utc=((recorded_at.year,recorded_at.month,recorded_at.day,recorded_at.hour,recorded_at.minute,
                  recorded_at.second+recorded_at.microsecond/1e6) if recorded_at else (None,)*6)
            ident=conn.execute("""INSERT INTO app.gps_points
                (user_id,source_session_id,point_time,received_at,is_raw,lat,lon,satellites_used,fix_quality,ground_speed_kmh,details)
                VALUES (%s,%s,%s,%s,true,%s,%s,8,1,0,%s) RETURNING point_id""",
                ({'latest-a':101,'latest-z':101,'latest-other':102,'latest-no-fix':103}[session],session,recorded_at,received_at,latitude,longitude,Jsonb({'utc':utc}))).fetchone()[0]
        return str(ident)

    def test_latest_across_sessions_users_and_out_of_order_uploads(self):
        now = datetime(2026, 10, 10, 0, 0, tzinfo=timezone.utc)
        with psycopg.connect(self.dsn) as conn:
            conn.execute("INSERT INTO app.users(user_id,username) VALUES (101,'test'),(102,'other')")
            self.latest_batch(conn, 'latest-a', now, [(now, 37, 127)])
            # Higher batch/receipt time must not let an older measurement win.
            self.latest_batch(conn, 'latest-z', now + timedelta(seconds=100),
                              [(now - timedelta(seconds=10), 38, 128)])
            expected = self.latest_batch(conn, 'latest-a', now, [(now, 1, 2), (now, 0, 0)])
            other = self.latest_batch(conn, 'latest-other', now + timedelta(days=1),
                                      [(now + timedelta(days=1), 10, 20)])
        result = self.get('/v1/gps/latest', user_id=101)
        self.assertEqual(result['point']['source_session_id'], 'latest-a')
        self.assertEqual(result['point']['batch_id'], expected)
        self.assertEqual(result['point']['point_index'], 0)
        self.assertEqual(result['point']['latitude_deg'], 0)
        self.assertEqual(result['point']['speed_kmh'], 0)
        self.assertEqual(result['point']['recorded_at'], '2026-10-10T00:00:00Z')
        self.assertTrue(result['has_fix'])
        self.assertEqual(self.get('/v1/gps/latest', user_id=102)['point']['batch_id'], other)

    def test_latest_missing_time_fix_and_data(self):
        now = datetime(2026, 10, 10, 0, 0, tzinfo=timezone.utc)
        with psycopg.connect(self.dsn) as conn:
            conn.execute("INSERT INTO app.users(user_id,username) VALUES (103,'test'),(104,'empty')")
            self.latest_batch(conn, 'latest-no-fix', now, [(now, 37, 127)])
            expected = self.latest_batch(conn, 'latest-no-fix', now + timedelta(seconds=1),
                                         [(None, None, None)])
        result = self.get('/v1/gps/latest', user_id=103)
        self.assertEqual(result['point']['batch_id'], expected)
        self.assertIsNone(result['point']['recorded_at'])
        self.assertIsNone(result['age_seconds'])
        self.assertFalse(result['has_fix'])
        self.assertTrue(result['stale'])
        empty = self.get('/v1/gps/latest', user_id=104)
        self.assertIsNone(empty['point'])
        self.assertFalse(empty['has_fix'])
        self.assertTrue(empty['stale'])
        self.assertEqual(self.client.get('/v1/gps/latest?user_id=2147483647', headers=AUTH).status_code, 404)


if __name__ == "__main__":
    unittest.main()
