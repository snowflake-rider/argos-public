# Native C webcam validation — 2026-10-10

Target: `pi0805:/home/pi/argos-pi/camera-stream`.

- Default C build and `ENABLE_LEGACY_NATS=1` build both passed with
  `-std=c11 -Wall -Wextra -Werror` on the Pi.
- `nm build/argos-camera` contained no NATS symbols. `--transport nats`
  failed explicitly in the default binary. The Python legacy entry point
  also failed explicitly without `ARGOS_ENABLE_LEGACY_NATS=1`.
- Mac adapter: 13 tests passed, covering framing, partial reads, invalid
  lengths, duplicate sequence/run rejection, final delivery acknowledgment,
  legacy gating, and preservation/retry of pending cloud uploads.
- Preserved Python camera/recording tests: 10 passed on the Pi with the
  legacy flag enabled.
- Actual webcam, default C build, 640×480 at requested 30 fps for 13 seconds:
  379 frames sent, 379 decoded from three H.264 MP4 clips, no recorder drops
  or source sequence gaps. All three GCS SHA-256 metadata values matched the
  downloaded files and Pub/Sub events. FFmpeg decoded every clip without errors.
  Session: `20261010T042601-dffc6325a2da416abe976cba010ce3f9`.
- Final EOF acknowledgment was added after the initial test exposed trailing
  frames being lost when the SSH helper closed its tunnel. It confirms adapter
  receipt; durable recording still depends on encoding and successful uploads.
- Actual webcam, optional C Core NATS build: 78 frames sent and received by the
  preserved Python receiver. JetStream remains in the preserved Python path.
- Two concurrent LocalCloud Pub/Sub pull clients sharing one temporary
  subscription processed 20 unique test messages, 10 each, with no duplicates
  in that test. This verifies work distribution, not fairness, autoscaling,
  exactly-once delivery, or performance under load. Test resources were deleted.

Machine-readable reports on the Mac:
`mac-server/video-ingest/validation-c.json` and
`mac-server/localcloud/worker-distribution-result.json`.

The Mac recorder remains running with the LocalCloud input adapter. Webcam
capture and test tunnels were stopped after validation. Start a new session
with `python3 camera-stream/run-localcloud.py` from the Mac Argos workspace.
