"""The voice endpoint must stay scoped to an unchanged, owned active ride."""
import base64
from contextlib import nullcontext
from datetime import datetime, timezone
import unittest
from unittest.mock import Mock, patch

from argos_api.app import create_app
from argos_api.google_auth import InvalidIdentity
from argos_api.narration import SynthesisError
from argos_api.sessions import Sessions


SESSION = '8ec63d7b-dbcf-46b0-b973-6eec51d73e99'
RIDER = {'user_id': 1, 'userpi': 'pi0805'}
AUTH = {'Authorization': 'Bearer google-token'}
BODY = dict(session_id=SESSION, distance_m=5200, moving_seconds=1200,
            current_speed_kmh=18, max_speed_kmh=28)


class NarrationEndpointTests(unittest.TestCase):
    def setUp(self):
        self.store = Mock()
        self.store.rider_for_email.return_value = RIDER
        self.identity = Mock()
        self.identity.verify.return_value = 'rider@example.com'
        self.active_patch = patch('argos_api.app.Sessions.active')
        self.active = self.active_patch.start()
        self.addCleanup(self.active_patch.stop)
        self.snapshot = dict(id=SESSION, revision=2, status='recording')
        self.active.return_value = self.snapshot
        self.speech_patch = patch('argos_api.app.narration.synthesize', return_value=b'validated-wav')
        self.speech = self.speech_patch.start()
        self.addCleanup(self.speech_patch.stop)
        self.client = create_app(self.store, 'a' * 64, self.identity).test_client()

    def post(self, body=None, path='/v1/session/narration'):
        return self.client.post(path, headers=AUTH, json=BODY if body is None else body)

    def test_summary_and_audio_belong_to_the_signed_in_rider(self):
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['session_id'], SESSION)
        self.assertEqual(base64.b64decode(response.json['audio_wav_base64']), b'validated-wav')
        self.assertTrue(response.json['line'])
        self.speech.assert_called_once_with(response.json['line'])
        self.assertEqual(self.active.call_count, 2)
        self.active.assert_called_with(RIDER, SESSION)
        self.assertEqual(response.headers['Cache-Control'], 'no-store')

    def test_unknown_finished_or_other_riders_session_never_synthesizes(self):
        self.active.return_value = None
        response = self.post()
        self.assertEqual(response.status_code, 409)
        self.speech.assert_not_called()

    def test_changed_session_discards_audio_after_synthesis(self):
        for after in (None, dict(self.snapshot, revision=3, status='paused')):
            with self.subTest(after=after):
                self.active.side_effect = [self.snapshot, after]
                response = self.post()
                self.assertEqual(response.status_code, 409)
                self.assertNotIn('audio_wav_base64', response.json)

    def test_paused_session_omits_current_speed_even_if_client_sent_one(self):
        self.active.return_value = dict(self.snapshot, status='paused')
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('현재 속도', response.json['line'])

    def test_authentication_happens_before_session_or_synthesis(self):
        self.identity.verify.side_effect = InvalidIdentity()
        response = self.post()
        self.assertEqual(response.status_code, 401)
        self.active.assert_not_called()
        self.speech.assert_not_called()

    def test_synthesis_errors_are_bounded_http_errors_without_audio(self):
        for code in (502, 503, 504):
            with self.subTest(code=code):
                self.speech.side_effect = SynthesisError('Voice synthesis is unavailable.', code)
                response = self.post()
                self.assertEqual(response.status_code, code)
                self.assertEqual(response.json['error']['code'], 'narration_unavailable')
                self.assertNotIn('audio_wav_base64', response.json)
                if code == 503:
                    self.assertEqual(response.headers['Retry-After'], '5')

    def test_caller_cannot_supply_another_rider_or_arbitrary_text(self):
        for key, value in (('user_id', 2), ('text', 'read arbitrary text'), ('voice', 'other')):
            with self.subTest(key=key):
                response = self.post(dict(BODY, **{key: value}))
                self.assertEqual(response.status_code, 400)
        self.active.assert_not_called()
        self.speech.assert_not_called()

    def test_invalid_metrics_and_query_are_rejected_before_inference(self):
        for body in (dict(BODY, current_speed_kmh=True), dict(BODY, moving_seconds=-1),
                     dict(BODY, distance_m=float('nan')), dict(BODY, session_id='foreign')):
            self.assertEqual(self.post(body).status_code, 400)
        self.assertEqual(self.post(path='/v1/session/narration?user_id=2').status_code, 400)
        self.assertEqual(self.post({'text': 'a' * 5000}).status_code, 413)
        self.active.assert_not_called()
        self.speech.assert_not_called()


class ActiveSessionReadTests(unittest.TestCase):
    def test_lookup_is_owned_bounded_and_does_not_use_write_connection(self):
        store, conn = Mock(), Mock()
        store.connection.return_value = nullcontext(conn)
        conn.execute.return_value.fetchone.return_value = dict(
            session_id=SESSION, device='pi0805', revision=2,
            started_at=datetime.now(timezone.utc), stopped_at=None, paused_at=None)
        result = Sessions(store).active(RIDER, SESSION)
        self.assertEqual(result['id'], SESSION)
        self.assertEqual(result['status'], 'recording')
        store.connection.assert_called_once_with()
        self.assertEqual(conn.execute.call_count, 1)
        statement, parameters = conn.execute.call_args.args
        self.assertTrue(statement.startswith('SELECT'))
        self.assertIn('stopped_at IS NULL', statement)
        self.assertIn("interval '12 hours'", statement)
        self.assertEqual(parameters, (1, SESSION))

    def test_missing_session_is_none(self):
        store, conn = Mock(), Mock()
        store.connection.return_value = nullcontext(conn)
        conn.execute.return_value.fetchone.return_value = None
        self.assertIsNone(Sessions(store).active(RIDER, SESSION))
