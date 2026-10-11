import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class LauncherTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        for name, body in (("docker", 'printf "%s\\n" "$@"'),
                           ("getent", 'printf "video:x:44:\\n"'),
                           ("id", 'printf "1000\\n"')):
            stub = directory / name
            stub.write_text("#!/bin/sh\n" + body + "\n")
            stub.chmod(0o755)
        self.environment = dict(os.environ, PATH=str(directory) + os.pathsep + os.environ["PATH"],
                                ARGOS_MODELS_DIR=str(directory / "models"),
                                ARGOS_YOLO_IMAGE="pinned-test-image", ARGOS_RUN_USER="nano-test-user")

    def launch(self, *args, check=True):
        return subprocess.run(["bash", str(ROOT / "run-jetson.sh"), *args],
                              env=self.environment, text=True, capture_output=True,
                              check=check, timeout=5)

    def test_mounts_selected_camera_and_actual_checkout(self):
        for supplied in (("--camera", "/dev/video2"), ("--camera=/dev/video2",)):
            with self.subTest(supplied=supplied):
                argv = self.launch(*supplied).stdout.splitlines()
                self.assertEqual(argv[argv.index("--device") + 1], "/dev/video2")
                self.assertIn(str(ROOT) + ":/app", argv)
                self.assertIn("pinned-test-image", argv)

    def test_replay_fixture_and_help_do_not_require_webcam(self):
        for supplied in (("--replay-url", "http://mac/replay.ts"),
                         ("--replay-url=http://mac/replay.ts",),
                         ("--image", "/models/bus.jpg"), ("--image=/models/bus.jpg",),
                         ("--validate-model",), ("--help",)):
            with self.subTest(supplied=supplied):
                self.assertNotIn("--device", self.launch(*supplied).stdout.splitlines())

    def test_missing_camera_argument_fails_before_docker(self):
        result = self.launch("--camera", check=False)
        self.assertEqual(result.returncode, 2)
        self.assertIn("requires a device path", result.stderr)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
