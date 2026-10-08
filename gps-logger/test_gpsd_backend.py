import json
import math
import unittest

from gpsd_backend import GpsdReceiver
from test_logger import sentence

DEVICE = '/dev/test-gps'


class GpsdTests(unittest.TestCase):
    def receiver(self):
        rx = GpsdReceiver(DEVICE)
        rx.raw.feed(sentence('GNGGA,123519,4807.038,N,01131.000,E,4,08,0.9,545.4,M,46.9,M,,'), 10)
        rx.feed({'class': 'TPV', 'device': DEVICE, 'mode': 3, 'status': 3,
                 'time': '2026-10-08T12:35:19.250Z', 'lat': 48.1173,
                 'lon': 11.51666667, 'altMSL': 545.4, 'altHAE': 592.3,
                 'speed': 2.5, 'track': 84.4}, 10)
        return rx

    def test_contract_units_altitude_time_and_quality(self):
        row = self.receiver().reading(11, True)
        self.assertTrue(row['fix_valid'])
        self.assertEqual(row['speed_kmh'], 9)
        self.assertEqual(row['altitude_m'], 545.4)
        self.assertEqual(row['fix_quality'], 4)  # NMEA RTK fixed, not GPSD status=3.
        self.assertEqual(row['gps_time_utc'], '123519.250000')
        self.assertEqual(row['gps_date_ddmmyy'], '081026')
        self.assertEqual(len(row['raw_nmea']), 1)

    def test_stale_disconnected_and_device_removed(self):
        rx = self.receiver()
        for row in (rx.reading(13, True), rx.reading(11, False)):
            self.assertFalse(row['fix_valid'])
            self.assertIsNone(row['latitude'])
        rx.feed({'class': 'DEVICE', 'path': DEVICE, 'activated': 0}, 11)
        row = rx.reading(11, True)
        self.assertFalse(row['connected'])
        self.assertEqual(row['raw_nmea'], [])

    def test_no_fix_and_partial_tpv_never_inherit_old_position(self):
        for update in ({'mode': 1}, {'mode': 3, 'time': '2026-10-08T12:35:20Z'}):
            rx = self.receiver()
            rx.feed({'class': 'TPV', 'device': DEVICE, **update}, 11)
            row = rx.reading(11, True)
            self.assertFalse(row['fix_valid'])
            self.assertIsNone(row['latitude'])
            self.assertIsNone(row['speed_kmh'])

    def test_nonfinite_out_of_range_and_missing_coordinates(self):
        for lat, lon in ((math.nan, 1), (1, math.inf), (91, 0), (0, -181), (True, 1), (None, 1)):
            rx = self.receiver()
            rx.feed({'class': 'TPV', 'device': DEVICE, 'mode': 3, 'lat': lat, 'lon': lon}, 11)
            row = rx.reading(11, True)
            self.assertFalse(row['fix_valid'])
            json.dumps(row, allow_nan=False)

    def test_other_device_cannot_replace_fix(self):
        rx = self.receiver()
        rx.feed({'class': 'TPV', 'device': '/dev/other', 'mode': 1}, 11)
        self.assertTrue(rx.reading(11, True)['fix_valid'])

    def test_sky_cannot_overwrite_gga_satellites_used(self):
        rx = self.receiver()
        # Our historical archive has GGA/GSV but no GSA. GPSD may report zero
        # used satellites from that incomplete skyview despite a valid GGA.
        rx.feed({'class': 'SKY', 'device': DEVICE, 'uSat': 0, 'hdop': 99}, 11)
        row = rx.reading(11, True)
        self.assertEqual(row['satellites_used'], 8)
        self.assertEqual(row['hdop'], 0.9)

    def test_configuration_notification_does_not_disconnect(self):
        rx = self.receiver()
        rx.feed({'class': 'DEVICE', 'path': DEVICE, 'bps': 9600}, 11)
        self.assertTrue(rx.reading(11, True)['connected'])

    def test_sky_does_not_refresh_position(self):
        rx = self.receiver()
        rx.feed({'class': 'SKY', 'device': DEVICE, 'uSat': 9, 'hdop': 0.7}, 14)
        row = rx.reading(14, True)
        self.assertFalse(row['fix_valid'])
        self.assertEqual(row['satellites_used'], 9)
        self.assertEqual(row['hdop'], 0.7)

    def test_no_altitude_fallback_to_ellipsoid_and_zero_speed(self):
        rx = self.receiver()
        rx.feed({'class': 'TPV', 'device': DEVICE, 'mode': 2, 'lat': 0, 'lon': 0,
                 'altHAE': 123, 'speed': 0}, 11)
        row = rx.reading(11, True)
        self.assertTrue(row['fix_valid'])
        self.assertIsNone(row['altitude_m'])
        self.assertEqual(row['speed_kmh'], 0)
        self.assertIsNone(row['gps_time_utc'])

    def test_raw_nmea_is_required_and_corrupt_data_cannot_create_fix(self):
        rx = self.receiver()
        rx.raw.messages.clear()
        rx.raw.last_received = None
        rx.raw.feed('$GPGGA,bad*00', 11)
        self.assertFalse(rx.reading(11, True)['fix_valid'])


if __name__ == '__main__':
    unittest.main()
