"""The signed-in web recorder and iOS use the same locked app.sessions rows."""
from datetime import datetime, timedelta, timezone
import importlib.util
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import uuid

import psycopg
import test_journey_sessions as fixture
from argos_api.app import create_app


READER = 't' * 64
CONTROL = 'c' * 64


def proxy(rider=1):
    token = 'google-one' if rider == 1 else 'google-two'
    return {'Authorization': 'Bearer ' + CONTROL, 'X-Argos-Rider-Id': str(rider),
            'X-Argos-User-Email': fixture.FakeIdentity().verify(token)}


class WebAccessTests(unittest.TestCase):
    def test_provisioning_adds_only_one_web_secret_without_rotating_the_reader(self):
        spec = importlib.util.spec_from_file_location('api_setup', Path(__file__).resolve().parents[1]/'setup.py')
        setup = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(setup)
        with TemporaryDirectory() as folder, patch.dict(os.environ, ARGOS_API_SECRET_DIR=folder), \
                patch.object(setup.roles, 'ensure', return_value=True), patch('builtins.print'):
            before = f"# sample\nPGPASSWORD={'a'*64}\nARGOS_API_TOKEN={'b'*64}\nARGOS_TTS_URL=example"
            file = Path(folder)/'api.env'
            file.write_text(before)
            setup.main()
            after = file.read_text()
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
            self.assertTrue(after.startswith(before + '\nARGOS_WEB_RIDE_TOKEN='))
            self.assertRegex(after.split('ARGOS_WEB_RIDE_TOKEN=')[1].strip(), r'^[0-9a-f]{64}$')
            setup.main()
            self.assertEqual(file.read_text(), after)

    def test_write_credential_must_be_distinct_and_is_limited_to_web_ride(self):
        store = Mock()
        for invalid in (READER, 'short', 'a b' * 32):
            with self.assertRaises(ValueError):
                create_app(store, READER, web_ride_token=invalid)
        disabled = create_app(store, READER).test_client()
        self.assertEqual(disabled.get('/v1/ride', headers=proxy()).status_code, 401)
        client = create_app(store, READER, fixture.FakeIdentity(), web_ride_token=CONTROL).test_client()
        for path in ('/v1/session', '/v1/history', '/v1/gps/latest?user_id=1', '/v1/route'):
            self.assertEqual(client.get(path, headers=proxy()).status_code, 401)
        for value in ('', 'google-one', READER, 'incorrect'):
            for method in (client.get, client.post):
                headers = {**proxy(), 'Authorization': 'Bearer ' + value}
                self.assertEqual(method('/v1/ride', headers=headers).status_code, 401)
        self.assertEqual(store.method_calls, [])


@unittest.skipUnless(os.getenv('ARGOS_TEST_ADMIN_DSN'), 'requires disposable database')
class WebRideTests(unittest.TestCase):
    cleanup = fixture.JourneyTests.cleanup
    action = fixture.JourneyTests.action

    def setUp(self):
        fixture.JourneyTests.setUp(self)
        self.web = create_app(self.store, READER, web_ride_token=CONTROL).test_client()

    def write(self, body, rider=1):
        return self.web.post('/v1/ride', headers=proxy(rider), json=body)

    def read(self, cursor=None, rider=1):
        result = self.web.get('/v1/ride', headers=proxy(rider),
                              query_string={'cursor': cursor} if cursor else {})
        self.assertEqual(result.status_code, 200, result.text[:200])
        self.assertEqual(result.headers['Cache-Control'], 'no-store')
        return result.json

    def test_assignment_must_match_before_a_write_and_the_caller_cannot_select_a_rider(self):
        command = dict(action='start', id=str(uuid.uuid4()))
        for field in ('X-Argos-User-Email', 'X-Argos-Rider-Id'):
            for invalid in ('', proxy(2)[field]):
                response = self.web.post('/v1/ride', headers={**proxy(), field: invalid}, json=command)
                self.assertEqual(response.status_code, 403)
        self.assertEqual(self.web.get('/v1/ride?user_id=2', headers=proxy()).status_code, 400)
        self.assertEqual(self.web.get('/v1/ride?cursor=bad', headers=proxy()).status_code, 400)
        self.assertEqual(self.web.delete('/v1/ride', headers=proxy()).status_code, 405)
        for body in (dict(command, user_id=2), dict(command, id='123'), dict(action='pause'),
                     dict(command, action='stop'), dict(command, action='stop', revision=True)):
            self.assertEqual(self.write(body).status_code, 400)
        with psycopg.connect(self.dsn) as db:
            db.execute('UPDATE app.users SET user_active=false WHERE user_id=1')
        self.assertEqual(self.write(command).status_code, 403)
        with psycopg.connect(self.dsn) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM app.sessions').fetchone()[0], 0)

    def test_saved_legacy_ride_can_poll_with_its_own_expanded_cursor(self):
        legacy = 'r' + '\x01' * 511
        with psycopg.connect(self.dsn) as db:
            db.execute("""INSERT INTO app.sessions(session_id,user_id,device,started_at,stopped_at)
                          VALUES (%s,1,'pi0805',now()-interval '1 hour',now())""", (legacy,))
        first = self.read()
        self.assertEqual(first['ride']['id'], legacy)
        self.assertGreater(len(first['cursor']), 4096)
        self.assertFalse(self.read(first['cursor'])['reset'])
        self.assertEqual(self.web.get('/v1/ride', headers=proxy(),
            query_string={'cursor': 'a' * 4609}).status_code, 400)

    def test_start_refresh_ios_pause_and_safe_finish(self):
        empty = self.read()
        self.assertIsNone(empty['ride'])
        self.assertEqual((empty['raw'], empty['matched'], empty['more']), ([], [], False))
        command = dict(action='start', id=str(uuid.uuid4()))
        result = self.write(command)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json['device'], 'pi0805')
        ride = result.json['ride']
        self.assertEqual(ride['status'], 'recording')
        self.assertEqual(self.write(command).json['ride']['id'], ride['id'])
        self.assertEqual(self.write(dict(command, id=str(uuid.uuid4()))).status_code, 409)
        first = self.read()
        native = self.client.get('/v1/session', headers=self.headers).json['session']
        self.assertEqual(native['id'], ride['id'])
        self.action('pause', native)
        paused = self.read(first['cursor'])
        self.assertTrue(paused['reset'])
        self.assertEqual(paused['ride']['status'], 'paused')
        self.assertEqual(paused['ride']['elapsed_s'], self.read()['ride']['elapsed_s'])
        stop = dict(action='stop', id=ride['id'], revision=0)
        self.assertEqual(self.write(stop, rider=2).status_code, 404)
        self.assertEqual(self.write(stop).status_code, 409)
        stop['revision'] = paused['ride']['revision']
        saved = self.write(stop).json['ride']
        self.assertEqual((saved['status'], saved['revision']), ('saved', 2))
        self.assertEqual(self.write(stop).json['ride'], saved)
        self.assertEqual(self.read()['ride'], saved)
        self.assertEqual(self.client.get('/v1/history', headers=self.headers).json['sessions'][0]['id'], ride['id'])
        self.assertIsNone(self.read(rider=2)['ride'])
        self.assertEqual(self.web.get('/v1/ride?cursor=' + first['cursor'], headers=proxy(2)).status_code, 400)

    def test_live_trail_pages_are_incremental_and_show_late_measured_and_matched_pi_rows(self):
        ride = self.action('start')
        start = datetime.now(timezone.utc) - timedelta(minutes=20)
        with psycopg.connect(self.dsn) as db:
            db.execute('UPDATE app.sessions SET started_at=%s WHERE session_id=%s', (start, ride['id']))
            ids = db.execute("""INSERT INTO app.gps_points
                (user_id,device,source_session_id,is_raw,point_time,lat,lon,satellites_used,fix_quality)
                SELECT 1,'pi0805','bike',true,%s + n*interval '1 second',37,127,9,1
                FROM generate_series(0,498) n RETURNING point_id""", (start,)).fetchall()
            a, b = ids[-2][0], ids[-1][0]
            db.execute("""INSERT INTO app.gps_points
                (user_id,device,source_session_id,is_raw,point_time,lat,lon,details)
                SELECT 1,'pi0805','bike',false,%s+n*interval '500 milliseconds',37,127,
                        jsonb_build_object('after_row',%s::bigint,'before_row',%s::bigint)
                FROM generate_series(0,2) n""", (start + timedelta(seconds=497), a, b))
        first = self.read()
        self.assertTrue(first['more'])
        self.assertTrue(first['reset'])
        second = self.read(first['cursor'])
        self.assertFalse(second['more'] or second['reset'])
        self.assertEqual(len(first['raw'] + second['raw']), 499)
        matched = first['matched'] + second['matched']
        self.assertEqual([m['index'] for m in matched], [0, 1, 2])
        self.assertTrue(all(m['inferred'] for m in matched))
        self.assertEqual(len({m['segment'] for m in matched}), 1)
        self.assertEqual(self.read(second['cursor'])['raw'], [])
        with psycopg.connect(self.dsn) as db:
            db.execute("""INSERT INTO app.gps_points
                (user_id,device,source_session_id,is_raw,point_time,lat,lon,satellites_used,fix_quality,details)
                VALUES (1,'pi0805','bike',true,%s,37,128,8,1,'{}'),
                       (1,'pi0805','bike',true,%s,37,129,8,1,'{"synthetic":true}'),
                       (1,'pi0805','bike',true,%s,37,130,0,0,'{}')""", (start, start, start))
            db.execute("""INSERT INTO app.gps_points
                (user_id,device,source_session_id,is_raw,point_time,lat,lon,horizontal_accuracy_m)
                VALUES (1,'iphone08','phone',true,%s,37,131,3)""", (start,))
        late = self.read(second['cursor'])
        self.assertEqual([p['lng'] for p in late['raw']], [128])
        self.assertEqual(late['matched'], [])

    def test_clock_outliers_and_matches_across_outages_do_not_hide_later_web_fixes(self):
        ride = self.action('start')
        with psycopg.connect(self.dsn) as db:
            db.execute("""UPDATE app.sessions SET started_at=now()-interval '10 minutes'
                          WHERE session_id=%s""", (ride['id'],))
            a, b, c = [r[0] for r in db.execute("""INSERT INTO app.gps_points
                (user_id,device,source_session_id,is_raw,point_time,lat,lon,satellites_used,fix_quality)
                SELECT 1,'pi0805','bike',true,now()+offset_s*interval '1 second',37,127,9,1
                FROM (VALUES (-300),(-1),(60)) t(offset_s) RETURNING point_id""")]
            # Even a plausible vertex can belong to an invalid pair.
            db.execute("""INSERT INTO app.gps_points
                (user_id,device,source_session_id,is_raw,point_time,lat,lon,details)
                SELECT 1,'pi0805','bike',false,now()-interval '1 second',37,127,
                    jsonb_build_object('after_row',a,'before_row',b)
                FROM (VALUES (%s::bigint,%s::bigint),(%s,%s)) pairs(a,b)""", (a,b,b,c))
        first = self.read()
        self.assertEqual([p['id'] for p in first['raw']], [str(a), str(b)])
        self.assertEqual(first['matched'], [])
        with psycopg.connect(self.dsn) as db:
            corrected = db.execute("""INSERT INTO app.gps_points
                (user_id,device,source_session_id,is_raw,point_time,lat,lon,satellites_used,fix_quality)
                VALUES (1,'pi0805','bike',true,now(),37,127,9,1) RETURNING point_id""").fetchone()[0]
        self.assertEqual([p['id'] for p in self.read(first['cursor'])['raw']], [str(corrected)])
        with psycopg.connect(self.dsn) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM app.gps_points WHERE is_raw').fetchone()[0], 4)

    def test_old_cross_pause_matches_are_ignored_and_elapsed_time_excludes_pauses(self):
        start = datetime.now(timezone.utc) - timedelta(hours=1)
        with psycopg.connect(self.dsn) as db:
            db.execute("""INSERT INTO app.sessions(session_id,user_id,device,started_at,stopped_at,pauses)
                VALUES('historic',2,'pi2304',%s,%s,tstzmultirange(tstzrange(%s,%s,'[)')))""",
                (start, start+timedelta(minutes=1), start+timedelta(seconds=20), start+timedelta(seconds=23)))
            ids = db.execute("""INSERT INTO app.gps_points
                (user_id,device,source_session_id,is_raw,point_time,lat,lon,satellites_used,fix_quality)
                VALUES (2,'pi2304','bike',true,%s,37,127,8,1),(2,'pi2304','bike',true,%s,37,127,8,1)
                RETURNING point_id""", (start, start+timedelta(seconds=23))).fetchall()
            db.execute("""INSERT INTO app.gps_points
                (user_id,device,source_session_id,is_raw,point_time,lat,lon,details)
                VALUES (2,'pi2304','bike',false,%s,37,127,
                    jsonb_build_object('after_row',%s::bigint,'before_row',%s::bigint))""",
                (start, ids[0][0], ids[1][0]))
        result = self.read(rider=2)
        self.assertEqual((result['device'], result['ride']['device']), ('pi2305', 'pi2304'))
        self.assertEqual(result['ride']['elapsed_s'], 57)
        self.assertEqual(len(result['raw']), 2)
        self.assertEqual(result['matched'], [])
