"""Bounded, optional receiver-side MJPEG -> H.264 MP4 recording."""
import asyncio
import os
from pathlib import Path


class Mp4Recorder:
    def __init__(self, path, fps):
        self.path = Path(path).resolve()
        self.partial = self.path.with_suffix('.partial.mp4')
        self.fps = fps
        self.queue = asyncio.Queue(maxsize=60)
        self.frames = 0
        self.dropped = 0
        self.process = None
        self.task = None
        self.finalized = False

    async def start(self):
        if self.path.exists() or self.partial.exists():
            raise FileExistsError(f'Recording already exists: {self.path} or {self.partial}')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # The output gets its final name only after FFmpeg writes the MP4 trailer.
        self.process = await asyncio.create_subprocess_exec(
            'ffmpeg', '-hide_banner', '-loglevel', 'error', '-n',
            '-f', 'mjpeg', '-use_wallclock_as_timestamps', '1',
            '-framerate', str(self.fps), '-probesize', '32', '-analyzeduration', '0',
            '-i', 'pipe:0', '-an', '-vf', 'setpts=PTS-STARTPTS',
            '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p',
            '-fps_mode', 'vfr', '-enc_time_base', '1:1000000',
            '-video_track_timescale', '1000000', '-movflags', '+faststart', str(self.partial),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL)
        self.task = asyncio.create_task(self._write())

    def submit(self, jpeg):
        # Do not stall the live viewer if the recording encoder falls behind.
        if self.queue.full():
            self.dropped += 1
            return
        self.queue.put_nowait(jpeg)

    async def _write(self):
        while True:
            jpeg = await self.queue.get()
            if jpeg is None:
                break
            self.process.stdin.write(jpeg)
            await asyncio.wait_for(self.process.stdin.drain(), timeout=10)
            self.frames += 1

    def stats(self):
        return {'path': str(self.path), 'frames_written': self.frames,
                'queue_frames': self.queue.qsize(), 'dropped_frames': self.dropped,
                'finalized': self.finalized}

    async def close(self):
        if self.process is None:
            return
        try:
            if not self.task.done():
                await asyncio.wait_for(self.queue.put(None), timeout=10)
            await asyncio.wait_for(self.task, timeout=15)
            self.process.stdin.close()
            await asyncio.wait_for(self.process.wait(), timeout=30)
            if self.process.returncode != 0 or self.frames == 0:
                raise RuntimeError(f'MP4 recording failed (FFmpeg exit {self.process.returncode})')
            # Publish without replacing a file created by another process.
            os.link(self.partial, self.path)
            self.partial.unlink()
            self.finalized = True
        finally:
            if not self.task.done():
                self.task.cancel()
                await asyncio.gather(self.task, return_exceptions=True)
            if self.process.returncode is None:
                self.process.kill()
                await self.process.wait()
