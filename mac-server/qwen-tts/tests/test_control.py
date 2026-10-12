import importlib.machinery
import importlib.util
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import call, patch

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
loader = importlib.machinery.SourceFileLoader("qwenttsctl_under_test", str(SOURCE / "qwenttsctl"))
spec = importlib.util.spec_from_loader(loader.name, loader)
control = importlib.util.module_from_spec(spec)
loader.exec_module(control)


class Clock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class ControlTests(unittest.TestCase):
    def test_stop_waits_until_asynchronous_unload_is_missing(self):
        clock = Clock()
        prints = iter([0, 0, 0, 113])

        def launch(*args, **kwargs):
            return SimpleNamespace(returncode=next(prints) if args[0] == "print" else 0)

        with patch.object(control, "time", clock), patch.object(control, "launchctl", side_effect=launch) as command:
            control.stop()
        self.assertEqual(command.call_args_list, [
            call("disable", control.TARGET),
            call("print", control.TARGET, allow_missing=True),
            call("bootout", control.TARGET, allow_missing=True),
            call("print", control.TARGET, allow_missing=True),
            call("print", control.TARGET, allow_missing=True),
            call("print", control.TARGET, allow_missing=True),
        ])
        self.assertGreater(clock.now, 0)

    def test_stop_already_missing_is_idempotent(self):
        with patch.object(control, "launchctl", return_value=SimpleNamespace(returncode=113)) as command:
            control.stop()
        self.assertEqual([item.args[0] for item in command.call_args_list], ["disable", "print"])

    def test_stop_reports_timeout_instead_of_claiming_stopped(self):
        clock = Clock()
        with patch.object(control, "time", clock), \
             patch.object(control, "STOP_TIMEOUT", 1), \
             patch.object(control, "launchctl", return_value=SimpleNamespace(returncode=0)):
            with self.assertRaisesRegex(RuntimeError, "still unloading"):
                control.stop()
        self.assertLessEqual(clock.now, 1 + control.POLL_INTERVAL)

    def test_start_bootstraps_after_unloading_job_disappears(self):
        clock = Clock()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "service.env").touch()
            (path / "service.plist").touch()
            states = [
                {"loaded": True, "pid": 101, "ready": False},
                {"loaded": False, "pid": None, "ready": False},
                {"loaded": True, "pid": 202, "ready": False},
                {"loaded": True, "pid": 202, "ready": True},
            ]
            with patch.object(control, "time", clock), \
                 patch.object(control, "PLIST", path / "service.plist"), \
                 patch.object(control, "DEFAULT_CONFIG", path), \
                 patch.object(control, "state", side_effect=states), \
                 patch.object(control, "launchctl", return_value=SimpleNamespace(returncode=0)) as command:
                control.start()
            self.assertEqual(command.call_args_list, [
                call("enable", control.TARGET),
                call("bootstrap", control.DOMAIN, str(path / "service.plist")),
            ])

    def test_start_leaves_healthy_running_job_alone(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "service.env").touch()
            (path / "service.plist").touch()
            with patch.object(control, "PLIST", path / "service.plist"), \
                 patch.object(control, "DEFAULT_CONFIG", path), \
                 patch.object(control, "state", return_value={"loaded": True, "pid": 101, "ready": True}), \
                 patch.object(control, "launchctl", return_value=SimpleNamespace(returncode=0)) as command:
                control.start()
            command.assert_called_once_with("enable", control.TARGET)


if __name__ == "__main__":
    unittest.main()
