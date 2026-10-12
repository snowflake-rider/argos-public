"""Replace Rider 2 hardware without relabeling or losing its earlier rides."""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import unittest

import psycopg
import test_journey_sessions as journey_fixture


@unittest.skipUnless(os.getenv('ARGOS_TEST_ADMIN_DSN'), 'requires disposable database')
class RiderReassignmentTests(unittest.TestCase):
    setUp = journey_fixture.JourneyTests.setUp
    cleanup = journey_fixture.JourneyTests.cleanup
    gps = journey_fixture.JourneyTests.gps
    action = journey_fixture.JourneyTests.action

    def legacy_assignment(self):
        """The live constraints and phone pairing before the replacement."""
        with psycopg.connect(self.dsn) as db:
            db.execute("""
                UPDATE app.users SET userpi='pi2304',
                    tailnet_magicdns='pi2304.example-tailnet.ts.net',
                    tailnet_ipv4='100.64.10.2', tailnet_ipv6='fd7a:115c:a1e0::a03'
                    WHERE user_id=2;
                ALTER TABLE app.sessions DROP CONSTRAINT sessions_unified_device_check;
                ALTER TABLE app.sessions ADD CONSTRAINT sessions_unified_device_check
                    CHECK(device IN ('pi0805','pi2304'));
                ALTER TABLE app.gps_points DROP CONSTRAINT gps_points_device_check;
                ALTER TABLE app.gps_points ADD CONSTRAINT gps_points_device_check
                    CHECK(device IN ('pi0805','pi2304','iphone08','iphone23'));
                CREATE OR REPLACE FUNCTION app.session_at(owner integer, device_name text, sampled_at timestamptz)
                RETURNS text LANGUAGE sql STABLE AS $$
                    SELECT session_id FROM app.sessions
                    WHERE user_id=owner AND (device=device_name
                        OR (device='pi0805' AND device_name='iphone08')
                        OR (device='pi2304' AND device_name='iphone23')) AND sampled_at >= started_at
                        AND sampled_at <= COALESCE(stopped_at, started_at + interval '12 hours')
                        AND (paused_at IS NULL OR sampled_at < paused_at) AND NOT sampled_at <@ pauses
                    ORDER BY started_at DESC,session_id LIMIT 1
                $$;
            """)

    def migrate(self):
        path = Path(__file__).resolve().parents[2] / 'postgres/sql/assign-rider2-pi2305.sql'
        with psycopg.connect(self.dsn, autocommit=True) as db:
            db.execute(path.read_text())

    @staticmethod
    def snapshot(db):
        return (db.execute('SELECT * FROM app.sessions ORDER BY session_id').fetchall(),
                db.execute('SELECT * FROM app.gps_points ORDER BY point_id').fetchall(),
                db.execute('SELECT * FROM app.users WHERE user_id=1').fetchall())

    def test_migration_preserves_old_routes_and_accepts_new_pi_and_same_phone(self):
        self.legacy_assignment()
        start = datetime.now(timezone.utc) - timedelta(hours=1)
        with psycopg.connect(self.dsn) as db:
            old = db.execute("""INSERT INTO app.sessions(user_id,device,started_at,stopped_at)
                VALUES(2,'pi2304',%s,%s) RETURNING session_id""",
                (start, start + timedelta(minutes=1))).fetchone()[0]
        self.gps('old-pi2304-process', start + timedelta(seconds=1), user=2)
        self.gps('unrelated-pi0805-process', start + timedelta(seconds=1), user=1)
        with psycopg.connect(self.dsn) as db:
            before = self.snapshot(db)
        self.migrate()
        self.migrate()  # Repeating a completed assignment must not rewrite history.
        with psycopg.connect(self.dsn) as db:
            self.assertEqual(self.snapshot(db), before)
            self.assertEqual(db.execute("""SELECT userpi,tailnet_magicdns,
                host(tailnet_ipv4),host(tailnet_ipv6) FROM app.users WHERE user_id=2""").fetchone(),
                ('pi2305', 'pi2305.example-tailnet.ts.net', '100.64.10.3', 'fd7a:115c:a1e0::a02'))

        self.headers = {'Authorization': 'Bearer google-two'}
        # An old history cursor/source still names the original Pi.
        history = self.client.get('/v1/history/' + old + '/points', headers=self.headers)
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(history.json['source'], 'pi2304')
        self.assertEqual(len(history.json['points']), 1)
        # A phone upload queued before replacement still joins the old ride.
        upload = self.client.post('/v1/session/points', headers=self.headers, json={
            'session_id': old, 'points': [{'t_ms': round((start + timedelta(seconds=2)).timestamp() * 1000),
                                         'lat': 37.0, 'lon': 127.0, 'accuracy_m': 5}]})
        self.assertEqual(upload.status_code, 200, upload.text)
        with psycopg.connect(self.dsn) as db:
            self.assertEqual(db.execute("SELECT device,session_id FROM app.gps_points WHERE device='iphone23'").fetchall(),
                             [('iphone23', old)])

        current = self.action('start')
        self.assertEqual(current['device'], 'pi2305')
        self.gps('new-pi2305-process', datetime.now(timezone.utc), user=2)
        upload = self.client.post('/v1/session/points', headers=self.headers, json={
            'session_id': current['id'], 'points': [{'t_ms': current['started_at_ms'] + 1,
                                                   'lat': 37.0, 'lon': 127.0, 'accuracy_m': 5}]})
        self.assertEqual(upload.status_code, 200, upload.text)
        with psycopg.connect(self.dsn) as db:
            self.assertEqual(db.execute('SELECT device FROM app.gps_points WHERE session_id=%s ORDER BY point_id',
                                        (current['id'],)).fetchall(), [('pi2305',), ('iphone23',)])
        self.action('finish', current)
        for ride, device in ((old, 'pi2304'), (current['id'], 'pi2305')):
            reply = self.client.get('/v1/history/' + ride + '/points', headers=self.headers)
            self.assertEqual(reply.status_code, 200, reply.text)
            self.assertEqual(reply.json['session']['device'], device)
            self.assertEqual(reply.json['source'], 'iphone')
            self.assertEqual(len(reply.json['points']), 1)

    def test_migration_refuses_to_change_hardware_during_a_ride(self):
        self.legacy_assignment()
        with psycopg.connect(self.dsn) as db:
            db.execute("INSERT INTO app.sessions(user_id,device) VALUES(2,'pi2304')")
        with self.assertRaisesRegex(psycopg.errors.RaiseException, 'Finish Rider 2 active session'):
            self.migrate()
        with psycopg.connect(self.dsn) as db:
            self.assertEqual(db.execute('SELECT userpi FROM app.users WHERE user_id=2').fetchone(), ('pi2304',))

    def test_migration_accepts_the_original_default_constraint_name(self):
        self.legacy_assignment()
        with psycopg.connect(self.dsn) as db:
            db.execute('ALTER TABLE app.sessions RENAME CONSTRAINT sessions_unified_device_check TO sessions_device_check')
        self.migrate()
        with psycopg.connect(self.dsn) as db:
            self.assertEqual(db.execute('SELECT userpi FROM app.users WHERE user_id=2').fetchone(), ('pi2305',))
