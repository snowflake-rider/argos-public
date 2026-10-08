import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
import app


class GPSProxyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class FakeGPS(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.headers.get('Authorization') != 'Bearer test-only-token':
                    self.send_response(401)
                    self.end_headers()
                    return
                payload = json.dumps(dict(mode='GPS', stale=False, fix_valid=True, sample_age_s=0.1,
                                          position=dict(lat=37.55, lon=126.94, timestamp=100, fix_valid=True,
                                                        speed_kmh=12, course_deg=90, raw_json='private'),
                                          ride={'private': 'history'}, store_id='private')).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(payload)

        cls.upstream = ThreadingHTTPServer(('127.0.0.1', 0), FakeGPS)
        cls.frontend = ThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
        for server in (cls.upstream, cls.frontend):
            threading.Thread(target=server.serve_forever, daemon=True).start()
        cls.patcher = patch.object(app, 'GPS_STATE_URL', f'http://127.0.0.1:{cls.upstream.server_port}/v1/state')
        cls.patcher.start()
        cls.url = f'http://127.0.0.1:{cls.frontend.server_port}/api/gps'

    @classmethod
    def tearDownClass(cls):
        cls.patcher.stop()
        for server in (cls.upstream, cls.frontend):
            server.shutdown()
            server.server_close()

    def test_missing_and_wrong_credentials_cannot_read_gps(self):
        for headers in ({}, {'Authorization': 'Bearer wrong-token'}):
            with self.assertRaises(HTTPError) as error:
                urlopen(Request(self.url, headers=headers))
            self.assertEqual(error.exception.code, 401)
            error.exception.close()

    def test_valid_credential_proxies_only_current_position_without_caching(self):
        with urlopen(Request(self.url, headers={'Authorization': 'Bearer test-only-token'})) as response:
            self.assertEqual(response.headers['Cache-Control'], 'no-store')
            data = json.load(response)
        self.assertEqual(data['position']['lat'], 37.55)
        self.assertNotIn('raw_json', data['position'])
        self.assertNotIn('ride', data)
        self.assertNotIn('store_id', data)

    def test_upstream_unavailable_returns_explicit_error(self):
        with patch.object(app, 'urlopen', side_effect=OSError('offline')):
            code, data = app.gps_state('Bearer test-only-token')
        self.assertEqual(code, 503)
        self.assertIn('unavailable', data['error'])


if __name__ == '__main__':
    unittest.main()
