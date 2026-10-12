"""History uses the production schema and reader role in disposable databases."""
from datetime import datetime, timedelta, timezone
import os
import unittest
from urllib.parse import urlencode

import psycopg
import test_journey_sessions as journey_fixture


@unittest.skipUnless(os.getenv('ARGOS_TEST_ADMIN_DSN'), 'requires disposable database')
class HistoryTests(unittest.TestCase):
    setUp = journey_fixture.JourneyTests.setUp
    cleanup = journey_fixture.JourneyTests.cleanup

    def ride(self, user=1, offset=0, paused=False):
        start = datetime.now(timezone.utc) - timedelta(hours=1) + timedelta(seconds=offset)
        with psycopg.connect(self.dsn) as db:
            ride = db.execute('''INSERT INTO app.sessions(user_id,device,started_at,stopped_at)
                VALUES(%s,%s,%s,%s) RETURNING session_id''',
                (user, {1:'pi0805',2:'pi2304'}[user], start, start+timedelta(seconds=60))).fetchone()[0]
            if paused:
                db.execute("UPDATE app.sessions SET pauses=tstzmultirange(tstzrange(%s,%s,'[)')) WHERE session_id=%s",
                           (start+timedelta(seconds=10),start+timedelta(seconds=20),ride))
        return ride, start

    def point(self, ride, stamp, user=1, device=None, lat=37.65, accuracy=3):
        with psycopg.connect(self.dsn) as db:
            db.execute('''INSERT INTO app.gps_points
                (source_session_id,user_id,device,point_time,is_raw,lat,lon,satellites_used,fix_quality,
                 horizontal_accuracy_m,details)
                VALUES('test',%s,%s,%s,true,%s,126.76,10,1,%s,'{"synthetic":true}')''',
                (user, device or {1:'pi0805',2:'pi2304'}[user], stamp, lat, accuracy))

    def get(self, path, headers=None):
        return self.client.get(path, headers=headers or self.headers)

    def test_identity_ownership_and_latest_first_list_pagination(self):
        own = [self.ride(offset=i*100)[0] for i in range(3)]
        other, _ = self.ride(user=2)
        with psycopg.connect(self.dsn) as db:
            unfinished = db.execute("INSERT INTO app.sessions(user_id,device) VALUES (1,'pi0805') RETURNING session_id").fetchone()[0]
        page = self.get('/v1/history?limit=2')
        self.assertEqual(page.status_code,200,page.text)
        self.assertEqual([s['id'] for s in page.json['sessions']], list(reversed(own[1:])))
        next_url='/v1/history?'+urlencode({'limit':2,'cursor':page.json['next_cursor']})
        self.assertEqual([s['id'] for s in self.get(next_url).json['sessions']],[own[0]])
        self.assertEqual(self.get(next_url,{'Authorization':'Bearer google-two'}).status_code,400)
        self.assertEqual(self.get('/v1/history/'+other+'/points').status_code,404)
        self.assertEqual(self.get('/v1/history/'+unfinished+'/points').status_code,404)
        with psycopg.connect(self.dsn) as db:
            db.execute('UPDATE app.sessions SET paused_at=clock_timestamp() WHERE session_id=%s',(unfinished,))
        self.assertEqual(self.get('/v1/history/'+unfinished+'/points').status_code,404)
        self.assertNotIn(unfinished,[s['id'] for s in self.get('/v1/history').json['sessions']])
        self.assertEqual(self.get('/v1/history',{'Authorization':'Bearer '+'t'*64}).status_code,401)
        self.assertEqual(self.client.get('/v1/history').status_code,401)
        self.assertEqual(self.get('/v1/history?user_id=2').status_code,400)
        self.assertEqual(self.client.post('/v1/history',headers=self.headers,json={}).status_code,405)

    def test_measurement_order_paging_snapshot_and_pause_metadata(self):
        ride,start=self.ride(paused=True)
        for second in [2,0,1]: self.point(ride,start+timedelta(seconds=second))
        url='/v1/history/'+ride+'/points'
        first=self.get(url+'?limit=2')
        self.assertEqual(first.status_code,200,first.text)
        self.assertEqual([p['time_ms'] for p in first.json['points']],
                         [start.timestamp()*1000,(start+timedelta(seconds=1)).timestamp()*1000])
        self.assertEqual(first.json['source'],'pi0805')
        self.assertEqual(first.json['pauses'],[[(start+timedelta(seconds=10)).timestamp()*1000,
                                               (start+timedelta(seconds=20)).timestamp()*1000]])
        self.point(ride,start+timedelta(seconds=3)) # arrived after the route snapshot
        last=self.get(url+'?'+urlencode({'limit':2,'cursor':first.json['next_cursor']}))
        self.assertEqual(len(last.json['points']),1,last.text)
        self.assertEqual(last.json['snapshot_at_ms'],first.json['snapshot_at_ms'])
        self.assertFalse(last.json['more'])
        self.assertEqual(len(self.get(url).json['points']),4)
        self.assertTrue(self.get('/v1/history').json['sessions'][0]['synthetic'])
        self.assertEqual(self.get(url+'?limit=2001').status_code,400)
        self.assertEqual(self.get(url+'?cursor=broken').status_code,400)

    def test_phone_route_preference_over_nearby_pi_fixes_and_empty_session(self):
        ride,start=self.ride()
        self.point(ride,start)
        self.point(ride,start+timedelta(seconds=1),device='iphone08')
        self.point(ride,start+timedelta(seconds=2),device='iphone08',accuracy=100)
        page=self.get('/v1/history/'+ride+'/points').json
        self.assertEqual(page['source'],'iphone')
        self.assertEqual(len(page['points']),1)
        self.assertEqual(page['points'][0]['time_ms'],(start+timedelta(seconds=1)).timestamp()*1000)
        empty,_=self.ride(offset=100)
        result=self.get('/v1/history/'+empty+'/points')
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.json['points'],[])
        self.assertFalse(result.json['more'])
        with psycopg.connect(self.dsn) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM app.sessions').fetchone()[0],2)

    def raw(self, ride, stamp, speed):
        with psycopg.connect(self.dsn) as db:
            return db.execute('''INSERT INTO app.gps_points
                (source_session_id,user_id,device,point_time,is_raw,lat,lon,ground_speed_kmh,satellites_used,fix_quality,details)
                VALUES('test',1,'pi0805',%s,true,37.65,126.76,%s,10,1,'{}') RETURNING point_id''',
                (stamp, speed)).fetchone()[0]

    def matched(self, stamp, lat, after, before, device='pi0805'):
        with psycopg.connect(self.dsn) as db:
            db.execute('''INSERT INTO app.gps_points
                (source_session_id,user_id,device,point_time,is_raw,lat,lon,details)
                VALUES('test',1,%s,%s,false,%s,126.76,jsonb_build_object('after_row',%s::bigint,'before_row',%s::bigint))''',
                (device, stamp, lat, after, before))

    def test_matched_path_replaces_covered_fixes_and_keeps_uncovered_ones(self):
        ride, start = self.ride()
        at = lambda second: start + timedelta(seconds=second)
        a, b, c = self.raw(ride, at(1), 10.0), self.raw(ride, at(3), 12.0), self.raw(ride, at(30), 14.0)
        for second, lat in ((1, 37.6501), (2, 37.6502), (3, 37.6503)):
            self.matched(at(second), lat, a, b)
        page = self.get('/v1/history/'+ride+'/points').json
        self.assertEqual(page['source'], 'pi0805')
        self.assertEqual([(p['lat'], p['matched'], p['speed_kmh']) for p in page['points']],
                         [(37.6501, True, 10.0), (37.6502, True, 10.0), (37.6503, True, 10.0), (37.65, False, 14.0)])
        self.assertEqual(page['points'][-1]['id'], str(c))
        first = self.get('/v1/history/'+ride+'/points?limit=2').json
        rest = self.get('/v1/history/'+ride+'/points?'+urlencode({'limit': 5, 'cursor': first['next_cursor']})).json
        self.assertEqual([p['lat'] for p in first['points']+rest['points']], [37.6501, 37.6502, 37.6503, 37.65])

    def test_pi_fills_times_the_phone_does_not_cover(self):
        ride, start = self.ride()
        at = lambda second: start + timedelta(seconds=second)
        for second in (0, 1, 2, 40):
            self.point(ride, at(second), device='iphone08', lat=37.60)
        for second in (1, 6, 20, 21, 36, 41):
            self.point(ride, at(second), lat=37.70)
        page = self.get('/v1/history/'+ride+'/points').json
        self.assertEqual(page['source'], 'iphone')
        self.assertEqual([(round((p['time_ms']-start.timestamp()*1000)/1000), p['lat']) for p in page['points']],
                         [(0, 37.60), (1, 37.60), (2, 37.60), (20, 37.70), (21, 37.70), (40, 37.60)])
        first = self.get('/v1/history/'+ride+'/points?limit=4').json
        rest = self.get('/v1/history/'+ride+'/points?'+urlencode({'limit': 4, 'cursor': first['next_cursor']})).json
        self.assertEqual(len(first['points'])+len(rest['points']), 6)

    def test_second_phone_route_pages_keep_the_phone_source(self):
        ride, start = self.ride(user=2)
        self.point(ride, start, user=2)
        for second in (1, 2):
            self.point(ride, start+timedelta(seconds=second), user=2, device='iphone23')
        url = '/v1/history/' + ride + '/points'
        headers = {'Authorization': 'Bearer google-two'}
        first = self.get(url+'?limit=1', headers)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json['source'], 'iphone')
        last = self.get(url+'?'+urlencode({'limit':1, 'cursor':first.json['next_cursor']}), headers)
        self.assertEqual(last.status_code, 200, last.text)
        self.assertEqual(last.json['source'], 'iphone')
        self.assertEqual([first.json['points'][0]['time_ms'], last.json['points'][0]['time_ms']],
                         [(start+timedelta(seconds=s)).timestamp()*1000 for s in (1,2)])
