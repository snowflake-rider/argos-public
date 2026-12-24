import io
import json
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from argos_gps.team import Team, gpsd_fix
from argos_gps.server import create_server


class TeamTests(unittest.TestCase):
    def setUp(self):
        self.now = 100
        gps = patch('argos_gps.team.gpsd_state', return_value=dict(
            stale=False, fix_valid=True, position=dict(lat=37.5, lon=126.9), sample_age_s=1))
        self.gps = gps.start()
        self.addCleanup(gps.stop)
        self.team = Team(dict(peer_id='rider2', peer_name='Rider 2',
                              peer_url='http://127.0.0.1', peer_token='peer-secret'),
                         clock=lambda: self.now)

    def update(self, enabled, sequence):
        return self.team.update(dict(enabled=enabled, sequence=sequence, session='test-session'))

    def test_position_is_shared_without_a_phone_lease(self):
        self.assertFalse(self.team.enabled())
        self.assertEqual(self.team.position(), dict(sharing=True, position=dict(lat=37.5, lon=126.9), sample_age_s=1))
        self.update(True, 1)
        self.now += 15
        self.assertFalse(self.team.enabled())
        self.assertIsNotNone(self.team.position()['position'])

    def test_late_enable_cannot_undo_off(self):
        self.update(False, 2)
        self.update(True, 1)
        self.assertFalse(self.team.enabled())
        self.update(True, 3)
        self.assertTrue(self.team.enabled())

    def test_long_running_pi_can_accept_new_launches_and_still_reject_recent_replays(self):
        for n in range(128):
            self.team.update(dict(session=f'launch-{n}', sequence=1, enabled=True))
        with self.assertRaises(ValueError):
            self.update(True, 1)
        self.now += 60
        self.team.update(dict(session='launch-0', sequence=3, enabled=False))
        self.assertTrue(self.update(True, 1)['enabled'])
        self.update(False, 2)
        self.assertFalse(self.team.update(dict(session='launch-0', sequence=2, enabled=True))['enabled'])
        self.assertFalse(self.update(True, 1)['enabled'])
        self.assertLessEqual(len(self.team.sequences), 128)

    def test_invalid_stale_missing_gps_never_published(self):
        self.update(True, 1)
        for changed in [dict(stale=True), dict(fix_valid=False),
                        dict(sample_age_s=-1), dict(sample_age_s=4), dict(sample_age_s=float('nan')),
                        dict(position=dict(lat=91, lon=0)), dict(position=None)]:
            original = self.gps.return_value.copy()
            self.gps.return_value.update(changed)
            self.assertIsNone(self.team.position()['position'])
            self.gps.return_value = original

    def test_viewer_needs_a_lease_and_peer_age_includes_request_time(self):
        self.team.opener = Mock()
        self.assertEqual(self.team.snapshot()['members'], [])
        self.team.opener.open.assert_not_called()
        self.update(True, 1)
        for sharing, status in [(False, 'not_sharing'), (True, 'live')]:
            self.team.opener.open.return_value = io.BytesIO(json.dumps(dict(sharing=sharing,
                    position=dict(lat=37, lon=127), sample_age_s=1)).encode())
            member = self.team.snapshot()['members'][0]
            self.assertEqual(member['status'], status)
            self.assertEqual(member['position'] is not None, sharing)

    def test_peer_age_must_be_valid_both_before_and_after_the_request(self):
        self.team.opener = Mock()
        self.update(True, 1)
        for age, expected in [(-0.1, None), (2.9, None), (1, 1.25), (10**400, None)]:
            def fetch(*args, **kwargs):
                self.now += 0.25
                return io.BytesIO(json.dumps(dict(sharing=True, sample_age_s=age,
                    position=dict(lat=37, lon=127, extra='ignored'))).encode())
            with self.subTest(age=age):
                self.team.opener.open.side_effect = fetch
                member = self.team.snapshot()['members'][0]
                self.assertEqual(member['sample_age_s'], expected)
                self.assertEqual(member['position'], dict(lat=37, lon=127) if expected else None)

    def test_unreadable_peer_reports_do_not_break_the_phone_response(self):
        self.team.opener = Mock()
        self.update(True, 1)
        for raw in [b'['*1200 + b']'*1200, b'{}', b'{"sharing":1}',
                    json.dumps(dict(sharing=True, sample_age_s=1, position=dict(lat=10**400, lon=1))).encode()]:
            self.team.opener.open.return_value = io.BytesIO(raw)
            member = self.team.snapshot()['members'][0]
            self.assertIsNone(member['position'])
            self.assertNotEqual(member['status'], 'not_sharing')

    def test_scoped_credentials_and_mutation_validation(self):
        server = create_server(port=0, token='owner-secret', team=self.team)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f'http://127.0.0.1:{server.server_port}'
        def request(path, token, body=None, method=None):
            return urlopen(Request(base+path, headers={'Authorization': 'Bearer '+token},
                          data=json.dumps(body).encode() if body is not None else None, method=method), timeout=3)
        try:
            for path, token, body, code in [('/v1/team', 'peer-secret', None, 401),
                    ('/v1/state', 'peer-secret', None, 401),
                    ('/v1/team/position', 'owner-secret', None, 401),
                    ('/v1/team', 'peer-secret', dict(enabled=True), 401),
                    ('/v1/team', 'owner-secret', dict(enabled='yes'), 400)]:
                with self.assertRaises(HTTPError) as error:
                    request(path, token, body)
                self.assertEqual(error.exception.code, code)
                error.exception.close()
            with request('/v1/team', 'owner-secret', dict(enabled=True, session='phone', sequence=1)) as reply:
                self.assertTrue(json.load(reply)['enabled'])
            with request('/v1/team/position', 'peer-secret') as reply:
                self.assertEqual(reply.headers['Cache-Control'], 'no-store')
                self.assertIsNotNone(json.load(reply)['position'])
        finally:
            server.shutdown(); server.server_close(); thread.join()


class GPSDTeamTests(unittest.TestCase):
    def test_gpsd_source_rejects_stale_ambiguous_and_invalid_fixes(self):
        point = dict(time='2026-10-10T00:00:00Z', mode=3, lat=37.5, lon=127)
        now = 1791590401
        self.assertTrue(gpsd_fix(dict(class_='unused'), now)['stale'])
        def report(points):
            return {'class': 'POLL', 'tpv': points}
        self.assertFalse(gpsd_fix(report([point]), now)['stale'])
        self.assertTrue(gpsd_fix(report([point]), now+4)['stale'])
        self.assertTrue(gpsd_fix(report([point, point]), now)['stale'])
        for change in [dict(mode=1), dict(time=None), dict(lat=None), dict(lon=181)]:
            self.assertTrue(gpsd_fix(report([dict(point, **change)]), now)['stale'])
