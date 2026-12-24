"""History uses the production schema and reader role in disposable databases."""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import unittest
from urllib.parse import urlencode

import psycopg
import test_journey_sessions as journey_fixture
from argos_api.app import encode_cursor


@unittest.skipUnless(os.getenv('ARGOS_TEST_ADMIN_DSN'), 'requires disposable database')
class HistoryTests(unittest.TestCase):
    setUp = journey_fixture.JourneyTests.setUp
    cleanup = journey_fixture.JourneyTests.cleanup

    def ride(self, user=1, offset=0, paused=False):
        start = datetime.now(timezone.utc) - timedelta(hours=1) + timedelta(seconds=offset)
        with psycopg.connect(self.dsn) as db:
            ride = db.execute('''INSERT INTO app.sessions(user_id,device,started_at,stopped_at)
                VALUES(%s,%s,%s,%s) RETURNING session_id''',
                (user, {1:'pi0805',2:'pi2305'}[user], start, start+timedelta(seconds=60))).fetchone()[0]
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
                (user, device or {1:'pi0805',2:'pi2305'}[user], stamp, lat, accuracy))

    def get(self, path, headers=None):
        return self.client.get(path, headers=headers or self.headers)

    def test_synthetic_index_upgrade_preserves_history_and_matches_fresh_schema(self):
        ride, start = self.ride()
        self.point(ride, start)
        self.ride(offset=120)
        migration = Path(__file__).resolve().parents[2] / 'postgres/sql/history-synthetic-index.sql'
        definition = "SELECT pg_get_indexdef('app.gps_points_synthetic_session'::regclass)"
        with psycopg.connect(self.dsn, autocommit=True) as db:
            fresh = db.execute(definition).fetchone()[0]
            # Recreate the pre-upgrade state in this test's disposable database.
            db.execute('DROP INDEX app.gps_points_synthetic_session')
            before = self.get('/v1/history').json['sessions']
            self.assertEqual([row['synthetic'] for row in before], [False, True])
            for _ in range(2):
                db.execute(migration.read_text())
                self.assertEqual(db.execute(definition).fetchone()[0], fresh)
                self.assertEqual(self.get('/v1/history').json['sessions'], before)

    def test_history_bounds_preserve_samples_on_both_fractional_millisecond_edges(self):
        ride, start = self.ride()
        start = start.replace(microsecond=123800)
        stop = start + timedelta(seconds=60, microseconds=400)
        with psycopg.connect(self.dsn) as db:
            db.execute('UPDATE app.sessions SET started_at=%s, stopped_at=%s WHERE session_id=%s',
                       (start, stop, ride))
        for stamp in (start, stop):
            self.point(ride, stamp)
        listed = self.get('/v1/history').json['sessions'][0]
        route = self.get('/v1/history/' + ride + '/points').json
        self.assertEqual(listed, route['session'])
        self.assertEqual([listed['started_at_ms'], listed['stopped_at_ms']],
                         [p['time_ms'] for p in route['points']])
        control = self.get('/v1/session').json['session']
        for key in ('started_at_ms', 'stopped_at_ms'):
            self.assertIs(type(control[key]), int)
            self.assertEqual(control[key], round(listed[key]))

    def test_legacy_id_is_readable_as_data_and_cannot_change_the_rider_or_path(self):
        legacy = 'old/a+서울?x=1&limit=3#☀'
        ride, start = self.ride()
        with psycopg.connect(self.dsn) as db:
            db.execute("UPDATE app.sessions SET session_id=%s WHERE session_id=%s", (legacy, ride))
        for second in (0, 1):
            self.point(legacy, start + timedelta(seconds=second))
        url = '/v1/history/points?' + urlencode({'session_id': legacy, 'limit': 1})
        first = self.get(url)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json['session']['id'], legacy)
        self.assertTrue(first.json['more'])
        last = self.get(url + '&cursor=' + first.json['next_cursor'])
        self.assertEqual(last.status_code, 200, last.text)
        self.assertEqual(len(last.json['points']), 1)
        self.assertNotEqual(first.json['points'][0]['id'], last.json['points'][0]['id'])
        self.assertEqual(self.get(url, {'Authorization': 'Bearer google-two'}).status_code, 404)
        self.assertEqual(self.get(url, {'Authorization': 'Bearer ' + 't'*64}).status_code, 401)
        self.assertEqual(self.client.post(url, headers=self.headers, json={}).status_code, 405)
        for query in ('', '?session_id=', '?session_id=x&session_id=y', '?session_id=%00',
                      '?' + urlencode({'session_id': '한'*171})):
            self.assertEqual(self.get('/v1/history/points' + query).status_code, 400, query)
        self.assertEqual(self.get('/v1/history/' + ride + '/points?session_id=x').status_code, 400)

    def test_ride_snapshot_excludes_a_batch_in_flight_when_page_one_was_read(self):
        ride, start = self.ride()
        first_id = self.raw(ride, start, 10)
        last_id = self.raw(ride, start + timedelta(seconds=4), 12)
        url = '/v1/history/' + ride + '/points'
        with psycopg.connect(self.dsn) as writer:
            # The phone has allocated an ID and receipt time, but has not committed.
            writer.execute("""INSERT INTO app.gps_points
                (source_session_id,user_id,device,point_time,is_raw,lat,lon,horizontal_accuracy_m,details)
                VALUES('delayed',1,'iphone08',%s,true,37.66,126.76,3,'{"synthetic":true}')""",
                (start + timedelta(seconds=2),))
            first = self.get(url+'?limit=1').json
            self.assertEqual(first['points'][0]['id'], str(first_id))
            self.assertFalse(first['session']['synthetic'])
        last = self.get(url + '?cursor=' + first['next_cursor']).json
        self.assertEqual(last['session'], first['session'])
        self.assertEqual([p['id'] for p in last['points']], [str(last_id)])
        self.assertEqual(last['source'], 'pi0805')
        refreshed = self.get(url).json
        self.assertTrue(refreshed['session']['synthetic'])
        self.assertEqual(refreshed['source'], 'iphone')
        self.assertEqual([p['lat'] for p in refreshed['points']], [37.66])

    def test_maximum_escaped_id_and_an_older_four_field_cursor_can_continue(self):
        legacy = '\x01' * 512
        self.ride(offset=-100)
        ride, start = self.ride()
        with psycopg.connect(self.dsn) as db:
            db.execute('UPDATE app.sessions SET session_id=%s WHERE session_id=%s', (legacy, ride))
        first = self.raw(legacy, start, 10)
        last = self.raw(legacy, start + timedelta(seconds=1), 12)
        listing = self.get('/v1/history?limit=1').json
        self.assertEqual(self.get('/v1/history?cursor=' + listing['next_cursor']).status_code, 200)
        path = '/v1/history/points?' + urlencode({'session_id': legacy, 'limit': 1})
        page = self.get(path).json
        old = encode_cursor(['history-points', 1, legacy], [
            start.isoformat(), str(first), datetime.now(timezone.utc).isoformat(), 'pi0805'])
        for cursor in (old, page['next_cursor']):
            result = self.get(path + '&cursor=' + cursor)
            self.assertEqual(result.status_code, 200, result.text[:200])
            self.assertEqual([p['id'] for p in result.json['points']], [str(last)])

    def test_invalid_inference_cannot_hide_a_good_measurement_or_break_a_page(self):
        ride, start = self.ride()
        a = self.raw(ride, start, 10)
        b = self.raw(ride, start + timedelta(seconds=2), 12)
        self.matched(start + timedelta(seconds=40), 37.66, a, b)
        with psycopg.connect(self.dsn) as db:
            db.execute("""INSERT INTO app.gps_points
                (source_session_id,user_id,device,point_time,is_raw,lat,lon,details)
                VALUES ('other',1,'pi0805',%s,false,37.66,126.76,
                           jsonb_build_object('after_row',%s::bigint,'before_row',%s::bigint)),
                       ('test',1,'pi0805',%s,false,37.66,126.76,
                           jsonb_build_object('after_row','old','before_row',%s::bigint))""",
                (start, a, b, start, b))
        page = self.get('/v1/history/' + ride + '/points')
        self.assertEqual(page.status_code, 200, page.text)
        self.assertEqual([p['id'] for p in page.json['points']], [str(a), str(b)])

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
        self.assertTrue(first.json['session']['synthetic'])
        self.assertEqual(first.json['pauses'],[[(start+timedelta(seconds=10)).timestamp()*1000,
                                               (start+timedelta(seconds=20)).timestamp()*1000]])
        self.point(ride,start+timedelta(seconds=3)) # arrived after the route snapshot
        last=self.get(url+'?'+urlencode({'limit':2,'cursor':first.json['next_cursor']}))
        self.assertEqual(len(last.json['points']),1,last.text)
        self.assertEqual(last.json['snapshot_at_ms'],first.json['snapshot_at_ms'])
        self.assertEqual(last.json['session'], first.json['session'])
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

    def test_legacy_match_clipped_by_ride_or_pause_keeps_each_missing_endpoint(self):
        ride, start = self.ride()
        origin = start.replace(microsecond=0)

        def at(seconds, micros=0):
            return origin + timedelta(seconds=seconds, microseconds=micros)

        with psycopg.connect(self.dsn) as db:
            db.execute("""UPDATE app.sessions SET started_at=%s, stopped_at=%s,
                pauses=tstzmultirange(tstzrange(%s,%s,'[)')) WHERE session_id=%s""",
                (at(0, 300), at(30, 800), at(10, 800), at(20, 300), ride))
        # The old matcher rounded the four outer points outside recording.
        # A third pair inside the ride still has both of its rounded endpoints.
        a, b, c, d, e, f = [self.raw(ride, t, 10) for t in (
            at(0, 300), at(10, 700), at(20, 300), at(23, 400), at(26, 700), at(30, 800))]
        for left, right, times in (
                (a, b, [at(0), at(5), at(10, 1000)]),
                (c, d, [at(20), at(22), at(23)]),
                (d, e, [at(23), at(26, 1000)]),
                (e, f, [at(26, 1000), at(29), at(30, 1000)])):
            for stamp in times:
                self.matched(stamp, 37.6501, left, right)

        url = '/v1/history/' + ride + '/points'
        points = self.get(url).json['points']
        self.assertEqual([p['id'] for p in points if not p['matched']], list(map(str, (a, b, c, f))))
        self.assertEqual([p['time_ms'] for p in points], [t.timestamp() * 1000 for t in (
            at(0, 300), at(5), at(10, 700), at(20, 300), at(22), at(23), at(23),
            at(26, 1000), at(26, 1000), at(29), at(30, 800))])
        page = self.get(url + '?limit=2').json
        rest = self.get(url + '?cursor=' + page['next_cursor']).json
        self.assertEqual(page['points'] + rest['points'], points)

    def test_pi_fills_times_the_phone_does_not_cover(self):
        ride, start = self.ride()
        at = lambda second: start + timedelta(seconds=second)
        for second in (0, 1, 2, 40):
            self.point(ride, at(second), device='iphone08', lat=37.60)
        for second in (1, 6, 7, 20, 21, 35, 36, 41):
            self.point(ride, at(second), lat=37.70)
        page = self.get('/v1/history/'+ride+'/points').json
        self.assertEqual(page['source'], 'iphone')
        self.assertEqual([(round((p['time_ms']-start.timestamp()*1000)/1000), p['lat']) for p in page['points']],
                         [(0, 37.60), (1, 37.60), (2, 37.60), (20, 37.70), (21, 37.70), (40, 37.60)])
        first = self.get('/v1/history/'+ride+'/points?limit=4').json
        rest = self.get('/v1/history/'+ride+'/points?'+urlencode({'limit': 4, 'cursor': first['next_cursor']})).json
        self.assertEqual(len(first['points'])+len(rest['points']), 6)

    def test_inference_cannot_overwrite_a_gap_filled_by_the_other_receiver(self):
        for index, (outer, inner) in enumerate((('iphone08', 'pi0805'), ('pi0805', 'iphone08'))):
            with self.subTest(outer=outer):
                ride, start = self.ride(offset=100 * index)
                for second, device in ((0, outer), (20, outer), (10, inner)):
                    self.point(ride, start + timedelta(seconds=second), device=device)
                with psycopg.connect(self.dsn) as db:
                    a, b = db.execute("""SELECT min(point_id), max(point_id) FROM app.gps_points
                        WHERE session_id=%s AND device=%s""", (ride, outer)).fetchone()
                for second in (0, 10, 20):
                    self.matched(start + timedelta(seconds=second), 37.6501, a, b, device=outer)
                url = '/v1/history/' + ride + '/points'
                first = self.get(url + '?limit=2').json
                last = self.get(url + '?cursor=' + first['next_cursor']).json
                points = first['points'] + last['points']
                self.assertEqual([(round(p['time_ms'] - start.timestamp()*1000), p['matched']) for p in points],
                                 [(0, False), (10000, False), (20000, False)])

    def test_old_match_across_a_pause_keeps_both_original_fixes(self):
        ride, start = self.ride(paused=True)
        before, after = (start + timedelta(seconds=s) for s in (9, 20))
        a = self.raw(ride, before, 10)
        b = self.raw(ride, after, 12)
        for stamp in (before, after):
            self.matched(stamp, 37.66, a, b)
        points = self.get('/v1/history/' + ride + '/points').json['points']
        self.assertEqual([(p['id'], p['matched']) for p in points], [(str(a), False), (str(b), False)])

    def test_phone_before_a_short_pause_cannot_replace_the_first_pi_fix_after_resume(self):
        ride, start = self.ride()
        resume = start + timedelta(seconds=4)
        with psycopg.connect(self.dsn) as db:
            db.execute("UPDATE app.sessions SET pauses=tstzmultirange(tstzrange(%s,%s,'[)')) WHERE session_id=%s",
                       (start + timedelta(seconds=2), resume, ride))
        self.point(ride, start, device='iphone08')
        pi = self.raw(ride, resume, 12)
        page = self.get('/v1/history/' + ride + '/points').json
        self.assertEqual(len(page['points']), 2)
        self.assertEqual(page['points'][-1]['id'], str(pi))

    def test_reversed_match_does_not_hide_the_measured_fixes(self):
        ride, start = self.ride()
        a = self.raw(ride, start, 10)
        b = self.raw(ride, start + timedelta(seconds=2), 12)
        self.matched(start + timedelta(seconds=1), 37.66, b, a)
        page = self.get('/v1/history/' + ride + '/points')
        self.assertEqual(page.status_code, 200, page.text)
        self.assertEqual([p['id'] for p in page.json['points']], [str(a), str(b)])

    def test_match_inherits_the_synthetic_flag_of_either_endpoint(self):
        ride, start = self.ride()
        a = self.raw(ride, start, 10)
        b = self.raw(ride, start + timedelta(seconds=2), 12)
        self.matched(start + timedelta(seconds=1), 37.66, a, b)
        with psycopg.connect(self.dsn) as db:
            db.execute("""UPDATE app.gps_points SET details='{"synthetic":true}' WHERE point_id=%s""", (b,))
        page = self.get('/v1/history/' + ride + '/points').json
        self.assertTrue(page['session']['synthetic'])
        # The only inference is an interior point. It inherits the second
        # fix's flag without hiding either original measurement.
        self.assertEqual([(p['matched'], p['synthetic']) for p in page['points']],
                         [(False, False), (True, True), (False, True)])

    def test_paging_keeps_both_sides_of_matches_and_phone_coverage_at_an_hour_boundary(self):
        ride, start = self.ride(offset=-7200)
        at = lambda seconds: start + timedelta(seconds=seconds)
        with psycopg.connect(self.dsn) as db:
            db.execute('UPDATE app.sessions SET stopped_at=%s WHERE session_id=%s', (at(7200), ride))
        a = self.raw(ride, at(3599), 10)
        b = self.raw(ride, at(3719), 12)
        for second in (3599, 3600, 3719):
            self.matched(at(second), 37.6501, a, b)
        # Old paths across outages beyond the matcher's two-minute limit
        # must not change which fixes appear on either page.
        c = self.raw(ride, at(6900), 10)
        self.matched(at(5200), 37.6502, b, c)
        url = '/v1/history/' + ride + '/points'
        first = self.get(url + '?limit=2').json
        last = self.get(url + '?cursor=' + first['next_cursor']).json
        self.assertEqual([p['matched'] for p in first['points']], [True, True])
        self.assertEqual([p['matched'] for p in last['points']], [True, False])
        self.assertEqual(last['points'][-1]['id'], str(c))
        self.assertFalse(last['more'])
        # The phone fix is outside the first hour plus two minutes but is
        # close enough to b to invalidate the match back in the first hour.
        self.point(ride, at(3724), device='iphone08')
        fresh = self.get(url).json['points']
        self.assertEqual([round(p['time_ms'] / 1000 - start.timestamp()) for p in fresh], [3599, 3724, 6900])
        self.assertEqual(fresh[0]['id'], str(a))

    def test_long_two_source_ride_loads_within_the_api_statement_timeout(self):
        # Three hours of 1 Hz measurements with two matched endpoints per pair.
        start = datetime.now(timezone.utc) - timedelta(hours=4)
        with psycopg.connect(self.dsn) as db:
            # The Pi also recorded other rides. With just one session, the
            # planner never encountered the repeated source/time index scan.
            db.execute("""INSERT INTO app.sessions(user_id,device,started_at,stopped_at)
                SELECT 1,'pi0805',%s - n * interval '1 day',%s - n * interval '1 day' + interval '4 hours'
                FROM generate_series(1,3) n""", (start, start))
            db.execute("""INSERT INTO app.gps_points
                (source_session_id,user_id,device,is_raw,point_time,lat,lon,satellites_used,fix_quality)
                SELECT 'pi0805',1,'pi0805',true,started_at + n * interval '1 second',37,127,8,1
                FROM app.sessions CROSS JOIN generate_series(0,14399) n""")
            ride = db.execute("""INSERT INTO app.sessions(user_id,device,started_at,stopped_at)
                VALUES (1,'pi0805',%s,%s) RETURNING session_id""",
                (start, start + timedelta(hours=3))).fetchone()[0]
            db.execute("""INSERT INTO app.gps_points
                (source_session_id,user_id,device,is_raw,point_time,lat,lon,
                 satellites_used,fix_quality,horizontal_accuracy_m)
                SELECT device,1,device,true,%s + n * interval '1 second',37,127,
                    CASE WHEN device='pi0805' THEN 8 END,
                    CASE WHEN device='pi0805' THEN 1 END,
                    CASE WHEN device='iphone08' THEN 3 END
                FROM generate_series(0,10800) n CROSS JOIN (VALUES ('pi0805'),('iphone08')) d(device)
                WHERE device='pi0805' OR n < 9000""", (start,))
            db.execute("""WITH pairs AS (
                    SELECT point_id a, lead(point_id) OVER w b, point_time, device
                    FROM app.gps_points WHERE session_id=%s
                    WINDOW w AS (PARTITION BY device ORDER BY point_time))
                INSERT INTO app.gps_points
                    (source_session_id,user_id,device,is_raw,point_time,lat,lon,details)
                SELECT device,1,device,false,point_time + n * interval '1 second',37,127,
                       jsonb_build_object('after_row',a,'before_row',b)
                FROM pairs CROSS JOIN generate_series(0,1) n WHERE b IS NOT NULL""", (ride,))
            db.execute('ANALYZE app.gps_points')
        url = '/v1/history/' + ride + '/points'
        first = self.get(url)
        self.assertEqual(first.status_code, 200, first.text[:200])
        self.assertEqual(len(first.json['points']), 2000)
        self.assertTrue(first.json['more'])
        second = self.get(url + '?' + urlencode({'cursor': first.json['next_cursor']}))
        self.assertEqual(second.status_code, 200, second.text[:200])
        self.assertNotEqual(first.json['points'][-1]['id'], second.json['points'][0]['id'])
        self.assertEqual(first.json['points'][-1]['time_ms'], second.json['points'][0]['time_ms'])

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
