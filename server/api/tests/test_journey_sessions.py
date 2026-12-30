"""Native iOS session contract against a disposable PostgreSQL database."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import unittest
from unittest.mock import patch
import uuid

import psycopg
from psycopg.conninfo import make_conninfo
from argos_api.app import create_app
from argos_api.store import Store
from argos_api.sessions import Sessions
from argos_api.google_auth import InvalidIdentity
from argos_ingest.gps_pb2 import GpsBatch
from argos_ingest.decoder import decode
from argos_ingest.store import ingest

class FakeIdentity:
    def verify(self, token):
        if token == 'google-one': return 'rider1@example.com'
        if token == 'google-two': return 'rider2@example.com'
        raise InvalidIdentity()

class ApiRoleStore(Store):
    @contextmanager
    def connection(self, *, write=False):
        with super().connection(write=write) as db:
            db.execute('SET LOCAL ROLE argos_api_reader')
            yield db

@unittest.skipUnless(os.getenv('ARGOS_TEST_ADMIN_DSN'),'requires disposable database')
class JourneyTests(unittest.TestCase):
    def setUp(self):
        self.admin=psycopg.connect(os.environ['ARGOS_TEST_ADMIN_DSN'],autocommit=True)
        self.name='argos_ios_session_test_'+uuid.uuid4().hex[:10]
        self.admin.execute('CREATE DATABASE '+self.name)
        self.addCleanup(self.cleanup)
        self.dsn=make_conninfo(os.environ['ARGOS_TEST_ADMIN_DSN'],dbname=self.name)
        with psycopg.connect(self.dsn) as db:
            sql=Path(__file__).resolve().parents[2]/'postgres/sql'
            db.execute((sql/'schema.sql').read_text())
            db.execute((sql/'roles/argos_api_reader.sql').read_text())
            db.execute("UPDATE app.users SET userpi='pi0805',userid='rider1@example.com' WHERE user_id=1")
            db.execute("UPDATE app.users SET userid='rider2@example.com' WHERE user_id=2")
        self.store=ApiRoleStore(self.dsn)
        self.client=create_app(self.store,'t'*64,FakeIdentity()).test_client()
        self.headers={'Authorization':'Bearer google-one'}
        self.rider=dict(user_id=1,userpi='pi0805')

    def cleanup(self):
        if hasattr(self,'store'): self.store.close()
        self.admin.execute('DROP DATABASE '+self.name+' WITH (FORCE)'); self.admin.close()

    def action(self, action, row=None, request_id=None):
        body=dict(action=action)
        if action=='start': body['request_id']=request_id or str(uuid.uuid4())
        else: body.update(session_id=row['id'],revision=row['revision'])
        result=self.client.post('/v1/session',headers=self.headers,json=body)
        self.assertEqual(result.status_code,200,result.text)
        return result.json['session']

    def gps(self,source,when=None,user=1):
        value=GpsBatch(schema_version=1,session_id=source,user_id=user)
        point=value.points.add(satellites_used=8,fix_quality=1)
        point.position.latitude_deg=37;point.position.longitude_deg=127
        if when is not None:
            for key in ('year','month','day','hour','minute'):setattr(point.datetime_utc,key,getattr(when,key))
            point.datetime_utc.second=when.second+when.microsecond/1000000
        ingest(self.dsn,decode(value.SerializeToString()))

    def rows(self):
        with psycopg.connect(self.dsn) as db:
            return db.execute('SELECT source_session_id,session_id FROM app.gps_points ORDER BY point_id').fetchall()

    def test_lookup_tracks_one_owned_ride_across_finish_and_a_new_start(self):
        def lookup(session_id, headers=None):
            result = self.client.get('/v1/session', headers=headers or self.headers,
                                     query_string={'session_id': session_id})
            self.assertEqual(result.status_code, 200)
            return result.json['session']

        first = self.action('start')
        self.assertEqual(lookup(first['id']), first)
        paused = self.action('pause', first)
        self.assertEqual(lookup(first['id']), paused)
        finished = self.action('finish', paused)
        latest = self.action('start')
        self.assertEqual(self.client.get('/v1/session', headers=self.headers).json['session'], latest)
        self.assertEqual(lookup(first['id']), finished)
        self.assertEqual(lookup(latest['id']), latest)
        self.assertIsNone(lookup(first['id'], {'Authorization': 'Bearer google-two'}))
        self.assertIsNone(lookup(str(uuid.uuid4())))

    def test_lookup_expires_a_ride_and_rejects_ambiguous_or_unowned_queries(self):
        ride = self.action('start')
        query = {'session_id': ride['id']}
        with psycopg.connect(self.dsn) as db:
            db.execute("UPDATE app.sessions SET started_at=now()-interval '13 hours' WHERE session_id=%s",
                       (ride['id'],))
        response = self.client.get('/v1/session', headers=self.headers, query_string=query)
        self.assertEqual(response.status_code, 200)
        closed = response.json['session']
        self.assertEqual(closed['status'], 'finished')
        self.assertEqual(closed['revision'], ride['revision'] + 1)
        self.assertEqual(closed['stopped_at_ms'] - closed['started_at_ms'], 12 * 3600 * 1000)
        self.assertEqual(self.client.get('/v1/session', query_string=query).status_code, 401)
        for invalid in ({'session_id': ''}, {'session_id': 'legacy'}, {'session_id': 'A'*32},
                        {**query, 'user_id': '1'}, [('session_id', ride['id'])]*2):
            with self.subTest(query=invalid):
                self.assertEqual(self.client.get('/v1/session', headers=self.headers,
                                                 query_string=invalid).status_code, 400)
        result = self.client.post('/v1/session', headers=self.headers, query_string=query,
                                  json={'action': 'start', 'request_id': str(uuid.uuid4())})
        self.assertEqual(result.status_code, 400)

    def test_start_pause_resume_finish_and_late_samples(self):
        self.gps('boot-a',datetime.now(timezone.utc)-timedelta(seconds=1))
        key=str(uuid.uuid4()); start=self.action('start',request_id=key)
        ride=start['id']; self.assertNotEqual(key,ride)
        self.assertEqual(self.action('start',request_id=key),start)
        within=datetime.now(timezone.utc)
        self.gps('boot-a',within); self.gps('boot-b',within); self.gps('boot-b',within)
        self.gps('future',within+timedelta(minutes=1))
        paused=self.action('pause',start)
        self.assertEqual(paused['status'],'paused')
        self.assertEqual(self.action('pause',start),paused)
        pause_time=datetime.now(timezone.utc)
        self.gps('during-pause',pause_time)
        self.assertIsNone(self.rows()[-1][1])
        self.assertIsNone(self.rows()[-2][1])
        with psycopg.connect(self.dsn) as db:
            db.execute("INSERT INTO app.telemetry (kind,device,user_id,sample_time) "
                       "VALUES ('detections','pi0805',1,%s)",(within,))
        resumed=self.action('resume',paused)
        self.assertEqual(self.action('resume',paused),resumed)
        self.gps('late-paused',pause_time)
        self.assertIsNone(self.rows()[-1][1])
        self.gps('resumed',datetime.now(timezone.utc)); self.assertEqual(self.rows()[-1][1],ride)
        finished=self.action('finish',resumed)
        self.assertEqual(self.action('finish',resumed),finished)
        self.assertEqual(self.action('start',request_id=key),finished)
        self.gps('late-active',within); self.assertEqual(self.rows()[-1][1],ride)
        self.gps('after-finish',None); self.assertIsNone(self.rows()[-1][1])
        with psycopg.connect(self.dsn) as db:
            self.assertEqual(db.execute('SELECT session_id FROM app.telemetry ORDER BY sequence').fetchall(),[(ride,)])
            self.assertEqual(db.execute('SELECT count(*) FROM app.sessions').fetchone()[0],1)
        current=self.client.get('/v1/session',headers=self.headers)
        self.assertEqual(current.json['session'],finished)
        self.assertNotEqual(self.action('start')['id'],ride)

    def test_phone_gps_joins_the_riders_ride_and_only_their_own(self):
        ride=self.action('start')
        now=ride['started_at_ms']+1  # a point from before Start would not belong to the ride
        body=dict(session_id=ride['id'],points=[
            dict(t_ms=now,lat=37.5,lon=126.9,accuracy_m=4.5,altitude_m=20,speed_mps=5,course_deg=90),
            dict(t_ms=now+1000,lat=37.5001,lon=126.9001,accuracy_m=6)])
        result=self.client.post('/v1/session/points',headers=self.headers,json=body)
        self.assertEqual((result.status_code,result.json),(200,{'stored':2}),result.text)
        with psycopg.connect(self.dsn) as db:
            rows=db.execute("""SELECT session_id,source_session_id,user_id,is_raw,ground_speed_kmh,
                horizontal_accuracy_m,satellites_used FROM app.gps_points WHERE device='iphone08' ORDER BY point_time""").fetchall()
        self.assertEqual(rows,[(ride['id'],'iphone-'+ride['id'],1,True,18.0,4.5,None),
                               (ride['id'],'iphone-'+ride['id'],1,True,None,6.0,None)])
        # Phone points are the newest raw sample for latest-location readers.
        latest=self.client.get('/v1/gps/latest?user_id=1',headers={'Authorization':'Bearer '+'t'*64}).json
        self.assertTrue(latest['has_fix']); self.assertEqual(latest['point']['latitude_deg'],37.5001)
        other=self.client.post('/v1/session/points',headers={'Authorization':'Bearer google-two'},json=body)
        self.assertEqual(other.status_code,404)
        # A Pi raw row still needs its receiver fields.
        with psycopg.connect(self.dsn) as db, self.assertRaises(psycopg.errors.CheckViolation):
            db.execute("""INSERT INTO app.gps_points(source_session_id,user_id,device,is_raw,point_time,lat,lon)
                VALUES ('x',1,'pi0805',true,now(),1,1)""")

    def test_phone_gps_outside_a_ride_is_stored_without_a_session_and_shown_to_the_team(self):
        now = int(datetime.now(timezone.utc).timestamp()*1000)
        body = dict(points=[dict(t_ms=now, lat=37.5, lon=126.9, accuracy_m=5)])
        result = self.client.post('/v1/session/points', headers=self.headers, json=body)
        self.assertEqual((result.status_code, result.json), (200, {'stored': 1}), result.text)
        with psycopg.connect(self.dsn) as db:
            rows = db.execute('SELECT user_id,device,session_id,source_session_id,is_raw FROM app.gps_points').fetchall()
        self.assertEqual(rows, [(1, 'iphone08', None, 'iphone', True)])
        team = self.client.get('/v1/team', headers={'Authorization': 'Bearer google-two'}).json
        self.assertEqual(team['members'][0]['position'], {'lat': 37.5, 'lon': 126.9})
        # A null session_id is not the same as leaving it out.
        result = self.client.post('/v1/session/points', headers=self.headers, json={**body, 'session_id': None})
        self.assertEqual(result.status_code, 400)

    def test_phone_receipt_follows_pi_commit_while_waiting_for_the_same_rider(self):
        ride = self.action('start')
        stamp = datetime.now(timezone.utc)
        sessions = Sessions(self.store)
        # The phone transaction starts first, but a Pi insert wins the rider
        # lock. The matcher has already advanced past that Pi receipt time.
        def pi_first(conn, user):
            self.gps('pi-first', stamp)
            Sessions._lock(conn, user)

        point = (stamp, 37, 127, None, 0, None, 3)
        with patch.object(sessions, '_lock', side_effect=pi_first):
            sessions.add_phone_points(self.rider, ride['id'], [point, point])
        with psycopg.connect(self.dsn) as db:
            rows = db.execute('SELECT device, received_at FROM app.gps_points ORDER BY point_id').fetchall()
        self.assertEqual([r[0] for r in rows], ['pi0805', 'iphone08', 'iphone08'])
        self.assertLessEqual(rows[0][1], rows[1][1])
        self.assertEqual(rows[1][1], rows[2][1])

    def test_team_skips_future_and_undated_samples_and_falls_back_to_the_latest_measured_fix(self):
        now = datetime.now(timezone.utc)
        self.gps('undated')
        self.gps('ahead', now + timedelta(seconds=60))
        other = {'Authorization': 'Bearer google-two'}
        def member():
            return self.client.get('/v1/team', headers=other).json['members'][0]

        self.assertIsNone(member()['position'])
        self.assertIsNone(member()['sample_age_s'])
        body = dict(points=[dict(t_ms=int(now.timestamp() * 1000) - 1000, lat=0, lon=1, accuracy_m=3)])
        self.assertEqual(self.client.post('/v1/session/points', headers=self.headers, json=body).status_code, 200)
        self.assertEqual(member()['position'], {'lat': 0, 'lon': 1})
        self.assertGreaterEqual(member()['sample_age_s'], 1)

    def test_corrected_clock_and_no_fix_supersede_a_future_report(self):
        reader = {'Authorization': 'Bearer ' + 't'*64, 'X-Argos-User-Email': FakeIdentity().verify('google-one')}
        url = '/v1/gps/latest?user_id=1'
        now = datetime.now(timezone.utc)
        self.gps('ahead', now + timedelta(hours=2))
        first = self.client.get(url, headers=reader).json
        self.assertTrue(first['stale'])
        self.assertLess(first['age_seconds'], 0)
        self.gps('corrected', now - timedelta(seconds=1))
        for suffix in ('', '&source=pi'):
            result = self.client.get(url + suffix, headers=reader).json
            self.assertEqual(result['point']['source_session_id'], 'corrected')
            self.assertTrue(result['has_fix'])
            self.assertFalse(result['stale'])
        with psycopg.connect(self.dsn) as db:
            db.execute("""INSERT INTO app.gps_points
                (user_id,device,source_session_id,is_raw,point_time,satellites_used,fix_quality)
                VALUES (1,'pi0805','lost',true,NULL,0,0)""")
        result = self.client.get(url, headers=reader).json
        self.assertEqual(result['point']['source_session_id'], 'lost')
        self.assertFalse(result['has_fix'])
        self.assertTrue(result['stale'])

    def test_lost_pi_fix_clears_team_and_commentary_but_preserves_a_fresh_phone(self):
        now = datetime.now(timezone.utc)
        self.gps('pi', now - timedelta(seconds=2))
        self.gps('peer', now - timedelta(seconds=3), user=2)
        peer = {'Authorization': 'Bearer google-two'}

        def position():
            return self.client.get('/v1/team', headers=peer).json['members'][0]['position']

        def facts():
            return self.client.post('/v1/commentary', headers=peer, json={}).json['facts']

        self.assertEqual(position(), {'lat': 37, 'lon': 127})
        self.assertIsNotNone(facts())
        with psycopg.connect(self.dsn) as db:
            db.execute("""INSERT INTO app.gps_points
                (user_id,device,source_session_id,is_raw,lat,lon,satellites_used,fix_quality)
                VALUES (1,'pi0805','pi',true,37,127,0,0)""")
        self.gps('replay', now - timedelta(seconds=1))
        self.assertIsNone(position())
        self.assertIsNone(facts())
        body = dict(points=[dict(t_ms=int(now.timestamp()*1000)-4000, lat=37.001, lon=127, accuracy_m=4)])
        self.assertEqual(self.client.post('/v1/session/points', headers=self.headers, json=body).status_code, 200)
        self.assertEqual(position(), {'lat': 37.001, 'lon': 127})
        self.assertEqual(facts()['gap_m'], 111)
        self.gps('recovered', datetime.now(timezone.utc))
        self.assertEqual(position(), {'lat': 37, 'lon': 127})

    def test_synthetic_and_future_receipts_are_not_live_team_positions(self):
        with psycopg.connect(self.dsn) as db:
            db.execute("""INSERT INTO app.gps_points
                (user_id,device,source_session_id,is_raw,received_at,point_time,lat,lon,satellites_used,fix_quality,details)
                VALUES (1,'pi0805','sim',true,now(),now(),37,127,8,1,'{"synthetic":true}'),
                       (1,'pi0805','bad-clock',true,now()+interval '1 hour',now(),37,128,8,1,'{}')""")
        peer = {'Authorization': 'Bearer google-two'}
        member = self.client.get('/v1/team', headers=peer).json['members'][0]
        self.assertIsNone(member['position'])
        self.assertIsNone(member['sample_age_s'])

    def test_a_future_report_does_not_become_live_when_the_clock_catches_up(self):
        with psycopg.connect(self.dsn) as db:
            db.execute("""INSERT INTO app.gps_points
                (user_id,device,source_session_id,is_raw,received_at,point_time,lat,lon,satellites_used,fix_quality)
                VALUES (1,'pi0805','ahead',true,now() - interval '2 hours',now(),37,127,8,1)""")
        result = self.client.get('/v1/gps/latest?user_id=1', headers={'Authorization':'Bearer '+'t'*64}).json
        self.assertTrue(result['stale'])
        self.assertTrue(result['has_fix'])
        team = self.client.get('/v1/team', headers={'Authorization': 'Bearer google-two'}).json
        self.assertIsNone(team['members'][0]['position'])

    def test_phone_names_follow_each_owned_ride_and_retries_append(self):
        rides = []
        for token, user, pi, device in [('google-one', 1, 'pi0805', 'iphone08'),
                                        ('google-two', 2, 'pi2305', 'iphone23')]:
            headers = {'Authorization': 'Bearer ' + token}
            response = self.client.post('/v1/session', headers=headers,
                json=dict(action='start', request_id=str(uuid.uuid4())))
            self.assertEqual(response.status_code, 200, response.text)
            ride = response.json['session']
            self.assertEqual(ride['device'], pi)
            rides.append((user, device, ride))
            point = dict(t_ms=ride['started_at_ms']+1, lat=37.5, lon=126.9, accuracy_m=5)
            body = dict(session_id=ride['id'], points=[point])
            for _ in range(2):
                result = self.client.post('/v1/session/points', headers=headers, json=body)
                self.assertEqual((result.status_code, result.json), (200, {'stored': 1}), result.text)
            # The caller cannot choose another phone identity.
            result = self.client.post('/v1/session/points', headers=headers,
                                      json={**body, 'device': 'iphone23' if user == 1 else 'iphone08'})
            self.assertEqual(result.status_code, 400)
        with psycopg.connect(self.dsn) as db:
            rows = db.execute('SELECT user_id,device,session_id FROM app.gps_points ORDER BY point_id').fetchall()
            self.assertEqual(rows, [(user, device, ride['id']) for user, device, ride in rides for _ in range(2)])
            for user, device, ride in rides:
                wrong = 'iphone23' if device == 'iphone08' else 'iphone08'
                self.assertIsNone(db.execute('SELECT app.session_at(%s,%s,%s)',
                    (user, wrong, datetime.fromtimestamp((ride['started_at_ms']+1)/1000, timezone.utc))).fetchone()[0])

    def test_phone_pause_and_resume_use_measurement_time(self):
        ride = self.action('start')
        start = datetime.now(timezone.utc).replace(microsecond=0)-timedelta(seconds=30)
        with psycopg.connect(self.dsn) as db:
            db.execute("""UPDATE app.sessions SET started_at=%s,
                pauses=tstzmultirange(tstzrange(%s,%s,'[)')) WHERE session_id=%s""",
                (start, start+timedelta(seconds=10), start+timedelta(seconds=20), ride['id']))
        body = dict(session_id=ride['id'], points=[
            dict(t_ms=int((start+timedelta(seconds=second)).timestamp()*1000), lat=37.5, lon=126.9, accuracy_m=5)
            for second in (5, 15, 25)])
        result = self.client.post('/v1/session/points', headers=self.headers, json=body)
        self.assertEqual(result.status_code, 200, result.text)
        with psycopg.connect(self.dsn) as db:
            rows = db.execute('SELECT device,session_id FROM app.gps_points ORDER BY point_id').fetchall()
        self.assertEqual(rows, [('iphone08', ride['id']), ('iphone08', None), ('iphone08', ride['id'])])

    def test_verified_identity_ownership_validation_and_stale_commands(self):
        start=self.action('start'); paused=self.action('pause',start); resumed=self.action('resume',paused)
        self.assertEqual(self.client.post('/v1/session',headers=self.headers,json=dict(action='start',request_id=str(uuid.uuid4()))).status_code,409)
        body=dict(action='pause',session_id=start['id'],revision=start['revision'])
        self.assertEqual(self.client.post('/v1/session',headers=self.headers,json=body).status_code,409)
        other={'Authorization':'Bearer google-two','X-Argos-User-Email':'rider1@example.com'}
        body=dict(action='finish',session_id=resumed['id'],revision=resumed['revision'])
        self.assertEqual(self.client.post('/v1/session',headers=other,json=body).status_code,404)
        for headers in ({},{'Authorization':'Bearer '+'t'*64,'X-Argos-User-Email':'rider1@example.com'}):
            self.assertEqual(self.client.post('/v1/session',headers=headers,json=body).status_code,401)
        for invalid in ({'action':'stop'}, {'action':'start','request_id':str(uuid.uuid4()),'user_id':2},
                        {**body,'revision':True}, {**body,'revision':-1}):
            self.assertEqual(self.client.post('/v1/session',headers=self.headers,json=invalid).status_code,400)
        with psycopg.connect(self.dsn) as db: db.execute('UPDATE app.users SET user_active=false WHERE user_id=1')
        self.assertEqual(self.client.get('/v1/session',headers=self.headers).status_code,403)

    def test_concurrent_start_finish_ingest_and_expiry(self):
        sessions=Sessions(self.store)
        request_id=str(uuid.uuid4())
        with ThreadPoolExecutor(max_workers=3) as pool:
            rows=list(pool.map(lambda _:sessions.change(self.rider,'start',request_id=request_id),range(3)))
            self.assertEqual(len({r['id'] for r in rows}),1)
            jobs=[pool.submit(self.gps,'concurrent',datetime.now(timezone.utc)) for _ in range(8)]
            jobs.append(pool.submit(sessions.change,self.rider,'finish',session_id=rows[0]['id'],revision=0))
            for job in jobs: job.result()
        with psycopg.connect(self.dsn) as db:
            self.assertFalse(db.execute("SELECT EXISTS(SELECT FROM app.gps_points WHERE session_id IS DISTINCT FROM app.session_at(user_id,device,COALESCE(point_time,received_at)))").fetchone()[0])
            db.execute("UPDATE app.sessions SET started_at=now()-interval '13 hours',stopped_at=NULL WHERE session_id=%s",(rows[0]['id'],))
        self.gps('after-expiry',datetime.now(timezone.utc)); self.assertIsNone(self.rows()[-1][1])
        self.assertEqual(sessions.current(self.rider)['status'],'finished')

    def test_finish_while_paused_and_failed_response_retry(self):
        start=self.action('start'); paused=self.action('pause',start)
        finished=self.action('finish',paused)
        self.assertEqual(finished['status'],'finished')
        self.assertIsNone(finished['paused_at_ms'])
        self.assertEqual(self.action('finish',paused),finished)

    def test_expiry_uses_the_clock_after_the_rider_lock_even_on_a_stale_pause(self):
        start = self.action('start')
        lock = Sessions._lock

        def crossing_expiry(conn, user):
            lock(conn, user)
            # Put the deadline between transaction start and lock acquisition.
            conn.execute("""UPDATE app.sessions SET started_at=now()-interval '12 hours'
                            + (clock_timestamp()-now())/2 WHERE user_id=%s""", (user,))

        with patch.object(Sessions, '_lock', side_effect=crossing_expiry):
            reply = self.client.post('/v1/session', headers=self.headers,
                json=dict(action='pause', session_id=start['id'], revision=0))
        self.assertEqual(reply.status_code, 409)
        with psycopg.connect(self.dsn) as db:
            self.assertEqual(db.execute("""SELECT stopped_at-started_at,paused_at,revision
                                          FROM app.sessions""").fetchone(), (timedelta(hours=12), None, 1))
        self.assertEqual(self.action('finish', start)['status'], 'finished')
        self.assertNotEqual(self.action('start')['id'], start['id'])

    def test_a_legacy_pause_past_expiry_cannot_lock_the_rider_out(self):
        self.action('start')
        with psycopg.connect(self.dsn) as db:
            db.execute("""UPDATE app.sessions SET started_at=now()-interval '13 hours',
                          paused_at=now()-interval '59 minutes'""")
        result = self.client.get('/v1/session', headers=self.headers)
        self.assertEqual(result.status_code, 200, result.text)
        ride = result.json['session']
        self.assertEqual(ride['status'], 'finished')
        self.assertEqual(ride['stopped_at_ms'] - ride['started_at_ms'], 12 * 3600 * 1000)
        self.assertEqual(self.action('start')['status'], 'recording')

    def test_clock_rollback_cannot_reverse_or_overlap_ride_intervals(self):
        start = self.action('start')
        paused = self.action('pause', start)
        with psycopg.connect(self.dsn) as db:
            db.execute("UPDATE app.sessions SET paused_at=now()+interval '30 seconds'")
        for action in ('resume', 'finish'):
            response = self.client.post('/v1/session', headers=self.headers,
                json=dict(action=action, session_id=paused['id'], revision=paused['revision']))
            self.assertEqual(response.status_code, 409, response.text)
        with psycopg.connect(self.dsn) as db:
            db.execute("""UPDATE app.sessions SET pauses=tstzmultirange(tstzrange(started_at,paused_at)),
                          paused_at=NULL""")
        response = self.client.post('/v1/session', headers=self.headers,
            json=dict(action='finish', session_id=paused['id'], revision=paused['revision']))
        self.assertEqual(response.status_code, 409, response.text)
        with psycopg.connect(self.dsn) as db:
            db.execute("UPDATE app.sessions SET stopped_at=upper(pauses)")
        response = self.client.post('/v1/session', headers=self.headers,
            json=dict(action='start', request_id=str(uuid.uuid4())))
        self.assertEqual(response.status_code, 409, response.text)

    def test_transitions_revisit_future_samples_but_start_retries_do_no_relinking(self):
        future = datetime.now(timezone.utc) + timedelta(minutes=1)
        self.gps('early', future)
        with psycopg.connect(self.dsn) as db:
            db.execute("""INSERT INTO app.telemetry(kind,device,user_id,sample_time)
                          VALUES ('detections','pi0805',1,%s)""", (future,))

        def check(ride):
            self.assertEqual(self.rows(), [('early', ride)])
            with psycopg.connect(self.dsn) as db:
                self.assertEqual(db.execute('SELECT session_id FROM app.telemetry').fetchall(), [(ride,)])

        key = str(uuid.uuid4())
        start = self.action('start', request_id=key)
        check(start['id'])
        paused = self.action('pause', start)
        check(None)
        resumed = self.action('resume', paused)
        check(start['id'])
        finished = self.action('finish', resumed)
        check(None)
        later = self.action('start')
        check(later['id'])
        with patch.object(Sessions, '_relink', wraps=Sessions._relink) as relink:
            self.assertEqual(self.action('start', request_id=key), finished)
            relink.assert_not_called()
        check(later['id'])

    def test_inferred_points_survive_without_any_recording(self):
        with psycopg.connect(self.dsn) as db:
            db.execute("INSERT INTO app.gps_points(user_id,source_session_id,point_time,is_raw,lat,lon) VALUES (1,'r1-boot',now(),false,37,127),(1,'r1-boot',now(),false,37,127.001)")
            db.execute('SET LOCAL ROLE argos_api_reader')
            self.assertEqual(db.execute('SELECT count(*) FROM app.gps_points WHERE NOT is_raw').fetchone()[0],2)
        self.assertEqual(self.rows(),[('r1-boot',None)]*2)
