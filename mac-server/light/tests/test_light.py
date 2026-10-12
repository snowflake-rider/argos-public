import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from argos_light import Decider, moving, OFF_AFTER_SECONDS, ON_AFTER_SECONDS


def reading(speed=12.0, has_fix=True, age=1.0):
    return {"point": {"speed_kmh": speed}, "has_fix": has_fix, "age_seconds": age}


class MovingTests(unittest.TestCase):
    def test_fresh_fix_at_riding_speed(self):
        self.assertTrue(moving(reading()))

    def test_missing_or_invalid_data_is_not_riding(self):
        for value in (None, {}, {"point": None, "has_fix": False, "age_seconds": None},
                      reading(speed=None), reading(has_fix=False), reading(age=None),
                      reading(age=60), reading(age=-5), reading(speed=4.9), reading(speed=True)):
            with self.subTest(value=value):
                self.assertFalse(moving(value))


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
