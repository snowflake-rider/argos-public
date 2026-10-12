"""Record Pi webcam frames to persistent storage and publish JetStream references."""
import asyncio
import csv
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import signal
import struct
import time
import uuid

from ingress import TcpIngress
from filesystem_store import save_file

log = logging.getLogger("argos.video")
HEADER = struct.Struct("!QQq")
SPOOL = Path(os.environ.get("VIDEO_SPOOL", "/spool"))
BUCKET = "argos-video-pilot"
SEGMENT_SECONDS = 5
IDLE_SECONDS = 3
MAX_SPOOL_BYTES = 2 * 1024**3
MIN_FREE_BYTES = 1024**3


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w") as file:
        json.dump(value, file, indent=2)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temporary, path)


class Cloud:
    def __init__(self):
        self.nc = self.js = None
        self.recording_root = Path(os.environ.get('RECORDING_ROOT','/recordings'))

    async def connect_events(self):
        import nats
        self.loop = asyncio.get_running_loop()
        self.nc = await nats.connect(os.environ['NATS_URL'],
            **json.loads(Path(os.environ['NATS_AUTH_FILE']).read_text()),
            inbox_prefix='_INBOX.recorder', max_reconnect_attempts=-1)
        self.js = self.nc.jetstream()

    def initialize(self):
        self.recording_root.mkdir(parents=True,exist_ok=True)

    def upload(self, path, event):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        event = dict(event, sha256=digest, bytes=path.stat().st_size)
        event['storage_backend']='filesystem'
        if shutil.disk_usage(self.recording_root).free < path.stat().st_size + MIN_FREE_BYTES:
            raise OSError('Recording storage low on space; segment retained in spool')
        save_file(self.recording_root,BUCKET,event['object'],path,digest)
        event['storage_volume']='argos-recordings'
        encoded = json.dumps(event, sort_keys=True).encode()
        # upload() runs in a thread; the NATS connection belongs to the main
        # loop. Only a confirmed JetStream publish permits local deletion.
        future = asyncio.run_coroutine_threadsafe(self.js.publish(
            'argos.video.segment.available', encoded,
            headers={'Nats-Msg-Id': event['event_id'],
                     'Nats-Expected-Stream': 'ARGOS_EVENTS'}, timeout=10), self.loop)
        try:
            future.result(timeout=15)
        except Exception:
            future.cancel()
            raise
        return event


class Recording:
    def __init__(self, spool, run):
        self.run = run
        self.directory = spool / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex)
        self.directory.mkdir(parents=True)
        self.queue = asyncio.Queue(maxsize=60)
        self.last_frame = time.monotonic()
        self.frames = self.dropped = self.source_gaps = 0
        self.last_sequence = None
        self.process = self.task = self.logfile = None
        atomic_json(self.directory / "session.json", {
            "session": self.directory.name, "source_run": run,
            "source": "pi0805-webcam", "started_at": utc_now(),
        })

    async def start(self):
        self.logfile = (self.directory / "ffmpeg.log").open("wb")
        self.process = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-loglevel", "warning", "-nostdin", "-n",
            "-f", "mjpeg", "-use_wallclock_as_timestamps", "1", "-framerate", "30",
            "-probesize", "32", "-analyzeduration", "0", "-i", "pipe:0", "-an",
            "-vf", "setpts=PTS-STARTPTS", "-c:v", "libx264", "-preset", "ultrafast",
            "-pix_fmt", "yuv420p", "-fps_mode", "vfr", "-enc_time_base", "1:1000000",
            "-force_key_frames", "expr:gte(t,n_forced*1)",
            "-f", "segment", "-segment_time", str(SEGMENT_SECONDS),
            "-reset_timestamps", "1", "-segment_format", "mp4",
            "-segment_format_options", "movflags=+faststart",
            "-segment_list", "segments.csv", "-segment_list_type", "csv",
            "segment-%06d.mp4", cwd=self.directory,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL, stderr=self.logfile,
        )
        self.task = asyncio.create_task(self.write())
        log.info("Recording started: run=%s session=%s", self.run, self.directory.name)

    def submit(self, sequence, jpeg):
        self.last_frame = time.monotonic()
        if self.last_sequence is not None:
            self.source_gaps += max(0, sequence - self.last_sequence - 1)
        self.last_sequence = sequence
        if self.queue.full():
            self.dropped += 1
        else:
            self.queue.put_nowait(jpeg)

    async def write(self):
        while True:
            jpeg = await self.queue.get()
            if jpeg is None:
                return
            self.process.stdin.write(jpeg)
            await asyncio.wait_for(self.process.stdin.drain(), timeout=10)
            self.frames += 1

    async def close(self):
        success = False
        try:
            if not self.task.done():
                await asyncio.wait_for(self.queue.put(None), timeout=10)
            await asyncio.wait_for(self.task, timeout=15)
            self.process.stdin.close()
            await asyncio.wait_for(self.process.wait(), timeout=20)
            success = self.process.returncode == 0
            if not success:
                raise RuntimeError(f"FFmpeg failed for {self.run}: exit {self.process.returncode}")
        finally:
            if self.task and not self.task.done():
                self.task.cancel()
                await asyncio.gather(self.task, return_exceptions=True)
            if self.process and self.process.returncode is None:
                self.process.kill()
                await self.process.wait()
            if self.logfile:
                self.logfile.close()
            atomic_json(self.directory / "finished.json", {
                "finished_at": utc_now(), "frames_written": self.frames,
                "recorder_drops": self.dropped, "source_sequence_gaps": self.source_gaps,
                "clean_shutdown": success,
            })
            log.info("Recording stopped: run=%s frames=%s drops=%s source_gaps=%s",
                     self.run, self.frames, self.dropped, self.source_gaps)


def upload_ready(spool, cloud):
    """Only CSV-listed segments are finalized; active MP4 files stay local."""
    uploaded = 0
    for listing in sorted(spool.glob("*/segments.csv")):
        session = json.loads((listing.parent / "session.json").read_text())
        for row in csv.reader(listing.read_text().splitlines()):
            if len(row) != 3 or not re.fullmatch(r"segment-\d{6}\.mp4", row[0]):
                continue
            path = listing.parent / row[0]
            receipt = path.with_suffix(".uploaded.json")
            if receipt.exists():
                path.unlink(missing_ok=True)
                continue
            if not path.is_file():
                continue
            object_name = f"pi0805/{session['session']}/{path.name}"
            event = dict(session, bucket=BUCKET, object=object_name, event_id=object_name,
                         segment_start_seconds=float(row[1]), segment_end_seconds=float(row[2]),
                         finalized_observed_at=utc_now())
            result = cloud.upload(path, event)
            # Retain bytes until both object upload and event publication succeed.
            atomic_json(receipt, result)
            path.unlink()
            uploaded += 1
            log.info("Stored: %s/%s (%s bytes)", BUCKET, object_name, result["bytes"])
    return uploaded


async def run():
    SPOOL.mkdir(parents=True, exist_ok=True)
    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    cloud = Cloud()
    try:
        await cloud.connect_events()
        while not stop.is_set():
            try:
                await asyncio.to_thread(cloud.initialize)
                break
            except Exception as exc:
                log.warning("Waiting for storage (%s)", type(exc).__name__)
                try:
                    await asyncio.wait_for(stop.wait(), 5)
                except asyncio.TimeoutError:
                    pass
        if stop.is_set():
            return
        await receive(stop, cloud)
    finally:
        if cloud.nc:
            await cloud.nc.drain()


async def receive(stop, cloud):
    recordings = {}
    accepting = True
    dropped_total = 0
    upload_count = 0
    upload_error = None
    async def frame(run_id, sequence, jpeg):
        nonlocal dropped_total
        if not accepting:
            dropped_total += 1
            return
        recording = recordings.get(run_id)
        if recording is None:
            if len(recordings) >= 2:
                dropped_total += 1
                return
            recording = Recording(SPOOL, run_id)
            await recording.start()
            recordings[run_id] = recording
        recording.submit(sequence, jpeg)

    ingress = TcpIngress(frame)
    await ingress.start()
    log.info("Ready: bucket=%s segment_target=%ss", BUCKET, SEGMENT_SECONDS)

    async def uploads():
        nonlocal upload_count, upload_error
        while not stop.is_set():
            try:
                upload_count += await asyncio.to_thread(upload_ready, SPOOL, cloud)
                upload_error = None
            except Exception as exc:
                upload_error = type(exc).__name__
                log.warning("Upload deferred (%s); finalized video retained for retry", upload_error)
            try:
                await asyncio.wait_for(stop.wait(), 2)
            except asyncio.TimeoutError:
                pass
    uploader = asyncio.create_task(uploads())
    try:
        while not stop.is_set():
            used = 0
            for file in SPOOL.glob("*/*.mp4"):
                try:
                    used += file.stat().st_size
                except FileNotFoundError:
                    pass  # The upload thread just confirmed and removed it.
            accepting = used < MAX_SPOOL_BYTES and shutil.disk_usage(SPOOL).free > MIN_FREE_BYTES
            for run_id, recording in list(recordings.items()):
                if (time.monotonic() - recording.last_frame > IDLE_SECONDS
                        or recording.task.done() or not accepting):
                    del recordings[run_id]
                    try:
                        await recording.close()
                    except Exception:
                        log.exception("Recording finalization failed; closed segments remain retryable")
            atomic_json(SPOOL / "status.json", {
                "updated_at": utc_now(), "connected": ingress.connected, "transport": "tcp",
                "event_transport": "jetstream", "storage_backend": "filesystem",
                "events_connected": bool(cloud.nc and cloud.nc.is_connected),
                "accepting_frames": accepting, "active_runs": list(recordings),
                "uploaded_segments_this_process": upload_count, "last_upload_error": upload_error,
                "spool_bytes": used, "capacity_dropped_frames": dropped_total,
            })
            try:
                await asyncio.wait_for(stop.wait(), 1)
            except asyncio.TimeoutError:
                pass
    finally:
        await ingress.close()
        for recording in recordings.values():
            try:
                await recording.close()
            except Exception:
                log.exception("Could not finalize active recording on shutdown")
        await uploader
        try:
            await asyncio.to_thread(upload_ready, SPOOL, cloud)
        except Exception as exc:
            log.warning("Pending uploads kept for next start (%s)", type(exc).__name__)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(run())
