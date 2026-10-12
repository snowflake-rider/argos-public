import io
import json
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from argos_gps.radar import rear_radar_snapshot, RadarUnavailable
from argos_gps.server import create_server


class RadarTests(unittest.TestCase):
    def test_local_snapshot_and_bounded_timeout(self):
        snapshot = dict(schema_version=1, source='rear-radar', status='ok', targets=[], target_count=0)
        with patch('argos_gps.radar.urlopen', return_value=io.BytesIO(json.dumps(snapshot).encode())) as get:
            self.assertEqual(rear_radar_snapshot(), snapshot)
            get.assert_called_once_with('http://127.0.0.1:8768/v1/rear-radar', timeout=1)

    def test_invalid_or_unavailable_receiver_is_not_a_clear_reading(self):
        for body in [b'bad json', b'[]', b'{}', b'x' * 16385]:
            with self.subTest(body=body[:20]), patch('argos_gps.radar.urlopen', return_value=io.BytesIO(body)):
                with self.assertRaises(RadarUnavailable):
                    rear_radar_snapshot()
        with patch('argos_gps.radar.urlopen', side_effect=TimeoutError):
            with self.assertRaises(RadarUnavailable):
                rear_radar_snapshot()

    def test_radar_route_requires_existing_api_token_and_preserves_status(self):
        server = create_server(port=0, token='test-token')
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f'http://127.0.0.1:{server.server_port}/v1/rear-radar'
        try:
            with patch('argos_gps.server.rear_radar_snapshot') as snapshot:
                with self.assertRaises(HTTPError) as error:
                    urlopen(url, timeout=3)
                self.assertEqual(error.exception.code, 401)
                error.exception.close()
                snapshot.assert_not_called()
                expected = dict(status='stale', warning='UNKNOWN', targets=[], target_count=None)
                snapshot.return_value = expected
                request = Request(url, headers={'Authorization': 'Bearer test-token'})
                with urlopen(request, timeout=3) as response:
                    self.assertEqual(response.headers['Cache-Control'], 'no-store')
                    self.assertEqual(json.load(response), expected)
                snapshot.side_effect = RadarUnavailable()
                with self.assertRaises(HTTPError) as error:
                    urlopen(request, timeout=3)
                self.assertEqual(error.exception.code, 503)
                self.assertEqual(json.load(error.exception)['warning'], 'UNKNOWN')
                error.exception.close()
                # Telemetry reaches the phone over the UDP feed; these routes were removed.
                for removed in ('telemetry', 'lora'):
                    gone = Request(url.replace('rear-radar', removed), headers={'Authorization': 'Bearer test-token'})
                    with self.assertRaises(HTTPError) as error:
                        urlopen(gone, timeout=3)
                    self.assertEqual(error.exception.code, 404)
                    error.exception.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
