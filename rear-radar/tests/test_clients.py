import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api_client import legacy_targets
from pi_radar import DANGER, UNKNOWN, Radar, judge
from protocol import parse_frame
from receiver import RadarState

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
try:
    import pygame
    from pi_radar_gui import Screen, State, apply_snapshot
except ImportError:
    pygame = None


def options():
    return SimpleNamespace(danger=10, warning=30, danger_ttc=2, warning_ttc=4,
                           fullscreen=False, size=(1024, 600), mirror=False,
                           no_lora=True, ble=False, demo=False)


class ClientTests(unittest.TestCase):
    def test_mapping_preserves_warning_and_blocks_unavailable_targets(self):
        state = RadarState()
        state.connection(True, "test")
        state.accept(parse_frame(b"T,1,1,0,-5,8,1,30,100"))
        snapshot = state.snapshot()
        targets = legacy_targets(snapshot)
        self.assertEqual(judge(targets, options())[0], DANGER)
        self.assertEqual(targets[0]["angle"], -5)
        self.assertEqual(legacy_targets({**snapshot, "status": "stale"}), [])
        self.assertEqual(legacy_targets({**snapshot, "stale": True}), [])

    def test_console_direct_ble_fragmentation_and_missing(self):
        radar = Radar(options())
        radar.on_notify(None, b"T,1,1,0,-5,8,")
        self.assertEqual(radar.level, UNKNOWN)
        radar.on_notify(None, b"1,30,100\n")
        self.assertEqual(radar.level, DANGER)
        radar.on_notify(None, b"N,2\n")
        self.assertEqual(radar.level, UNKNOWN)

    @unittest.skipIf(pygame is None, "install the gui extra to test pygame")
    def test_gui_api_missing_stale_and_recovery(self):
        state = State()
        receiver = RadarState()
        receiver.connection(True, "test")
        receiver.accept(parse_frame(b"T,1,1,0,0,5,1,20,100"))
        snapshot = receiver.snapshot()
        apply_snapshot(state, options(), snapshot)
        self.assertEqual(state.level, DANGER)
        self.assertEqual(state.rx, 1)
        for status in ("stale", "disconnected", "radar_missing", "waiting"):
            apply_snapshot(state, options(), {**snapshot, "status": status})
            self.assertEqual(state.level, UNKNOWN)
            self.assertEqual(state.targets, [])
        apply_snapshot(state, options(), snapshot)
        self.assertEqual(state.level, DANGER)

    @unittest.skipIf(pygame is None, "install the gui extra to test pygame")
    def test_gui_waiting_and_stale_render_unknown(self):
        pygame.init()
        try:
            screen = Screen(options())
            state = State()
            state.connected = True
            titles = []
            original = screen.text

            def capture(text, *args, **kwargs):
                titles.append(text)
                return original(text, *args, **kwargs)

            screen.text = capture
            for stale in (False, True):
                if stale:
                    state.radar_ok = True
                    state.set_targets([{"angle": 0, "dist": 5, "dir": 1, "speed": 30, "snr": 100}], options())
                    state.frame_time -= 3
                screen.draw(state)
                self.assertTrue(any(text.startswith("UNKNOWN") for text in titles))
                self.assertFalse(any(text.startswith("SAFE") or text.startswith("DANGER") for text in titles))
                titles.clear()
        finally:
            pygame.quit()


if __name__ == "__main__":
    unittest.main()
