from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from recorder import atomic_json, upload_ready


class UploadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.spool = Path(self.temp.name)
        self.session = self.spool / "session-one"
        self.session.mkdir()
        atomic_json(self.session / "session.json", {"session": "session-one", "source_run": "test"})
        self.path = self.session / "segment-000000.mp4"
        self.path.write_bytes(b"test-closed-video")
        self.cloud = Mock()
        self.cloud.upload.side_effect = lambda path, event: dict(event, bytes=path.stat().st_size)

    def finalize(self):
        (self.session / "segments.csv").write_text("segment-000000.mp4,0.0,5.0\n")

    def test_active_file_is_not_uploaded(self):
        self.assertEqual(upload_ready(self.spool, self.cloud), 0)
        self.cloud.upload.assert_not_called()
        self.assertTrue(self.path.exists())

    def test_failed_upload_retains_file_then_retries_once(self):
        self.finalize()
        succeed = self.cloud.upload.side_effect
        self.cloud.upload.side_effect = TimeoutError("offline")
        with self.assertRaises(TimeoutError):
            upload_ready(self.spool, self.cloud)
        self.assertTrue(self.path.exists())
        self.assertFalse(self.path.with_suffix(".uploaded.json").exists())
        self.cloud.upload.side_effect = succeed
        self.assertEqual(upload_ready(self.spool, self.cloud), 1)
        self.assertFalse(self.path.exists())
        self.cloud.upload.reset_mock()
        self.assertEqual(upload_ready(self.spool, self.cloud), 0)
        self.cloud.upload.assert_not_called()

    def test_receipt_recovers_crash_before_local_delete(self):
        self.finalize()
        atomic_json(self.path.with_suffix(".uploaded.json"), {"confirmed": True})
        upload_ready(self.spool, self.cloud)
        self.assertFalse(self.path.exists())
        self.cloud.upload.assert_not_called()

    def test_manifest_cannot_escape_session_directory(self):
        (self.session / "segments.csv").write_text("../segment-000000.mp4,0,5\n")
        self.assertEqual(upload_ready(self.spool, self.cloud), 0)
        self.cloud.upload.assert_not_called()


if __name__ == "__main__":
    unittest.main()
