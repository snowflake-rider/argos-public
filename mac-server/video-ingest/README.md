# Current recording pipeline

Pi webcam C publisher → TCP over SSH through Tailscale → Mac recorder → persistent
`argos-recordings` Docker volume + **NATS JetStream** clip events → PostgreSQL
`argos.app.telemetry`.

Recorder Compose file: `mac-server/video-ingest/compose.yaml`.

Start capture with `python3 camera-stream/run-jetstream.py` from the workspace.
The recorder remains running and starts a recording when frames arrive. Files
are saved create-only, checked by SHA-256, and fsynced before publishing their
references. A failed broker publish retains the spool segment for retry.

See [the primary messaging instructions](../nats/README.md) for startup, export,
limits and validation.

## Buffering and recording limits

- Only finalized segments listed by FFmpeg are stored. Active MP4 files are
  never advertised as complete.
- The persistent `argos-pubsub-pilot_video-spool` Docker volume retains closed
  segments until both the file save and the JetStream publish succeed. Failures
  are retried. Restarting the recorder scans the same spool for pending
  segments. The volume name and the `argos-video-pilot` storage prefix are
  existing data identities, not references to a running pilot.
- A crash can lose the current unfinished segment. There is no replay recovery
  for video frames missed while the recorder, Mac, or network is unavailable.
- Recording uses received-frame wall-clock timing. It is not a source sensor
  timestamp or a precise synchronization contract with GPS.
- Recording queues hold up to 60 frames per source, with at most two concurrent
  source runs. Overflow drops are counted. Pending MP4 storage is capped at
  approximately 2 GiB, and capture pauses if free spool-disk space falls below
  1 GiB. Existing pending files are retained; new frames can be missed while
  capacity is exhausted.
- Consumers should deduplicate clip events on `event_id`, because retries can
  publish the same event again.

## Tests

From the project root:

```sh
PYTHONPATH=mac-server/video-ingest mac-server/ingest/.venv/bin/python \
  -m unittest discover -s mac-server/video-ingest -p 'test_*.py' -v
```

Requires NATS Python 2.16.0; the recorder image also installs FFmpeg.
