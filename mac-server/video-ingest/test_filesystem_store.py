import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch

from filesystem_store import save_file
from recorder import Cloud,atomic_json,upload_ready


class FilesystemTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name); self.target=self.root/'recordings'; self.target.mkdir()
        self.source=self.root/'clip.mp4'; self.source.write_bytes(b'closed clip')
        self.sha=hashlib.sha256(self.source.read_bytes()).hexdigest()

    def test_idempotent_save_and_collision_preservation(self):
        first=save_file(self.target,'bucket','session/clip.mp4',self.source,self.sha)
        self.assertEqual(first.read_bytes(),b'closed clip')
        self.assertEqual(save_file(self.target,'bucket','session/clip.mp4',self.source,self.sha),first)
        self.source.write_bytes(b'different')
        digest=hashlib.sha256(self.source.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError,'different content'):
            save_file(self.target,'bucket','session/clip.mp4',self.source,digest)
        self.assertEqual(first.read_bytes(),b'closed clip')

    def test_paths_cannot_escape_volume(self):
        for key in ('../escape','/escape','a/../../escape','a//b'):
            with self.subTest(key=key),self.assertRaises(ValueError):
                save_file(self.target,'bucket',key,self.source,self.sha)

    def test_initialization_creates_recording_root(self):
        root=self.root/'new-recordings'
        with patch.dict(os.environ,{'RECORDING_ROOT':str(root)}):
            Cloud().initialize()
        self.assertTrue(root.is_dir())

    def test_failed_event_keeps_spool_and_retry_reuses_stored_file(self):
        session=self.root/'spool'/'test'; session.mkdir(parents=True)
        atomic_json(session/'session.json',{'session':'test','source_run':'test'})
        (session/'segments.csv').write_text('segment-000000.mp4,0,1\n')
        clip=session/'segment-000000.mp4'; clip.write_bytes(b'closed clip')
        cloud=Cloud.__new__(Cloud)
        cloud.recording_root=self.target; cloud.js=Mock(); cloud.loop=None
        future=Mock(); future.result.side_effect=TimeoutError('broker unavailable')
        submit=patch('recorder.asyncio.run_coroutine_threadsafe',return_value=future)
        submit.start(); self.addCleanup(submit.stop)
        with self.assertRaises(TimeoutError): upload_ready(session.parent,cloud)
        future.cancel.assert_called_once()
        self.assertTrue(clip.exists())
        stored=self.target/'argos-video-pilot/pi0805/test/segment-000000.mp4'
        self.assertEqual(stored.read_bytes(),b'closed clip')
        future.result.side_effect=None
        self.assertEqual(upload_ready(session.parent,cloud),1)
        self.assertFalse(clip.exists())
        receipt=json.loads(clip.with_suffix('.uploaded.json').read_text())
        self.assertEqual(receipt['storage_backend'],'filesystem')
        self.assertEqual(receipt['sha256'],self.sha)


if __name__=='__main__': unittest.main()
