"""Only fresh, opted-in values for the current rider reach the sensor panel."""
from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import Mock, patch

from argos_api import sensors
from argos_api.app import create_app
from test_web_ride import CONTROL, READER, proxy
from test_journey_sessions import FakeIdentity


NOW = 1_800_000_000_000
SHARED = '/v1/session/sensors'
READ = '/v1/sensors'
PHONE = {'Authorization': 'Bearer google-one'}


def sample(stamp=NOW):
    return dict(device='pi0805', sent_at_ms=stamp, uwb=dict(age_ms=1, distance_m=0),
                radar=dict(age_ms=20, targets=0), lora=dict(age_ms=5))


class SensorTests(unittest.TestCase):
    def setUp(self):
        self.clock = NOW
        clock = patch.object(sensors, 'now_ms', side_effect=lambda: self.clock)
        clock.start()
        self.addCleanup(clock.stop)
        self.tick = 0
        monotonic = patch.object(sensors, 'monotonic_ms', side_effect=lambda: self.tick)
        monotonic.start()
        self.addCleanup(monotonic.stop)
        self.store = Mock()
        self.store.rider_for_email.return_value = {'user_id': 1, 'userpi': 'pi0805'}
        self.gps = dict(batch_id=5, recorded_at=datetime.fromtimestamp(NOW / 1000, timezone.utc),
                        received_at=datetime.fromtimestamp(NOW / 1000, timezone.utc),
                        satellites_used=9, fix_quality=1, latitude_deg=37, longitude_deg=127)
        self.store.latest.return_value = self.gps
        self.feed = Mock()
        self.feed.sensors = sensors.Latest()
        self.feed.publish_sensors.side_effect = self.feed.sensors.accept
        self.client = create_app(self.store, READER, FakeIdentity(), self.feed,
                                 web_ride_token=CONTROL).test_client()
        self.reader = {**proxy(), 'Authorization': 'Bearer ' + READER}

    def read(self):
        result = self.client.get(READ, headers=self.reader)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.headers['Cache-Control'], 'no-store')
        self.assertEqual(result.json['device'], 'pi0805')
        self.assertNotIn('latitude', result.text)
        self.assertNotIn('longitude', result.text)
        return {s['id']: s for s in result.json['sensors']}

    def send(self, data):
        return self.client.post(SHARED, headers=PHONE, json=data)

    def test_only_phone_can_send_and_only_reader_with_active_assignment_can_read(self):
        for headers in ({}, proxy(), self.reader):
            self.assertEqual(self.client.post(SHARED, headers=headers, json=sample()).status_code, 401)
        for headers in ({}, proxy(), PHONE):
            self.assertEqual(self.client.get(READ, headers=headers).status_code, 401)
        for headers in ({'Authorization': self.reader['Authorization']},
                        {**self.reader, 'X-Argos-Rider-Id': '2'}):
            self.assertEqual(self.client.get(READ, headers=headers).status_code, 403)
        self.assertEqual(self.client.get(READ+'?device=pi2305', headers=self.reader).status_code, 400)
        self.assertEqual(self.client.post(READ, headers=self.reader, json=sample()).status_code, 405)
        self.assertEqual(self.client.get(SHARED, headers=PHONE).status_code, 405)
        self.feed.publish_sensors.assert_not_called()

    def test_no_coordinates_raw_frames_simulated_wrong_rider_or_invalid_readings(self):
        for change in (dict(device='pi2305'), dict(device='pi2304'), dict(lat=37), dict(synthetic=True),
                       dict(sent_at_ms=NOW+251), dict(sent_at_ms=NOW-15_000), dict(sent_at_ms=True),
                       dict(uwb=dict(distance_m=-1, age_ms=0)), dict(uwb=dict(distance_m=501, age_ms=0)),
                       dict(uwb=dict(distance_m=10**400, age_ms=0)), dict(radar=dict(age_ms=0, targets=True)),
                       dict(radar=dict(age_ms=0, targets=11)), dict(radar=dict(age_ms=2000, targets=1)),
                       dict(lora=dict(age_ms=-1)), dict(lora=dict(age_ms=1, latitude=1)), dict(lora=[])):
            with self.subTest(fields=list(change)):
                self.assertEqual(self.send(dict(sample(), **change)).status_code, 400)
        self.feed.publish_sensors.assert_not_called()

    def test_freshness_accounts_for_phone_age_and_transit_and_zero_is_valid(self):
        self.assertEqual(self.send(sample(NOW-1000)).json, {'accepted': True})
        current = self.read()
        self.assertEqual(set(current), {'gps','uwb','radar','lora'})
        self.assertEqual([current[k]['value'] for k in ('gps','uwb','radar','lora')], [9,0,0,None])
        self.assertTrue(all(s['available'] for s in current.values()))
        self.assertEqual(current['radar']['age_ms'], 1020)
        self.clock += 980
        self.assertFalse(self.read()['radar']['available'])
        self.assertIsNone(self.read()['radar']['value'])
        self.clock = NOW+5000
        self.assertFalse(self.read()['gps']['available'])
        self.assertTrue(self.read()['uwb']['available'])
        self.clock = NOW+6999
        self.assertFalse(self.read()['uwb']['available'])
        self.assertTrue(self.read()['lora']['available'])
        self.clock = NOW+13995
        self.assertFalse(self.read()['lora']['available'])
        self.assertTrue(all(s['value'] is None for s in self.read().values()))

    def test_snapshots_replace_previous_values_and_cannot_cross_devices_or_move_back_in_time(self):
        self.send(sample(NOW-50))
        self.assertIsNone(self.feed.sensors.get(2))
        self.assertFalse(self.feed.sensors.accept(2, sample()))
        self.assertEqual(self.send(dict(device='pi0805', sent_at_ms=NOW)).status_code, 200)
        self.assertFalse(self.feed.sensors.accept(1, sample(NOW-1)))
        self.assertFalse(self.read()['uwb']['available'])
        self.assertTrue(self.read()['gps']['available'])
        self.assertFalse(self.feed.sensors.accept(1, dict(sample(), synthetic=True)))
        self.clock += 15000
        self.assertIsNone(self.feed.sensors.get(1))

    def test_a_slightly_fast_phone_cannot_extend_radar_expiry(self):
        self.assertEqual(self.send(sample(NOW+100)).status_code, 200)
        self.assertEqual(self.read()['radar']['age_ms'], 20)
        self.clock += 1980
        self.assertFalse(self.read()['radar']['available'])

    def test_delayed_snapshot_cannot_undo_a_clear_from_a_fast_phone(self):
        clear = dict(device='pi0805', sent_at_ms=NOW+200)
        self.assertTrue(self.feed.sensors.accept(1, clear))
        self.clock += 75
        self.assertFalse(self.feed.sensors.accept(1, sample(NOW+100)))
        self.assertFalse(self.read()['radar']['available'])

    def test_corrected_sensor_clock_does_not_require_a_browser_poll_to_reset(self):
        self.assertTrue(self.feed.sensors.accept(1, sample()))
        self.clock -= 60000
        self.assertTrue(self.feed.sensors.accept(1, sample(self.clock)))
        self.assertTrue(self.read()['radar']['available'])
        self.assertFalse(self.feed.sensors.accept(1, sample(self.clock - 1)))

    def test_expired_radar_never_returns_when_wall_time_steps_back(self):
        self.assertEqual(self.send(sample()).status_code, 200)
        self.clock = NOW + 2500
        self.assertFalse(self.read()['radar']['available'])
        self.clock = NOW + 1000
        self.tick += 100
        result = self.read()
        self.assertFalse(result['radar']['available'])
        self.assertIsNone(result['radar']['value'])
        self.assertTrue(result['uwb']['available'])
        # A genuinely newer snapshot can replace the old one.
        self.assertEqual(self.send(sample(self.clock)).status_code, 200)
        self.assertTrue(self.read()['radar']['available'])

    def test_monotonic_elapsed_time_includes_transit_even_without_a_poll(self):
        self.assertEqual(self.send(sample(NOW - 500)).status_code, 200)
        # The wall clock only advanced 10 ms while 1480 ms elapsed.
        self.clock += 10
        self.tick += 1480
        result = self.read()
        self.assertEqual(result['radar']['age_ms'], 2000)
        self.assertFalse(result['radar']['available'])
        self.assertEqual(result['uwb']['age_ms'], 1981)
        self.tick = 14500
        self.assertIsNone(self.feed.sensors.get(1))

    def test_gps_has_an_independent_fallback_and_fails_closed_on_clock_errors(self):
        self.client = create_app(self.store, READER, FakeIdentity()).test_client()
        self.assertEqual(self.send(sample()).status_code, 503)
        self.assertTrue(self.read()['gps']['available'])
        self.assertFalse(self.read()['radar']['available'])
        self.gps.update(fix_quality=0, recorded_at=None, satellites_used=0)
        gps = self.read()['gps']
        self.assertEqual(gps['value'], 0)
        self.assertIn('Waiting', gps['status'])
        self.gps.update(fix_quality=1, recorded_at=None)
        self.assertFalse(self.read()['gps']['available'])
        self.gps.update(recorded_at=self.gps['received_at'] + timedelta(seconds=10))
        self.assertFalse(self.read()['gps']['available'])
        self.store.latest.return_value = dict(batch_id=None)
        self.assertFalse(self.read()['gps']['available'])
        self.store.latest.return_value = None
        self.assertEqual(self.client.get(READ, headers=self.reader).status_code, 403)
