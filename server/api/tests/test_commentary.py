from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import Mock, patch

from argos_api import commentary
from argos_api.app import create_app


NOW = datetime(2026, 10, 12, 3, 0, tzinfo=timezone.utc)
LAT_PER_M = 1 / 110540


def fix(seconds_ago, north_m, speed_kmh=None, east_m=0):
    return dict(t=NOW - timedelta(seconds=seconds_ago), lat=37.5 + north_m * LAT_PER_M,
                lon=127.0 + east_m / (111320 * 0.79335), speed_kmh=speed_kmh)


def ride(start_m, end_m, speed_kmh=None):
    """A rider heading north from start_m (25 s ago) to end_m (now)."""
    return [fix(25, start_m, speed_kmh), fix(1, end_m, speed_kmh)]


class FactsTests(unittest.TestCase):
    def test_side_gap_and_speeds(self):
        found = commentary.facts(ride(0, 150, 22), ride(100, 190, 14), NOW)
        self.assertEqual(found, dict(gap_m=40, where='ahead', my_speed_kmh=22, other_speed_kmh=14))
        self.assertEqual(commentary.line('KHS', found), 'KHS, 앞쪽 40미터, 시속 14킬로미터. 나는 시속 22킬로미터.')
        self.assertEqual(commentary.facts(ride(100, 250), ride(0, 100), NOW)['where'], 'behind')
        # On a parallel road, level with the caller.
        self.assertEqual(commentary.facts(ride(0, 150), [fix(1, 152, east_m=80)], NOW)['where'], 'beside')
        # Speed falls back to distance over time: 144 m in 24 s.
        self.assertEqual(commentary.facts(ride(0, 144), ride(10, 154), NOW)['my_speed_kmh'], 22)

    def test_standing_caller_gets_a_compass_side(self):
        found = commentary.facts(ride(0, 0, 0), [fix(1, 1500, east_m=1500)], NOW)
        self.assertEqual((found['where'], found['gap_m'], found['other_speed_kmh']), ('NE', 2121, None))
        self.assertEqual(commentary.line('KHS', found), 'KHS, 북동쪽 2.1킬로미터. 나는 시속 0킬로미터.')
        self.assertEqual(commentary.facts([fix(1, 0)], [fix(1, -30)], NOW, uwb_m=27.6),
                         dict(gap_m=28, where='S', my_speed_kmh=None, other_speed_kmh=None))

    def test_stale_or_missing_fixes(self):
        self.assertIsNone(commentary.facts(ride(0, 150), [fix(40, 0)], NOW))
        self.assertIsNone(commentary.facts([], ride(0, 150), NOW))

    def test_heading_and_derived_speed_do_not_jump_between_receivers_or_pi_boots(self):
        me = dict(fix(1, 0), device='pi0805', source_session_id='current')
        other = [fix(1, 40)]
        for device, source in [('iphone08', 'iphone'), ('pi0805', 'old')]:
            before = dict(fix(21, -1000), device=device, source_session_id=source)
            found = commentary.facts([before, me], other, NOW)
            self.assertEqual(found['where'], 'N')
            self.assertIsNone(found['my_speed_kmh'])
        earlier = dict(fix(21, -100), device='pi0805', source_session_id='current')
        found = commentary.facts([earlier, before, me], other, NOW)
        self.assertEqual((found['where'], found['my_speed_kmh']), ('ahead', 18))

    def test_relative_gap_across_the_date_line_uses_the_short_arc(self):
        me = dict(fix(1, 0), lat=0, lon=179.9999)
        other = dict(me, lon=-179.9999)
        found = commentary.facts([me], [other], NOW)
        self.assertEqual((found['gap_m'], found['where']), (22, 'E'))


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.store, identity = Mock(), Mock()
        identity.verify.return_value = 'rider@example.com'
        self.store.rider_for_email.return_value = {'user_id': 1, 'userpi': 'pi0805'}
        self.client = create_app(self.store, 'a' * 64, identity).test_client()
        self.store.recent_fixes.return_value = (
            [dict(row, user_id=1, username='LJH') for row in ride(0, 150, 22)]
            + [dict(row, user_id=2, username='KHS') for row in ride(100, 190, 14)])

    def post(self, body):
        with patch('argos_api.app.datetime', Mock(now=Mock(return_value=NOW))):
            return self.client.post('/v1/commentary', json=body, headers={'Authorization': 'Bearer google-token'})

    def test_sentence_about_the_other_rider(self):
        reply = self.post({'uwb_m': 12})
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(reply.json['line'], 'KHS, 앞쪽 12미터, 시속 14킬로미터. 나는 시속 22킬로미터.')
        self.assertEqual(reply.json['facts']['where'], 'ahead')
        # Rider 2 hears about rider 1.
        self.store.rider_for_email.return_value = {'user_id': 2, 'userpi': 'pi2305'}
        self.assertEqual(self.post({}).json['line'], 'LJH, 뒤쪽 40미터, 시속 22킬로미터. 나는 시속 14킬로미터.')

    def test_team_gives_the_other_riders_newest_fix(self):
        with patch('argos_api.app.datetime', Mock(now=Mock(return_value=NOW))):
            reply = self.client.get('/v1/team', headers={'Authorization': 'Bearer google-token'})
        newest = ride(100, 190, 14)[-1]
        self.assertEqual(reply.json, {'members': [{'id': 'rider2', 'name': 'KHS',
            'position': {'lat': newest['lat'], 'lon': newest['lon']},
            'sample_age_s': (NOW - newest['t']).total_seconds()}]})
        self.store.recent_fixes.return_value = [
            dict(fix(1, 0), user_id=1, username='LJH'),
            dict(user_id=2, username='KHS', t=None, lat=None, lon=None, speed_kmh=None)]
        reply = self.client.get('/v1/team', headers={'Authorization': 'Bearer google-token'})
        self.assertEqual(reply.json['members'], [{'id': 'rider2', 'name': 'KHS', 'position': None, 'sample_age_s': None}])

    def test_no_position_for_the_other_rider(self):
        # The outer join yields a row of NULLs for a rider without recent fixes.
        self.store.recent_fixes.return_value = [
            dict(fix(1, 0), user_id=1, username='LJH'),
            dict(user_id=2, username='KHS', t=None, lat=None, lon=None, speed_kmh=None)]
        self.assertEqual(self.post({}).json, {'line': None, 'facts': None})

    def test_slow_team_query_cannot_freeze_the_age_or_publish_an_expired_fix(self):
        clock = Mock(now=Mock(return_value=NOW))

        def wait_for_rows(seconds):
            clock.now.return_value = NOW + timedelta(seconds=2)
            return [dict(fix(14, 0), user_id=2, username='KHS')]

        self.store.recent_fixes.side_effect = wait_for_rows
        with patch('argos_api.app.datetime', clock):
            member = self.client.get('/v1/team', headers={'Authorization': 'Bearer google-token'}).json['members'][0]
        self.assertIsNone(member['position'])
        self.assertIsNone(member['sample_age_s'])

    def test_validation_and_identity(self):
        for body in ({'uwb_m': -1}, {'uwb_m': '3'}, {'uwb_m': 501}, {'uwb_m': 10**400}, {'user_id': 2}, []):
            with self.subTest(body=body):
                self.assertEqual(self.post(body).status_code, 400)
        self.assertEqual(self.client.get('/v1/commentary', headers={'Authorization': 'Bearer g'}).status_code, 405)
        self.store.rider_for_email.return_value = None
        self.assertEqual(self.post({}).status_code, 403)


if __name__ == '__main__':
    unittest.main()
