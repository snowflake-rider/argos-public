"""Pure ride facts and the actual HTTP client against an isolated loopback server."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import struct
import threading
import time
import unittest
from unittest.mock import patch
import wave

from argos_api import narration


SESSION_ID = 'd20fc95e-38ca-4e65-a3d4-1586e3364f7c'
TOKEN = 'fake-test-token'


def metrics(**changes):
    result = dict(session_id=SESSION_ID, distance_m=2500, moving_seconds=754,
                  current_speed_kmh=20.3, max_speed_kmh=28.2)
    result.update(changes)
    return result


def wav(frames=6000, *, channels=1, rate=24000, width=2):
    out = io.BytesIO()
    with wave.open(out, 'wb') as audio:
        audio.setparams((channels, width, rate, 0, 'NONE', 'not compressed'))
        audio.writeframes(b'\x03' * (frames * channels * width))
    return out.getvalue()


def riff(*chunks):
    body = b'WAVE'
    for name, value in chunks:
        body += name + struct.pack('<I', len(value)) + value + (b'\x00' if len(value) % 2 else b'')
    return b'RIFF' + struct.pack('<I', len(body)) + body


FMT = struct.pack('<HHIIHH', 1, 1, 24000, 48000, 2, 16)
PCM = b'\x01\x00' * 6000


@contextmanager
def voice_server(body=None, *, status=200, headers=None, delay=0, chunk_delay=0):
    """No model, credentials or private endpoint: only a disposable HTTP fixture."""
    body = wav() if body is None else body
    recorded = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            recorded.append({'path': self.path, 'headers': self.headers,
                             'body': self.rfile.read(int(self.headers['Content-Length']))})
            try:
                time.sleep(delay)
                self.send_response(status)
                for name, value in (headers if headers is not None else
                                    [('Content-Length', str(len(body))), ('Content-Type', 'audio/wav')]):
                    self.send_header(name, value)
                self.send_header('Connection', 'close')
                self.end_headers()
                if chunk_delay:
                    for offset in range(0, len(body), 128):
                        self.wfile.write(body[offset:offset + 128])
                        self.wfile.flush()
                        time.sleep(chunk_delay)
                else:
                    self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_port}', recorded
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=1)


class MetricsTests(unittest.TestCase):
    def test_validate_and_normalize_without_mutating_input(self):
        original = metrics()
        result = narration.validate_payload(original)
        self.assertEqual(result, original)
        self.assertIsInstance(result['distance_m'], float)
        self.assertIsInstance(original['distance_m'], int)
        self.assertEqual(result['session_id'], SESSION_ID)

    def test_exact_fields_and_canonical_uuid(self):
        invalid = [None, [], 'metrics', {}, dict(metrics(), location='not a metric')]
        invalid.extend(dict(metrics(), session_id=value) for value in
                       (None, True, 123, '', 'ride', SESSION_ID.upper(), SESSION_ID.replace('-', ''),
                        '{' + SESSION_ID + '}'))
        for field in narration.FIELDS:
            invalid.append({k: v for k, v in metrics().items() if k != field})
        for body in invalid:
            with self.subTest(body=body), self.assertRaises(ValueError):
                narration.validate_payload(body)

    def test_invalid_numbers_never_become_facts(self):
        for field, high in narration.LIMITS.items():
            for value in (-0.01, high + 0.01, float('nan'), float('inf'), -float('inf'),
                          True, False, '0', [], {}, 10 ** 10000):
                with self.subTest(field=field, kind=type(value)), self.assertRaises(ValueError):
                    narration.validate_payload(dict(metrics(), **{field: value}))
            if field != 'current_speed_kmh':
                with self.subTest(field=field), self.assertRaises(ValueError):
                    narration.validate_payload(dict(metrics(), **{field: None}))

    def test_all_bounds_and_null_speed_are_valid(self):
        for field, high in narration.LIMITS.items():
            for value in (0, high):
                self.assertEqual(narration.validate_payload(dict(metrics(), **{field: value}))[field], value)
        self.assertIsNone(narration.validate_payload(dict(metrics(), current_speed_kmh=None))['current_speed_kmh'])

    def test_friendly_summary_uses_only_current_metrics(self):
        self.assertEqual(narration.line(metrics(), 'recording'),
                         '지금까지 2.5킬로미터 달렸어. 움직인 시간은 12분 34초야. '
                         '현재 속도는 시속 20.3킬로미터야. 최고 속도는 시속 28.2킬로미터야.')
        self.assertNotIn(SESSION_ID, narration.line(metrics(), 'recording'))

    def test_unknown_and_paused_speed_are_not_reported_as_zero(self):
        unknown = narration.line(dict(metrics(), current_speed_kmh=None), 'recording')
        self.assertIn('지금 속도는 아직 확인할 수 없어.', unknown)
        self.assertNotIn('시속 0', unknown)
        paused = narration.line(metrics(), 'paused')
        self.assertIn('지금은 주행을 잠깐 쉬는 중이야.', paused)
        self.assertNotIn('20.3', paused)
        self.assertIn('28.2', paused)

    def test_zero_is_valid_and_rounding_does_not_create_bad_units(self):
        zero = {k: -0.0 for k in narration.LIMITS}
        zero['session_id'] = SESSION_ID
        self.assertEqual(narration.line(zero, 'recording'),
                         '지금까지 0미터 달렸어. 움직인 시간은 0초야. '
                         '현재 속도는 시속 0킬로미터야. 최고 속도는 시속 0킬로미터야.')
        cases = [(999.4, 59.99, '999미터', '59초'), (999.5, 60, '1킬로미터', '1분'),
                 (1000, 3599.99, '1킬로미터', '59분 59초'),
                 (1010, 3600, '1킬로미터', '1시간'),
                 (1234, 3661, '1.2킬로미터', '1시간 1분 1초')]
        for distance, seconds, expected_distance, expected_time in cases:
            with self.subTest(distance=distance, seconds=seconds):
                text = narration.line(dict(metrics(), distance_m=distance, moving_seconds=seconds), 'recording')
                self.assertIn(expected_distance, text)
                ending = '야' if expected_time.endswith('초') else '이야'
                self.assertIn(f'시간은 {expected_time}{ending}.', text)
                self.assertNotIn('60초', text)
                self.assertNotIn('-0', text)

    def test_summary_bounded_and_only_active_sessions(self):
        for status in ('recording', 'paused'):
            maximum = dict(narration.LIMITS, session_id=SESSION_ID)
            self.assertLess(len(narration.line(maximum, status)), 400)
        for status in (None, 'finished', 'stopped', True):
            with self.subTest(status=status), self.assertRaises(ValueError):
                narration.line(metrics(), status)


class WavTests(unittest.TestCase):
    def test_pcm_wav_and_metadata_chunks(self):
        for audio in (wav(), wav(frames=4801), wav(frames=2_880_000),
                      riff((b'JUNK', b'odd'), (b'fmt ', FMT), (b'data', PCM)),
                      riff((b'fmt ', FMT + b'\x00\x00'), (b'data', PCM))):
            self.assertIs(narration._validate_wav(audio), audio)

    def test_format_length_and_duration_must_match(self):
        audio = wav()
        invalid = [b'', b'not audio', b'RIFF' + b'\x00' * 100, audio[:-2], audio + b'junk',
                   audio[:4] + struct.pack('<I', len(audio)) + audio[8:],
                   audio.replace(b'RIFF', b'RIFX', 1), wav(channels=2), wav(rate=48000), wav(width=1),
                   wav(frames=0), wav(frames=4800), wav(frames=2_880_001),
                   riff((b'fmt ', FMT), (b'data', PCM[:-1])),
                   riff((b'fmt ', FMT), (b'data', PCM), (b'data', PCM)),
                   riff((b'fmt ', FMT), (b'fmt ', FMT), (b'data', PCM)),
                   riff((b'data', PCM), (b'fmt ', FMT)), riff((b'data', PCM)), riff((b'fmt ', FMT)),
                   riff((b'fmt ', b'\x03\x00' + FMT[2:]), (b'data', PCM)),
                   riff((b'fmt ', FMT + b'\x01\x00'), (b'data', PCM)),
                   riff((b'fmt ', FMT[:8] + struct.pack('<I', 24000) + FMT[12:]), (b'data', PCM))]
        for number, malformed in enumerate(invalid):
            with self.subTest(case=number), self.assertRaises(narration.SynthesisError) as caught:
                narration._validate_wav(malformed)
            self.assertEqual(caught.exception.status_code, 502)


class ClientTests(unittest.TestCase):
    def assert_failure(self, expected_status, *, body=b'private response', **options):
        with voice_server(body, **options) as (url, _):
            with self.assertRaises(narration.SynthesisError) as caught:
                narration.synthesize('시험 안내야.', url=url, token=TOKEN, timeout=1)
        self.assertEqual(caught.exception.status_code, expected_status)
        self.assertNotIn(url, str(caught.exception))
        self.assertNotIn(TOKEN, str(caught.exception))
        self.assertNotIn('private response', str(caught.exception))

    def test_real_http_contract_only_sends_text(self):
        text = narration.line(metrics(), 'recording')
        with voice_server() as (url, seen):
            self.assertEqual(narration.synthesize(text, url=url, token=TOKEN, timeout=1), wav())
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]['path'], '/synthesize')
        self.assertEqual(json.loads(seen[0]['body']), {'text': text})
        self.assertEqual(seen[0]['headers']['Authorization'], 'Bearer ' + TOKEN)
        self.assertEqual(seen[0]['headers']['Content-Type'], 'application/json')
        self.assertNotIn(SESSION_ID.encode(), seen[0]['body'])

    def test_environment_config_and_missing_length(self):
        with voice_server(headers=[]) as (url, seen), patch.dict('os.environ', {
                'ARGOS_TTS_URL': url + '/voice/', 'ARGOS_TTS_TOKEN': TOKEN}):
            self.assertEqual(narration.synthesize('  시험 안내야.  ', timeout=1), wav())
        self.assertEqual(seen[0]['path'], '/voice/synthesize')
        self.assertEqual(json.loads(seen[0]['body']), {'text': '시험 안내야.'})

    def test_busy_and_other_errors_are_safe(self):
        for status in (429, 503):
            self.assert_failure(503, status=status)
        self.assert_failure(504, status=504)
        for status in (201, 401, 403, 500, 502):
            self.assert_failure(502, status=status)

    def test_redirect_is_not_followed(self):
        with voice_server() as (redirect_url, redirected):
            self.assert_failure(502, status=302, headers=[('Location', redirect_url + '/synthesize')])
        self.assertEqual(redirected, [])

    def test_response_size_and_truncation_checks(self):
        for headers, body in [
                ([('Content-Length', str(narration.MAX_WAV_BYTES + 1))], b''),
                ([], b'x' * (narration.MAX_WAV_BYTES + 1)),
                ([('Content-Length', str(len(wav()) + 50))], wav()),
                ([('Content-Length', str(len(wav()) - 2))], wav()),
                ([('Content-Length', '44'), ('Content-Length', '44')], b'x' * 44),
                ([('Content-Length', '-1')], wav()),
                ([('Content-Length', '1.5')], wav()),
                ([('Content-Length', 'not a length')], wav()),
                ([('Content-Encoding', 'gzip')], wav()),
                ([('Content-Length', str(len(wav()))), ('Transfer-Encoding', 'chunked')], wav())]:
            with self.subTest(headers=headers):
                self.assert_failure(502, headers=headers, body=body)
        self.assert_failure(502, body=wav()[:-10])
        self.assert_failure(502, body=b'<html>not a WAV</html>')

    def test_headers_and_slow_stream_obey_total_timeout(self):
        for options in ({'delay': 0.2}, {'chunk_delay': 0.025}):
            with self.subTest(options=options), voice_server(**options) as (url, _):
                started = time.monotonic()
                with self.assertRaises(narration.SynthesisError) as caught:
                    narration.synthesize('시험 안내야.', url=url, token=TOKEN, timeout=0.075)
                self.assertEqual(caught.exception.status_code, 504)
                self.assertLess(time.monotonic() - started, 0.8)

    def test_bad_configuration_never_opens_a_connection(self):
        with patch('argos_api.narration.http.client.HTTPConnection') as connection:
            for url in ('', None, 3, 'file:///tmp/a', 'ftp://host', 'http://user:secret@host',
                        'http://@host', 'http://host:0', 'http://host:bad', 'http://host?q=secret',
                        'http://host/#secret', 'http://host/\r\nsecret', 'http://host/한글'):
                with self.subTest(url=url), self.assertRaises(narration.SynthesisError) as caught:
                    # An explicit None ordinarily means "read from environment".
                    with patch.dict('os.environ', {'ARGOS_TTS_URL': ''}):
                        narration.synthesize('시험 안내야.', url=url, token=TOKEN)
                self.assertEqual(caught.exception.status_code, 503)
            for token in ('', 'two words', 'secret\nheader', '한글', 'a' * 1025):
                with self.subTest(token_length=len(token)), self.assertRaises(narration.SynthesisError):
                    narration.synthesize('시험 안내야.', token=token)
            connection.assert_not_called()

    def test_invalid_text_and_timeout_are_rejected_before_connecting(self):
        with patch('argos_api.narration.http.client.HTTPConnection') as connection:
            for text in (None, '', '  ', 123, 'a' * 401, 'hello\nworld', '\x00', 'hi\u202e'):
                with self.subTest(text=text), self.assertRaises(ValueError):
                    narration.synthesize(text, token=TOKEN)
            for timeout in (None, 0, -1, True, float('nan'), float('inf'), 91):
                with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                    narration.synthesize('시험 안내야.', token=TOKEN, timeout=timeout)
            connection.assert_not_called()

    def test_connection_failure_never_echoes_exception(self):
        with patch('argos_api.narration.http.client.HTTPConnection.connect',
                   side_effect=OSError('private response ' + TOKEN)):
            with self.assertRaises(narration.SynthesisError) as caught:
                narration.synthesize('시험 안내야.', token=TOKEN)
        self.assertEqual(caught.exception.status_code, 503)
        self.assertEqual(str(caught.exception), 'Voice synthesis is unavailable.')


if __name__ == '__main__':
    unittest.main()
