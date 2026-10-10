# Pi webcam implementation: native C

The deployed webcam publisher is built from `src/main.c` and `src/localcloud.c`
(the latter is the existing TCP adapter name). Build it on the Pi with `make`;
the executable is `build/argos-camera`. The default transport is TCP to the
master recorder over the private Mesh/SSH connection. The master publishes
recording references to JetStream. No Python runs in this capture/publish path.

Legacy Core NATS C code remains in `src/legacy_nats.c`, compiled only with
`ENABLE_LEGACY_NATS=1` and the existing `ARGOS_ENABLE_LEGACY_NATS` guard.
The older Python experiment below is retained as historical code, not the
active Pi implementation. New Pi runtime code belongs in `src/` and must be C.

Run `make test` for native C loopback tests of frame encoding, fragmented replies,
and rejected handshakes/delivery acknowledgements. These tests need no webcam.

## Historical Python experiment

# Pi camera → Mac: NATS / JetStream latency experiment

Separate from `gps-sensor-c`. Pi source: `/home/pi/argos-pi/camera-stream/camera.py`.
This Python prototype copies native MJPEG from `/dev/video0` through FFmpeg;
it does not re-encode, capture audio, install a service, or alter GPS code.
The webcam also advertises H.264 and HEVC for later experiments.

## Setup with uv (Pi and Mac)

This directory is a uv project: `pyproject.toml` defines dependencies and
`uv.lock` pins them. Python 3.11+ is required; FFmpeg must be installed separately
(with `libx264` on the Mac for MP4 recording). From this directory on each machine:

```sh
uv sync --locked
```

If uv is missing, use the [official uv installer](https://docs.astral.sh/uv/getting-started/installation/).
Always run commands from `camera-stream`, or use `uv run --project /path/to/camera-stream`.
Copy `camera.py`, `recording.py`, `pyproject.toml`, and `uv.lock` together when
updating the other machine. `uv run` manages `.venv`; activation and pip commands
are unnecessary.

## Run in this order

1. **Mac:** ensure the existing Argos NATS broker is running at
   `127.0.0.1:4222`, with JetStream enabled for `js-file` / `js-memory`.
   In a terminal, start this tunnel and leave it running:

   ```sh
   ssh -N -o ExitOnForwardFailure=yes \
     -R 127.0.0.1:14223:127.0.0.1:4222 pi0805
   ```

   This command runs on the Mac. It exposes the Mac broker through Pi loopback
   port **14223**. A successful tunnel normally prints nothing.
   `ExitOnForwardFailure` detects a failed port binding; it does not check whether
   the Mac broker behind the tunnel is running.

2. **Mac, another terminal:** from its copy of `camera-stream`, start the receiver:

   ```sh
   uv run camera.py receive --run simtest01 --mode js-file --seconds 600 \
     --size 640x480 --fps 30 --record results/simtest01.mp4 \
     --output results/simtest01.json
   ```

   Wait for the JSON `ready` message. Open <http://127.0.0.1:8765>.
   Use a new run name/output for later tests; recordings are never overwritten.

3. **Pi:** check the tunnel, JetStream, and matching receiver before capturing:

   ```sh
   cd ~/argos-pi/camera-stream
   uv run camera.py publish --run simtest01 --mode js-file --check
   uv run camera.py publish --run simtest01 --mode js-file \
     --seconds 10 --size 640x480 --fps 30
   ```

4. **Mac:** press Ctrl+C in the receiver terminal to finalize the MP4, or wait
   for its duration to end. Keep the tunnel open until publishing finishes.

Publish defaults to `nats://127.0.0.1:14223`; receive defaults to
`nats://127.0.0.1:4222`. Override with `--url nats://HOST:PORT` when needed.
The two processes must use the same `--run` and `--mode`. Modes are `core`,
`js-memory`, and `js-file`. Only one SSH tunnel may bind port 14223 at a time.
Camera defaults remain `--size 1280x720 --fps 30`.

## Connection diagnostics

- **Connection refused on Pi port 14223:** no SSH listener is available. Start
  the tunnel on the Mac and keep it open.
- **Timeout / unexpected EOF through the tunnel:** check that the Mac NATS
  broker is running on port 4222; also inspect the SSH terminal for errors.
- **JetStream unavailable:** check the Mac broker/account configuration, or use
  `--mode core` on both ends.
- **Receiver did not answer:** start the Mac receiver first and use the same
  run name. A publisher cannot calibrate its clock without that receiver.

`--check` never opens the webcam or creates a recording. On the receiver it
checks only NATS/JetStream; on the publisher it also requests a clock reply from
its receiver. Initial connections have a five-second overall deadline and exit
nonzero with a short error. The app does not retry indefinitely.

## What the measurements mean

- **Estimated frame-ready → Mac:** begins after a complete JPEG is read from
  FFmpeg on the Pi; ends in the Mac NATS subscriber callback. Includes sender
  queueing, SSH/network/broker transport and, for JetStream, consumer delivery.
- **Clock estimate:** 20 request/reply probes; use the smallest RTT to estimate
  the offset between monotonic clocks. The displayed uncertainty is half that
  RTT at calibration, assuming stable clocks. Asymmetry and later drift limit
  accuracy; this is not precision hardware synchronization.
- **Echo RTT:** frame-ready timestamp echoed from the Mac callback back to the
  Pi, measured entirely on the Pi clock. No clock synchronization needed.
- **Publish ack/flush:** JetStream publish acknowledgment vs Core NATS flush
  round trip. Neither proves that an image was displayed.
- **Receive FPS:** rolling last-60-message rate; average receive FPS covers the
  complete receiving interval when available. Camera startup is excluded.
- **Full camera-to-screen latency is not measured.** Sensor exposure, camera/USB
  and FFmpeg buffering, JPEG decoding, HTTP polling (33 ms plus request/decode
  time), and screen refresh add latency. For an optical check, point the webcam
  at a millisecond timer on the Mac and compare it with the delayed timer image.

Both publishing modes await one response per frame (flush for Core, storage ack
for JetStream). The capture task continues draining the webcam with a one-frame
queue; it drops older captured frames if publishing falls behind. This bounds
application queueing, but throughput can be limited by a network round trip.
Results characterize this prototype, not maximum NATS/JetStream performance.

## Bounded storage and lifecycle

Each run has a random subject `argos.camera.test.<run>.frame`; Core test subjects
have no stream. JetStream runs create their own `CAM_TEST_<run>` stream with a
2-second / 60-message / 32 MiB retention cap, 1 MiB message limit and one replica.
The Mac receives through an ephemeral push consumer starting with new messages,
with acknowledgments disabled to avoid retries of stale video. This deliberately
does not provide guaranteed viewer delivery. The browser shares a single latest
JPEG; frames estimated older than 250 ms are not displayed.

Normal shutdown deletes the test stream, including its stored video. An abrupt
kill may leave an empty test stream; message expiry still applies while the
broker runs. File storage is not secure erasure and its acknowledgment does not
promise an fsync for every message. JSON measurement reports remain in `results/`.
Video recording is optional with `receive --record`, described below.

## Save received webcam video as MP4

Use `receive --record results/RUN.mp4` as in the commands above. The file is
saved on the machine running the receiver. The live webcam on the Pi supplies
frames through NATS; no synthetic video is used.

The MP4 is finalized when the receiver finishes or receives Ctrl+C/SIGTERM.
Existing recordings are never overwritten; the final `.mp4` name appears only
after FFmpeg exits successfully. Failed/interrupted encoding can leave a
`.partial.mp4`. No received frames is an error, not a successful recording.
Check the result on the Mac:

```sh
ffprobe -v error -count_frames -show_streams -show_format -of json results/simtest01.mp4
```

Recording includes received JPEGs even when too old for the live viewer. It
encodes H.264 with no audio and uses receiver/encoder arrival timing, not camera
exposure timestamps. A 60-frame queue bounds memory; if encoding falls behind,
additional frames are dropped and `recording.dropped_frames` reports the count.
NATS/publisher drops are still possible and are separate from recorder drops.
`recording.finalized` confirms a completed MP4. This is not a lossless archive
of every camera exposure or synchronization with GPS fixture timestamps.

Local encoder tests (no NATS broker or camera required):

```sh
uv run python -m unittest discover -v
```

The SSH reverse tunnel keeps the existing broker bound to Mac localhost.
No LAN listener, broker authentication change or GPS stream change is needed.
This path includes SSH encryption and the SSH route to `pi0805`, so it is not a
benchmark of a direct production network path. Dependencies are isolated in
`.venv` on both machines. This is a manually run test, with no restart/reconnect
supervision; a connection failure ends it.

## Direction after the experiment

JetStream is usable for individual JPEG frames and short replay experiments.
For a continuous low-latency Mac/iPhone video product, investigate the webcam's
native H.264 output over WebRTC, while retaining NATS/JetStream for commands,
telemetry and recording metadata. MJPEG consumes much more bandwidth than
inter-frame video compression; this scene used roughly 140–150 KB per JPEG.
No iPhone integration is included in this prototype.

References: [NATS JetStream](https://docs.nats.io/concepts/jetstream),
[Core publish/subscribe](https://docs.nats.io/concepts/pub-sub-basics),
[WebRTC](https://webrtc.org/).
