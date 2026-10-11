import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from field_monitor import Monitor


class MonitorTests(unittest.TestCase):
    def test_receive_only_does_not_send(self):
        with tempfile.TemporaryDirectory() as directory:
            monitor = Monitor(None, directory, receive_only=True)
            monitor.send_probe()
            self.assertEqual(monitor.sent, 0)
            monitor.snapshot()
            status = json.loads((Path(directory) / 'status.json').read_text())
            self.assertEqual(status['state'], 'listening')
            self.assertTrue(status['receive_only'])

    def test_ack_correlation_duplicates_timeouts_and_json(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            monitor = Monitor(None, directory)
            monitor.pending['PING,test,1'] = dict(sequence=1, sent_at='test', monotonic=100, resolved=False)
            payload = 'ACK:PING,test,1'

            def receive(sender):
                monitor.handle_received(f'+RCV={sender},{len(payload)},{payload},-65,9'.encode())
                return json.loads((Path(directory) / 'latest.json').read_text())

            with patch('field_monitor.time.monotonic', return_value=105):
                monitor.expire()
                self.assertEqual(monitor.timeouts, 1)
                self.assertFalse(receive(9)['confirmed_stm32_received'])
                self.assertEqual(monitor.acknowledged, 0)
                message = receive(1)
                self.assertTrue(message['confirmed_stm32_received'])
                self.assertTrue(message['late_ack'])
                self.assertEqual(message['round_trip_ms'], 5000)
                self.assertTrue(receive(1)['duplicate_ack'])
                self.assertEqual(monitor.acknowledged, 1)
                self.assertEqual(monitor.late_acks, 1)
                monitor.snapshot()
                self.assertEqual(json.loads((Path(directory) / 'status.json').read_text())['state'], 'connected')
            with patch('field_monitor.time.monotonic', return_value=126):
                monitor.snapshot()
                self.assertEqual(json.loads((Path(directory) / 'status.json').read_text())['state'], 'no_recent_ack')
            self.assertEqual(len(list((Path(directory) / 'packets').glob('*.json'))), 3)
            self.assertTrue(monitor.handle_received(b'+RCV=1,40,short,-50,9'))
            self.assertEqual(monitor.received, 3)


if __name__ == '__main__':
    unittest.main()
