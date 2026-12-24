"""A lost HTTP reply must not turn a retried iPhone upload into another reading."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest.mock import Mock
import uuid

import psycopg
import test_journey_sessions as fixture
from argos_api.app import create_app
from argos_api.sessions import PhoneTimeRangeError, phone_times_valid


class UploadWindowTests(unittest.TestCase):
    def test_allowed_integer_milliseconds_agree_with_the_input_check(self):
        for micros in (0, 1, 999, 1000, 123499, 999999):
            now = datetime(2026, 1, 2, microsecond=micros, tzinfo=timezone.utc)
            bounds = PhoneTimeRangeError(now)
            low, high = bounds.min_t_ms, bounds.max_t_ms
            for stamp in (low - 1, low, high, high + 1):
                rows = [(datetime.fromtimestamp(stamp / 1000, timezone.utc),)]
                self.assertEqual(phone_times_valid(rows, now), low <= stamp <= high)


@unittest.skipUnless(os.getenv('ARGOS_TEST_ADMIN_DSN'), 'requires disposable database')
class ReceiptTests(unittest.TestCase):
    setUp = fixture.JourneyTests.setUp
    cleanup = fixture.JourneyTests.cleanup
    action = fixture.JourneyTests.action

    def upload(self):
        ride = self.action('start')
        point = dict(t_ms=ride['started_at_ms'] + 10, lat=37, lon=127, accuracy_m=4, speed_mps=3.5)
        return dict(session_id=ride['id'], points=[point, {**point, 'lat': 37.1}])

    def submit(self, body, key, client=None):
        return (client or self.client).post('/v1/session/points', json=body,
            headers={**self.headers, 'Idempotency-Key': key})

    def count(self):
        with psycopg.connect(self.dsn) as db:
            return db.execute('SELECT count(*) FROM app.gps_points').fetchone()[0]

    def test_lost_receipt_retried_on_another_replica_does_not_append_or_reannounce(self):
        body, key = self.upload(), str(uuid.uuid4())
        feed = Mock()
        def replica():
            return create_app(self.store, 't'*64, fixture.FakeIdentity(), feed).test_client()

        for _ in range(2):
            response = self.submit(body, key, replica())
            self.assertEqual((response.status_code, response.json), (200, {'stored': 2}))
        self.assertEqual(self.count(), 2)
        feed.publish.assert_called_once()
        # A different logical request may intentionally carry the same measurements.
        self.assertEqual(self.submit(body, str(uuid.uuid4())).status_code, 200)
        self.assertEqual(self.count(), 4)

    def test_two_simultaneous_requests_get_one_commit_and_the_same_count(self):
        body, key = self.upload(), str(uuid.uuid4())
        def worker(_):
            return self.submit(body, key, self.client.application.test_client()).json
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(worker, range(2))), [{'stored': 2}]*2)
        self.assertEqual(self.count(), 2)

    def test_a_reused_request_key_cannot_change_the_upload(self):
        body, key = self.upload(), str(uuid.uuid4())
        self.assertEqual(self.submit(body, key).status_code, 200)
        for points in (body['points'][::-1], body['points'][:1],
                       [body['points'][0], {**body['points'][1], 'accuracy_m': 9}]):
            self.assertEqual(self.submit(dict(body, points=points), key).status_code, 409)
        self.assertEqual(self.count(), 2)

    def test_a_retained_receipt_still_wins_after_the_upload_window_moves(self):
        feed = Mock()
        client = create_app(self.store, 't'*64, fixture.FakeIdentity(), feed).test_client()
        # Restore an earlier, committed request exactly as a delayed retry sees it.
        for days in (7, 10):
            body = self.upload()
            stamp = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=days, seconds=2)
            key = str(uuid.uuid4())
            points = [dict(body['points'][0], t_ms=int(stamp.timestamp())*1000, speed_mps=None)]
            with psycopg.connect(self.dsn) as db:
                db.execute('UPDATE app.sessions SET started_at=%s, stopped_at=%s WHERE session_id=%s',
                           (stamp, stamp+timedelta(hours=1), body['session_id']))
                db.execute("""INSERT INTO app.gps_points
                    (user_id,device,source_session_id,is_raw,received_at,point_time,lat,lon,horizontal_accuracy_m,details)
                    VALUES (1,'iphone08',%s,true,%s,%s,37,127,4,
                        jsonb_build_object('upload_id',%s::text,'upload_index',0,'upload_size',1))""",
                    ('iphone-' + body['session_id'], stamp+timedelta(seconds=1), stamp, key))
            retry = dict(body, points=points)
            before = self.count()
            result = self.submit(retry, key, client)
            self.assertEqual((result.status_code, result.json), (200, {'stored': 1}))
            changed = dict(body, points=[dict(points[0], lat=38)])
            self.assertEqual(self.submit(changed, key, client).status_code, 409)
            self.assertEqual(self.count(), before)
        feed.publish.assert_not_called()

    def test_only_a_rejected_uncommitted_key_can_split_by_server_time(self):
        body, key = self.upload(), str(uuid.uuid4())
        now_ms = body['points'][0]['t_ms']
        body['points'] = [dict(body['points'][0], t_ms=now_ms + delta)
                          for delta in (-8 * 86400000, -1000, 0, 300000)]
        result = self.submit(body, key)
        self.assertEqual(result.status_code, 400)
        error = result.json['error']
        self.assertEqual(error['code'], 'point_time_out_of_range')
        start, end = error['min_t_ms'], error['max_t_ms']
        self.assertIs(type(start), int)
        self.assertIs(type(end), int)
        self.assertIn(end - start, (604919999, 604920000))
        self.assertEqual(self.count(), 0)
        valid = [p for p in body['points'] if start <= p['t_ms'] <= end]
        self.assertEqual(valid, body['points'][1:3])
        second = str(uuid.uuid4())
        for _ in range(2):
            self.assertEqual(self.submit(dict(body, points=valid), second).json, {'stored': 2})
        self.assertEqual(self.count(), 2)
        bad = dict(body, points=[dict(body['points'][0], lat=99)])
        self.assertEqual(self.submit(bad, key).json['error']['code'], 'invalid_request')
        self.assertEqual(self.submit(dict(body, session_id=str(uuid.uuid4())), key).status_code, 404)

    def test_partial_retention_precedes_eligibility_of_the_original_points(self):
        body, key = self.upload(), str(uuid.uuid4())
        body['points'][0]['t_ms'] -= 1000
        self.assertEqual(self.submit(body, key).status_code, 200)
        with psycopg.connect(self.dsn) as db:
            self.assertEqual(db.execute('DELETE FROM app.gps_points WHERE session_id IS NULL').rowcount, 1)
        # A missing ordinal cannot be checked. Never instruct the phone to
        # split a retry when any part of this request is still on disk.
        body['points'][0]['t_ms'] -= 8 * 86400000
        result = self.submit(body, key)
        self.assertEqual((result.status_code, result.json), (200, {'stored': 2}))
        self.assertEqual(self.count(), 1)

    def test_key_requires_a_canonical_uuid_and_an_owned_session(self):
        body, key = self.upload(), str(uuid.uuid4())
        for bad in ('', 'anything', 'A' + key[1:], key + ',' + key):
            self.assertEqual(self.submit(body, bad).status_code, 400)
        self.assertEqual(self.submit(dict(points=body['points']), key).status_code, 400)
        self.assertEqual(self.submit(dict(body, session_id=str(uuid.uuid4())), key).status_code, 404)
        self.assertEqual(self.count(), 0)

    def test_outside_ride_retention_does_not_defeat_the_receipt_for_remaining_points(self):
        body, key = self.upload(), str(uuid.uuid4())
        body['points'][0]['t_ms'] -= 1000
        self.assertEqual(self.submit(body, key).json, {'stored': 2})
        with psycopg.connect(self.dsn) as db:
            deleted = db.execute('DELETE FROM app.gps_points WHERE session_id IS NULL')
            self.assertEqual(deleted.rowcount, 1)
        self.assertEqual(self.submit(body, key).json, {'stored': 2})
        self.assertEqual(self.count(), 1)
