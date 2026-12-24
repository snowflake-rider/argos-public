import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
import uuid

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb
from psycopg.conninfo import make_conninfo

from argos_api import devices
from argos_api.app import InvalidRequest, RIDER_PATHS, canonical_uuid, create_app
from argos_api.google_auth import InvalidIdentity
from argos_api.sessions import PhoneReceipt
from argos_api.store import Store

TOKEN = "a" * 64
AUTH = {"Authorization": "Bearer " + TOKEN}


def raise_invalid():
    raise InvalidIdentity()


class _Yield:
    """A context manager that yields one prepared object."""
    def __init__(self, value):
        self.value = value

    def __enter__(self):
        return self.value

    def __exit__(self, *exc):
        return False


class BoundaryTests(unittest.TestCase):
    def setUp(self):
        self.store = Mock()
        self.client = create_app(self.store, TOKEN).test_client()

    def test_authentication_and_read_only_http(self):
        for path in ("/v1/gps/latest?user_id=1", "/v1/users", "/missing"):
            for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer é"}):
                response = self.client.get(path, headers=headers)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")
                self.assertEqual(response.json, {"error": {"code": "unauthorized",
                                                           "message": "valid bearer token required"}})
        for method in ("post", "put", "patch", "delete", "options"):
            response = getattr(self.client, method)("/v1/gps/latest?user_id=1", headers=AUTH)
            self.assertEqual(response.status_code, 405)
            self.assertEqual(response.json["error"], {"code": "method_not_allowed",
                                                      "message": "This endpoint is read-only."})
        self.store.latest.assert_not_called()
        self.assertEqual(self.client.get("/health").json, {"status": "ok"})

    def test_removed_legacy_endpoints_are_gone(self):
        for path in ("/v1/users", "/v1/gps/sessions", "/v1/gps/points?session_id=s"):
            response = self.client.get(path, headers=AUTH)
            self.assertEqual(response.status_code, 404, path)
            self.assertEqual(response.json["error"]["code"], "not_found")
        self.assertEqual(self.store.method_calls, [])

    def test_routes_are_exactly_the_documented_ones(self):
        app = create_app(self.store, TOKEN)
        routes = {(rule.rule, method) for rule in app.url_map.iter_rules() if rule.endpoint != "static"
                  for method in rule.methods - {"HEAD", "OPTIONS"}}
        spec = json.loads((Path(__file__).resolve().parents[1] / 'openapi.json').read_text())
        documented = set()
        for path, operations in spec['paths'].items():
            for method, operation in operations.items():
                if method in ('parameters', 'head'):
                    continue
                documented.add((path.replace('{session_id}', '<session_id>'), method.upper()))
                security = operation.get('security', spec['security'])
                if path == '/health':
                    expected = []
                elif path == '/v1/ride':
                    expected = [{'webRideToken': []}]
                elif path in RIDER_PATHS or path.startswith('/v1/history/'):
                    expected = [{'googleIDToken': []}]
                else:
                    expected = [{'bearerAuth': []}]
                self.assertEqual(security, expected, (path, method))
        self.assertEqual(routes, documented)
        # Catch additional routes even if the documentation changes at the same time.
        paths = {rule for rule, _ in routes}
        self.assertLessEqual(set(RIDER_PATHS), paths)
        self.assertEqual(paths - set(RIDER_PATHS),
                         {"/health", "/v1/gps/latest", "/v1/history/<session_id>/points",
                          "/v1/history/points", "/v1/route",
                          "/v1/ride", "/v1/sensors"})

    def test_bicycle_route_only_uses_the_reader_and_does_not_leak_engine_errors(self):
        from argos_api import routing
        with patch.object(routing, 'bicycle_route') as route:
            for headers in ({}, {'Authorization': 'Bearer google-token'}):
                self.assertEqual(self.client.get('/v1/route', headers=headers).status_code, 401)
            self.assertEqual(self.client.post('/v1/route', headers=AUTH).status_code, 405)
            route.assert_not_called()
            for exc, status in ((routing.InvalidCoordinates, 400), (routing.NoRoute, 422),
                                (routing.RoutingUnavailable, 503)):
                route.side_effect = exc('private engine detail')
                response = self.client.get('/v1/route', headers=AUTH)
                self.assertEqual(response.status_code, status, response.text)
                self.assertNotIn('private engine detail', response.text)
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
            route.side_effect = None
            route.return_value = {'profile': 'bicycle', 'source': 'mac-osrm'}
            self.assertEqual(self.client.get('/v1/route', headers=AUTH).json, route.return_value)
        self.assertEqual(self.store.method_calls, [])

    def test_each_path_accepts_only_its_own_credential(self):
        identity = Mock()
        identity.verify.side_effect = lambda value: {"google-token": "rider@example.com"}.get(value) or raise_invalid()
        self.store.rider_for_email.return_value = {"user_id": 1, "userpi": "pi0805"}
        self.store.environment.return_value = None
        self.store.latest.return_value = {"user_id": 1, "batch_id": None}
        client = create_app(self.store, TOKEN, identity).test_client()
        google = {"Authorization": "Bearer google-token"}
        rider_paths = ("/v1/session", "/v1/session/points", "/v1/session/narration", "/v1/commentary", "/v1/team", "/v1/environment/latest",
                       "/v1/history", "/v1/history/x/points", "/v1/history/unknown/deeper/path",
                       "/v1/session/sensors")
        for path in rider_paths:
            for headers in ({}, AUTH, {"Authorization": "google-token"}):
                response = client.get(path, headers=headers)
                self.assertEqual(response.status_code, 401, path)
                self.assertEqual(response.json["error"]["message"], "Sign in to Argos with Google again.")
                self.assertNotIn("WWW-Authenticate", response.headers)
            # Unsupported methods are refused after sign-in, never before it.
            self.assertEqual(client.delete(path).status_code, 401, path)
            refused = client.delete(path, headers=google)
            self.assertEqual((refused.status_code, refused.json["error"]["message"]), (405, "Use GET or POST."), path)
        for path in ("/v1/environment/latest", "/v1/history", "/v1/history/x/points"):
            refused = client.post(path, headers=google, json={})
            self.assertEqual((refused.status_code, refused.json["error"]["message"]), (405, "Use GET or POST."), path)
        # A Google token is not the shared token, and the reverse.
        self.assertEqual(client.get("/v1/gps/latest?user_id=1", headers=google).status_code, 401)
        self.assertEqual(client.get("/v1/gps/latest?user_id=1", headers=AUTH).status_code, 200)
        self.assertEqual(client.get("/v1/environment/latest", headers=google).status_code, 200)
        # A rider whose Pi is not the one assigned to that rider number is refused.
        self.store.rider_for_email.return_value = {"user_id": 1, "userpi": "pi2304"}
        self.assertEqual(client.get("/v1/session", headers=google).status_code, 403)
        # Without Google sign-in configured the rider paths answer 503, /health still 200.
        for path in rider_paths:
            self.assertEqual(self.client.get(path, headers=google).status_code, 503, path)
        self.assertEqual(self.client.get("/health").status_code, 200)

    def test_one_uuid_rule_for_session_commands_and_phone_points(self):
        value = str(uuid.uuid4())
        self.assertEqual(canonical_uuid(value), value)
        for invalid in (value.upper(), value.replace("-", ""), "{" + value + "}", "urn:uuid:" + value,
                        "", "not-a-uuid", None, 1, uuid.UUID(value), [value]):
            with self.assertRaises(InvalidRequest, msg=repr(invalid)) as caught:
                canonical_uuid(invalid)
            self.assertEqual(str(caught.exception), "A canonical UUID is required.")
        identity = Mock()
        identity.verify.return_value = "rider@example.com"
        self.store.rider_for_email.return_value = {"user_id": 1, "userpi": "pi0805"}
        client = create_app(self.store, TOKEN, identity).test_client()
        google = {"Authorization": "Bearer google-token"}
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        point = {"t_ms": now_ms, "lat": 37.5, "lon": 126.9, "accuracy_m": 5}
        for body, path in (({"action": "start", "request_id": value.upper()}, "/v1/session"),
                           ({"action": "pause", "session_id": value.upper(), "revision": 0}, "/v1/session"),
                           ({"session_id": value.upper(), "points": [point]}, "/v1/session/points")):
            response = client.post(path, headers=google, json=body)
            self.assertEqual(response.status_code, 400, body)
            self.assertEqual(response.json["error"]["message"], "A canonical UUID is required.")

    def test_rider_devices_are_defined_once(self):
        self.assertEqual(devices.PI_BY_RIDER, {1: "pi0805", 2: "pi2305"})
        self.assertEqual(devices.PHONE_DEVICE_BY_PI,
                         {"pi0805": "iphone08", "pi2304": "iphone23", "pi2305": "iphone23"})
        self.assertLessEqual(set(devices.PI_BY_RIDER.values()), set(devices.PHONE_DEVICE_BY_PI))

    def test_current_rider_two_assignment_is_required_for_sign_in(self):
        identity = Mock()
        identity.verify.return_value = "rider@example.com"
        self.store.environment.return_value = None
        client = create_app(self.store, TOKEN, identity).test_client()
        google = {"Authorization": "Bearer google-token"}
        for device, status in (("pi2305", 200), ("pi2304", 403), ("pi0805", 403)):
            self.store.rider_for_email.return_value = {"user_id": 2, "userpi": device}
            self.assertEqual(client.get("/v1/environment/latest", headers=google).status_code, status)
        self.store.rider_for_email.return_value = {"user_id": 3, "userpi": None}
        self.assertEqual(client.get("/v1/environment/latest", headers=google).status_code, 403)

    def test_health_probes_only_base_tables(self):
        conn = Mock()
        real = Store.__new__(Store)
        real.connection = lambda **_: _Yield(conn)
        real.health()
        statements = " ".join(call.args[0] for call in conn.execute.call_args_list)
        for table in ("app.users", "app.sessions", "app.gps_points", "app.environment"):
            self.assertIn(table, statements)
        for view in ("app.location", "app.matched_gps_points", "app.rides"):
            self.assertNotIn(view, statements)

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

    def test_newest_stored_phone_point_is_announced_to_subscribers(self):
        from argos_api.phone_feed import message
        identity, feed = Mock(), Mock()
        identity.verify.return_value = "rider@example.com"
        self.store.rider_for_email.return_value = {"user_id": 2, "userpi": "pi2305"}
        client = create_app(self.store, TOKEN, identity, feed).test_client()
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        points = [{"t_ms": now_ms - offset, "lat": 37.5, "lon": 126.9 + offset / 1e6, "accuracy_m": 5,
                   "speed_mps": 5} for offset in (2000, 0, 1000)]
        with patch("argos_api.app.Sessions.add_phone_points", return_value=PhoneReceipt(3)):
            self.assertEqual(client.post("/v1/session/points", headers={"Authorization": "Bearer google-token"},
                                         json={"points": points}).json, {"stored": 3})
        (user_id, session_id, row), _ = feed.publish.call_args
        self.assertEqual((user_id, session_id, row[2]), (2, None, 126.9))
        subject, body = message(user_id, session_id, row)
        self.assertEqual(subject, "argos.rider2.phone.gps")
        self.assertEqual(json.loads(body), {
            "user_id": 2, "session_id": None, "recorded_at": row[0].isoformat().replace("+00:00", "Z"),
            "latitude_deg": 37.5, "longitude_deg": 126.9, "altitude_m": None, "speed_kmh": 18.0,
            "course_deg": None, "horizontal_accuracy_m": 5.0})
        # A ride that is not the rider's stores and announces nothing.
        feed.reset_mock()
        with patch("argos_api.app.Sessions.add_phone_points", return_value=None):
            self.assertEqual(client.post("/v1/session/points", headers={"Authorization": "Bearer google-token"},
                                         json={"points": points}).status_code, 404)
        feed.publish.assert_not_called()

    def test_phone_feed_uses_the_last_fix_at_a_tied_time_and_skips_clock_outliers(self):
        identity, feed = Mock(), Mock()
        identity.verify.return_value = "rider@example.com"
        self.store.rider_for_email.return_value = {"user_id": 2, "userpi": "pi2305"}
        client = create_app(self.store, TOKEN, identity, feed).test_client()
        now = int(datetime.now(timezone.utc).timestamp() * 1000)
        points = [dict(t_ms=now + delta, lat=lat, lon=126, accuracy_m=4)
                  for lat, delta in ((37, -1000), (38, -1000), (39, 60000))]
        with patch("argos_api.app.Sessions.add_phone_points", return_value=PhoneReceipt(3)):
            response = client.post("/v1/session/points", headers={"Authorization": "Bearer google-token"},
                                   json={"points": points})
        self.assertEqual(response.json, {"stored": 3})
        self.assertEqual(feed.publish.call_args.args[2][1], 38)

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
                       [{**good, "lat": float("nan")}], [{**good, "lat": 10**400}], [{**good, "extra": 1}]):
            self.assertEqual(post(points).status_code, 400, points)
        self.assertEqual(post([good], session_id="not-a-uuid").status_code, 400)
        self.assertEqual(post([good], other=1).status_code, 400)
        self.assertEqual(client.get("/v1/session/points", headers=google).status_code, 405)
        self.assertEqual(self.client.post("/v1/session/points", headers=AUTH, json={}).status_code, 503)
        # 200 points with every field fit the per-route body limit.
        full = {**good, "altitude_m": 12.5, "speed_mps": 6.25, "course_deg": 271.5, "lat": 37.123456, "lon": 126.123456}
        with patch("argos_api.app.Sessions.add_phone_points", return_value=PhoneReceipt(200)) as write:
            response = post([full] * 200)
        self.assertEqual((response.status_code, response.json), (200, {"stored": 200}))
        self.assertEqual(len(write.call_args.args[2]), 200)

    def test_query_validation(self):
        for query in ("user_id=1&limit=1", "user_id=1&user_id=2", "surprise=1", "user_id=x", ""):
            self.assertEqual(self.client.get("/v1/gps/latest?" + query, headers=AUTH).status_code, 400, query)
        self.store.latest.assert_not_called()
        self.assertEqual(self.client.get("/health?x=1").status_code, 400)

    def test_errors_and_cache(self):
        self.store.latest.side_effect = psycopg.OperationalError("secret connection details")
        response = self.client.get("/v1/gps/latest?user_id=1", headers=AUTH)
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

    def test_health_and_schema_views(self):
        self.assertEqual(self.get("/health"), {"status": "ok"})
        with psycopg.connect(self.dsn) as conn:
            views = conn.execute("SELECT viewname FROM pg_views WHERE schemaname='app'").fetchall()
        self.assertCountEqual(views, [("rides",), ("ride_paths",)])

    def test_latest_is_the_raw_point_with_stable_field_names(self):
        result = self.get("/v1/gps/latest", user_id=2)
        self.assertEqual(list(result), ["user_id", "point", "has_fix", "age_seconds", "stale"])
        self.assertEqual(list(result["point"]), [
            "session_id", "source_session_id", "batch_id", "point_index", "recorded_at", "received_at",
            "latitude_deg", "longitude_deg", "altitude_m", "speed_kmh", "course_deg",
            "satellites_used", "fix_quality", "hdop"])
        with psycopg.connect(self.dsn) as conn:
            point_id = conn.execute("SELECT point_id FROM app.gps_points WHERE user_id=2 AND is_raw").fetchone()[0]
            # A newer map-matched row never becomes the latest position.
            conn.execute("""INSERT INTO app.gps_points(user_id,source_session_id,point_time,is_raw,lat,lon)
                            VALUES (2,'b',now(),false,5,6)""")
        again = self.get("/v1/gps/latest", user_id=2)["point"]
        self.assertEqual(again, result["point"])
        self.assertEqual((again["batch_id"], again["point_index"]), (str(point_id), 0))
        self.assertEqual((again["latitude_deg"], again["longitude_deg"], again["speed_kmh"]), (1, 2, 4))
        self.assertIsNone(again["recorded_at"])
        self.assertTrue(again["received_at"].endswith("Z"))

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

    def test_latest_preserves_coordinates_but_respects_a_receiver_reporting_no_fix(self):
        with psycopg.connect(self.dsn) as conn:
            conn.execute("INSERT INTO app.users(user_id,username) VALUES (105,'no-fix')")
            conn.execute("""INSERT INTO app.gps_points
                (user_id,source_session_id,point_time,is_raw,lat,lon,satellites_used,fix_quality)
                VALUES (105,'no-fix',now(),true,37,127,2,0)""")
        result = self.get('/v1/gps/latest', user_id=105)
        self.assertEqual(result['point']['latitude_deg'], 37)
        self.assertFalse(result['has_fix'])


if __name__ == "__main__":
    unittest.main()
