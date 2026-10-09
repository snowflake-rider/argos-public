"""Test MP4 finalization using FFmpeg-generated JPEGs; no camera/NATS needed."""
import asyncio
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from recording import Mp4Recorder


class RecordingTests(unittest.IsolatedAsyncioTestCase):
    async def test_mp4_is_playable_and_not_overwritten(self):
        jpeg = subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error',
            '-f', 'lavfi', '-i', 'color=c=blue:s=160x120', '-frames:v', '1',
            '-c:v', 'mjpeg', '-f', 'image2pipe', 'pipe:1'], check=True, capture_output=True).stdout
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'test.mp4'
            recorder = Mp4Recorder(path, 10)
            await recorder.start()
            try:
                for _ in range(12):
                    recorder.submit(jpeg)
                    await asyncio.sleep(.1)
            finally:
                await recorder.close()
            probe = subprocess.run(['ffprobe', '-v', 'error', '-count_frames',
                '-show_streams', '-show_format', '-of', 'json', str(path)],
                capture_output=True, text=True, check=True)
            video = json.loads(probe.stdout)['streams'][0]
            self.assertEqual(video['codec_name'], 'h264')
            self.assertEqual(int(video['nb_read_frames']), 12)
            self.assertGreater(float(video['duration']), .8)
            self.assertLess(float(video['duration']), 2)
            self.assertEqual(recorder.dropped, 0)
            self.assertFalse(recorder.partial.exists())
            before = path.read_bytes()
            with self.assertRaises(FileExistsError):
                await Mp4Recorder(path, 10).start()
            self.assertEqual(path.read_bytes(), before)

    async def test_empty_stream_is_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            recorder = Mp4Recorder(Path(temp) / 'empty.mp4', 10)
            await recorder.start()
            with self.assertRaises(RuntimeError):
                await recorder.close()
            self.assertFalse(recorder.path.exists())


if __name__ == '__main__':
    unittest.main()
