import importlib.util
from pathlib import Path
import unittest
from unittest.mock import Mock

spec = importlib.util.spec_from_file_location(
    'legacy_uwb_sensor', Path(__file__).resolve().parents[1] / 'refactor-bin/uwb_sensor.py')
legacy_uwb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(legacy_uwb)
Module = legacy_uwb.Module
lines_from_port = legacy_uwb.lines_from_port
parse_reading = legacy_uwb.parse_reading


class RangingPackets(unittest.TestCase):
    def test_at_commands_have_no_line_ending(self):
        port = Mock()
        chunks = iter([b'+OK\r\n'])
        port.read.side_effect = lambda _: next(chunks, b'')
        self.assertEqual(Module(port).command('AT+ROLE=1', '+OK', timeout=.001), ['+OK'])
        port.write.assert_called_once_with(b'AT+ROLE=1')

    def test_rejected_setting_raises(self):
        port = Mock()
        chunks = iter([b'+ERROR 2\r\n'])
        port.read.side_effect = lambda _: next(chunks, b'')
        with self.assertRaisesRegex(RuntimeError, 'ERROR 2'):
            Module(port).command('AT+ROLE=1', '+OK', timeout=.001)

    def test_fragmented_usb_packets(self):
        chunks = iter([b'P0,AA', b'02,123cm,20dB\r', b'\nP,AA01,45cm\r\n'])
        port = Mock()
        port.read.side_effect = lambda _: next(chunks, b'')
        self.assertEqual(list(lines_from_port(port, .005)),
                         ['P0,AA02,123cm,20dB', 'P,AA01,45cm'])

    def test_initiator_sample(self):
        sample = parse_reading('P0,02AA,123cm,20dB\r\n')
        self.assertEqual(sample['peer_address'], 'AA02')
        self.assertEqual(sample['peer_address_raw'], '02AA')
        self.assertEqual(sample['distance_m'], 1.23)
        self.assertEqual(sample['snr_db'], 20)
        self.assertEqual(sample['slot'], 0)
        self.assertFalse(sample['sleep_mode'])

    def test_responder_sample(self):
        sample = parse_reading('P,01aa,45cm')
        self.assertEqual(sample['peer_address'], 'AA01')
        self.assertEqual(sample['distance_cm'], 45)
        self.assertIsNone(sample['snr_db'])
        self.assertIsNone(sample['slot'])

    def test_sleep_sample(self):
        sample = parse_reading('LP1,2222,20cm,-2.5dB')
        self.assertTrue(sample['sleep_mode'])
        self.assertEqual(sample['snr_db'], -2.5)

    def test_non_ranges_are_not_detections(self):
        for line in ['RSSI:-40', 'AT_MODE', '+OK', 'P0,AA02,-1cm,20dB',
                     'P0,AA02,nancm,20dB', 'P0,AA02,12',
                     'P0,AA02,12cm,20dBjunk', 'P5,AA02,12cm,20dB']:
            with self.subTest(line=line):
                self.assertIsNone(parse_reading(line))


if __name__ == '__main__':
    unittest.main()
