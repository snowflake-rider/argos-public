"""Host-side check for the passive receiver used by argos-lora.service."""
import contextlib
import io
import unittest
from unittest.mock import MagicMock, patch

import lora_uart


class PassiveReceiverTests(unittest.TestCase):
    def test_no_config_receives_without_writing_to_radio(self):
        port = MagicMock()
        port.in_waiting = 30
        port.read.return_value = b'+RCV=3,8,PI,HELLO,-65,9\r\n'
        output = io.StringIO()
        with patch('lora_uart.serial.Serial') as serial_port, \
                patch('sys.argv', ['lora_uart', '--no-config', '--duration', '0.5']), \
                patch('lora_uart.time.monotonic', side_effect=[0.0, 0.0, 1.0]), \
                contextlib.redirect_stdout(output):
            serial_port.return_value.__enter__.return_value = port
            lora_uart.main()
        serial_port.assert_called_once_with(
            '/dev/ttyAMA0', 115200, timeout=0.2, write_timeout=2, exclusive=True)
        port.write.assert_not_called()
        self.assertIn('"payload": "PI,HELLO"', output.getvalue())
        self.assertIn('Received 1 packet(s).', output.getvalue())


if __name__ == '__main__':
    unittest.main()
