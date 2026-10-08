import csv
import json
from pathlib import Path
import tempfile
import unittest

from logger import Receiver, Writer


def sentence(body):
    checksum = 0
    for char in body:
        checksum ^= ord(char)
    return f'${body}*{checksum:02X}'


class LoggerTests(unittest.TestCase):
    def receiver_with_fix(self):
        receiver = Receiver()
        receiver.feed(sentence('GNGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,'), 10)
        receiver.feed(sentence('GNRMC,123519,A,4807.038,N,01131.000,E,022.4,084.4,230394,003.1,W'), 10)
        return receiver

    def test_fix_and_units(self):
        row = self.receiver_with_fix().reading(11, True)
        self.assertTrue(row['fix_valid'])
        self.assertAlmostEqual(row['latitude'], 48.1173)
        self.assertAlmostEqual(row['longitude'], 11.51666667)
        self.assertEqual(row['satellites_used'], 8)
        self.assertEqual(row['speed_kmh'], 41.485)
        self.assertEqual(row['altitude_m'], 545.4)

    def test_invalid_stale_and_disconnected_do_not_reuse_position(self):
        receiver = self.receiver_with_fix()
        for row in (receiver.reading(14, True), receiver.reading(11, False)):
            self.assertFalse(row['fix_valid'])
            self.assertIsNone(row['latitude'])
        receiver.feed(sentence('GNGGA,123520,,,,,0,00,99.99,,,,,,'), 11)
        row = receiver.reading(11, True)
        self.assertFalse(row['fix_valid'])
        self.assertIsNone(row['latitude'])
        self.assertIsNone(row['speed_kmh'])

    def test_corrupt_sentence_rejected_and_southern_coordinates(self):
        receiver = Receiver()
        receiver.feed('$GNGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*00', 10)
        self.assertFalse(receiver.reading(11, True)['nmea_fresh'])
        receiver.feed(sentence('GNRMC,123519,A,3351.000,S,15112.000,W,0,0,061026,,,A'), 10)
        row = receiver.reading(11, True)
        self.assertAlmostEqual(row['latitude'], -33.85)
        self.assertAlmostEqual(row['longitude'], -151.2)

    def test_files_roundtrip_rotation_and_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            row = self.receiver_with_fix().reading(11, True)
            row['recorded_at'] = '2026-10-06T12:00:01.000+00:00'
            writer = Writer(directory)
            writer.write(row)
            writer.write(row)
            path = next(Path(directory).glob('*.csv'))
            with path.open() as file:
                self.assertEqual(len(list(csv.DictReader(file))), 2)
            self.assertEqual(len(json.loads(path.with_suffix('.json').read_text())), 2)
            row['recorded_at'] = '2026-10-06T12:01:01.000+00:00'
            writer.write(row)
            Writer(directory).write(row)
            self.assertEqual(len(list(Path(directory).glob('*.csv'))), 3)
            self.assertEqual(json.loads((Path(directory)/'latest.json').read_text())['latitude'], 48.1173)

    def test_satellite_visibility_is_retained_without_creating_a_fix(self):
        receiver = Receiver()
        gsv = sentence('GPGSV,1,1,00')
        receiver.feed(gsv, 10)
        row = receiver.reading(11, True)
        self.assertIn(gsv, row['raw_nmea'])
        self.assertFalse(row['fix_valid'])
        self.assertNotIn(gsv, receiver.reading(14, True)['raw_nmea'])


if __name__ == '__main__':
    unittest.main()
