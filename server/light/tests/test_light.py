import http.client
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from argos_light import Decider, moving, read_riders, OFF_AFTER_SECONDS, ON_AFTER_SECONDS


def reading(speed=12.0, has_fix=True, age=1.0):
    now = datetime.now(timezone.utc)
    measured = now - timedelta(seconds=age) if age is not None else now
    return {"point": {"speed_kmh": speed, "received_at": now.isoformat(), "recorded_at": measured.isoformat()},
            "has_fix": has_fix, "age_seconds": age}


class MovingTests(unittest.TestCase):
    def test_fresh_fix_at_riding_speed(self):
        self.assertTrue(moving(reading()))
        self.assertTrue(moving(reading(age=14)))

    def test_clock_correction_cannot_reactivate_an_old_speed(self):
        now = datetime.now(timezone.utc)
        for receipt in ((now - timedelta(hours=2)).isoformat(), (now + timedelta(hours=1)).isoformat(),
                        None, "bad timestamp", "2026-01-01T00:00:00"):
            with self.subTest(receipt=receipt):
                value = reading()
                value["point"]["received_at"] = receipt
                self.assertFalse(moving(value))

    def test_measurement_must_still_be_fresh_after_polling_both_riders(self):
        # The first API response reported 14 seconds, then the second request took 3 seconds.
        value = reading(age=14)
        now = datetime.now(timezone.utc)
        value["point"]["received_at"] = (now - timedelta(seconds=3)).isoformat()
        for measurement in ((now - timedelta(seconds=17)).isoformat(), (now + timedelta(seconds=2)).isoformat(),
                            "bad timestamp", None):
            with self.subTest(measurement=measurement):
                value["point"]["recorded_at"] = measurement
                self.assertFalse(moving(value))

    def test_missing_or_invalid_data_is_not_riding(self):
        for value in (None, {}, {"point": None, "has_fix": False, "age_seconds": None},
                      reading(speed=None), reading(has_fix=False), reading(age=None),
                      reading(age=60), reading(age=-5), reading(speed=4.9), reading(speed=True),
                      reading(speed=float('inf')), reading(speed=float('nan')), reading(speed=10**400)):
            with self.subTest(value=value):
                self.assertFalse(moving(value))


class PollTests(unittest.TestCase):
    @staticmethod
    def response(body, length=None, status=200):
        request = MagicMock()
        response = request.__enter__.return_value
        response.status = status
        response.getheader.return_value = length
        response.read.side_effect = [body]
        return request

    @patch("argos_light.urllib.request.build_opener")
    def test_broken_read_does_not_stop_the_second_poll(self, build):
        good = dict(reading(), user_id=2)
        body = json.dumps(dict(reading(), user_id=1)).encode()
        for first in (self.response(body, str(len(body) + 1)), self.response(body, "malformed"),
                      self.response(http.client.HTTPException("bad chunk")), self.response(body, status=206),
                      self.response(b"[" * 8000 + b"]" * 8000), self.response(json.dumps(good).encode()),
                      self.response(body.ljust(65537))):
            with self.subTest(first=first):
                build.return_value.open.side_effect = [first, self.response(json.dumps(good).encode())]
                self.assertEqual(read_riders("test"), {1: None, 2: good})

    @patch("argos_light.urllib.request.build_opener")
    def test_valid_reply_with_and_without_a_length(self, build):
        first, second = (dict(reading(), user_id=rider) for rider in (1, 2))
        body = json.dumps(first).encode()
        build.return_value.open.side_effect = [self.response(body, str(len(body))), self.response(json.dumps(second).encode())]
        self.assertEqual(read_riders("test"), {1: first, 2: second})


class DeciderTests(unittest.TestCase):
    def test_on_needs_sustained_movement(self):
        decider = Decider()
        self.assertIsNone(decider.step(True, 0))
        self.assertIsNone(decider.step(True, ON_AFTER_SECONDS - 1))
        self.assertEqual(decider.step(True, ON_AFTER_SECONDS), "on")

    def test_brief_movement_resets(self):
        decider = Decider()
        decider.step(True, 0)
        decider.step(False, 5)
        self.assertIsNone(decider.step(True, ON_AFTER_SECONDS))

    def test_unconfirmed_on_is_requested_again(self):
        decider = Decider()
        decider.step(True, 0)
        self.assertEqual(decider.step(True, 10), "on")
        self.assertEqual(decider.step(True, 13), "on")

    def test_off_after_everyone_stopped(self):
        decider = Decider()
        decider.step(True, 0)
        decider.step(True, 10)
        decider.on = True
        self.assertIsNone(decider.step(False, 10 + OFF_AFTER_SECONDS - 1))
        self.assertEqual(decider.step(False, 10 + OFF_AFTER_SECONDS), "off")

    def test_short_stop_keeps_light_on(self):
        decider = Decider()
        decider.step(True, 0)
        decider.on = True
        decider.step(False, 100)
        self.assertIsNone(decider.step(True, 150))
        self.assertIsNone(decider.step(False, 150 + OFF_AFTER_SECONDS - 1))

    def test_never_switches_off_a_light_it_did_not_switch_on(self):
        decider = Decider()
        self.assertIsNone(decider.step(False, 10_000))


if __name__ == "__main__":
    unittest.main()
