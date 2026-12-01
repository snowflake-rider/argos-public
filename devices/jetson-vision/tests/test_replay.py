import contextlib
import io
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from detector import LatestFrames, parse_args


class ReplayTest(unittest.TestCase):
    def test_replay_is_validation_and_cannot_be_mixed_with_live_input(self):
        self.assertEqual(parse_args([]).source_kind, "webcam")
        self.assertEqual(parse_args(["--replay-url", "http://192.168.2.1:8088/replay.ts"])
                         .source_kind, "validation")
        for argv in (["--replay-url", ""], ["--replay-url", "file:///video.mp4"],
                     ["--replay-url", "http://mac/replay.ts", "--camera", "/dev/video0"],
                     ["--replay-url", "http://mac/replay.ts", "--image", "bus.jpg"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    parse_args(argv)

    def test_slow_consumer_gets_newest_frame_and_disconnect_is_an_error(self):
        frames = iter([(True, "old-frame"), (True, "new-frame")])
        delivered = threading.Event()
        disconnect = threading.Event()
        def read():
            try:
                return next(frames)
            except StopIteration:
                delivered.set()
                disconnect.wait(3)
                return False, None
        capture = Mock()
        capture.isOpened.return_value = True
        capture.read.side_effect = read
        cv2 = SimpleNamespace(VideoCapture=Mock(return_value=capture), CAP_FFMPEG=1900,
                              CAP_PROP_OPEN_TIMEOUT_MSEC=53,
                              CAP_PROP_READ_TIMEOUT_MSEC=54, CAP_PROP_N_THREADS=70)
        with patch.dict(sys.modules, {"cv2": cv2}):
            source = LatestFrames("http://mac/replay.ts", replay=True)
            try:
                self.assertTrue(delivered.wait(2))
                serial, captured_at, frame = source.get(0)
                self.assertEqual(serial, 2)
                self.assertEqual(frame, "new-frame")
                self.assertGreater(captured_at, 0)
                disconnect.set()
                with self.assertRaisesRegex(RuntimeError, "stopped delivering frames"):
                    source.get(serial)
            finally:
                disconnect.set()
                source.close()
        capture.release.assert_called_once()


if __name__ == "__main__":
    unittest.main()
