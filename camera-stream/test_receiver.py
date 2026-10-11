"""Exercise the receiver callback/MP4 lifecycle with an in-memory NATS client."""
import asyncio
import json
from pathlib import Path
import subprocess
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import camera_nats as camera


class ReceiverTests(unittest.IsolatedAsyncioTestCase):
    async def test_callback_records_and_shutdown_finalizes(self):
        jpeg = subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error',
            '-f', 'lavfi', '-i', 'color=c=blue:s=160x120', '-frames:v', '1',
            '-c:v', 'mjpeg', '-f', 'image2pipe', 'pipe:1'], check=True, capture_output=True).stdout
        callbacks = {}
        subscription = SimpleNamespace(unsubscribe=AsyncMock())

        async def subscribe(subject, cb, **kwargs):
            callbacks[subject] = cb
            return subscription

        nc = SimpleNamespace(jetstream=lambda: None, subscribe=subscribe,
                             flush=AsyncMock(), publish=AsyncMock(), close=AsyncMock())
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'received.mp4'
            report = Path(temp) / 'report.json'
            args = SimpleNamespace(url='unused', run='test', mode='core', size='160x120',
                                   fps=10, record=str(path), seconds=5, port=0, output=str(report))
            with patch.object(camera, 'connect', AsyncMock(return_value=nc)):
                task = asyncio.create_task(camera.receive(args))
                try:
                    async def wait_ready():
                        while 'argos.camera.test.test.frame' not in callbacks:
                            if task.done():
                                await task
                            await asyncio.sleep(.01)
                    await asyncio.wait_for(wait_ready(), 3)
                    callback = callbacks['argos.camera.test.test.frame']
                    await callback(SimpleNamespace(data=b'invalid'))
                    for i in range(5):
                        message = camera.HEADER.pack(i, time.monotonic_ns(), 0) + jpeg
                        await callback(SimpleNamespace(data=message))
                        await asyncio.sleep(.1)
                    # This is the same cancellation path used by Ctrl+C/SIGTERM.
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                finally:
                    if not task.done():
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
            result = json.loads(report.read_text())
            self.assertEqual(result['frames'], 5)
            self.assertEqual(result['recording']['frames_written'], 5)
            self.assertTrue(result['recording']['finalized'])
            self.assertTrue(path.is_file())
            nc.close.assert_awaited_once()
            subscription.unsubscribe.assert_awaited_once()


if __name__ == '__main__':
    unittest.main()
