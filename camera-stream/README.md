# Pi webcam: C publisher and recording adapters

The development path is now `src/main.c` + `src/localcloud.c` on `pi0805`.
The default build has **no NATS code or library dependency**. FFmpeg captures
native MJPEG from the USB webcam without re-encoding on the Pi. C parses JPEGs,
frames them, and sends them in order over a private SSH tunnel. The Mac adapter
encodes H.264 MP4 segments and uses Google Storage and Pub/Sub APIs against
LocalCloud. The adapter's TCP protocol is an Argos protocol, not a Google API.

The deployed master-recorder path uses the same framed TCP adapter over a
private Mesh/SSH connection. The master stores MP4 files and publishes recording
references to JetStream. `localcloud.c` retains its name from the LocalCloud
pilot described below. No Python runs in the Pi capture/publish path; new Pi
runtime code belongs in `src/` and must be C.

```text
Pi USB webcam → FFmpeg capture → C publisher → SSH → Mac recording adapter
                                                    ├→ LocalCloud GCS (MP4)
                                                    └→ LocalCloud Pub/Sub (clip events)
```

## Build on the Pi

```sh
cd ~/argos-pi/camera-stream
make
make test
./build/argos-camera --help
```

Requires a C11 compiler, make, and FFmpeg. The default C build needs no Python,
NATS client, Google SDK, or additional development libraries on the Pi.

`make test` runs native C loopback tests of frame encoding, fragmented replies,
and rejected handshakes/delivery acknowledgements. These tests need no webcam.

## Start from the Mac

From the Argos workspace:

```sh
docker compose -f mac-server/localcloud/compose.yaml up -d --build video-recorder
python3 camera-stream/run-localcloud.py --check
python3 camera-stream/run-localcloud.py --seconds 600 --size 640x480 --fps 30
```

Start LocalCloud first with `mac-server/localcloud/start.sh` if necessary.
The helper opens Pi loopback port 18091 to Mac loopback port 8091, runs the
compiled Pi publisher, and closes the tunnel afterward. The recorder stays up
and begins a recording when the first frame arrives. It closes the final clip
after three seconds without frames. `--check` checks the tunnel/adapter only;
it does not open the webcam, exercise FFmpeg, or validate Google API health.

Alternatively, keep the tunnel open on the Mac:

```sh
ssh -N -o ExitOnForwardFailure=yes -R 127.0.0.1:18091:127.0.0.1:8091 pi0805
```

Then run on the Pi:

```sh
./build/argos-camera --seconds 600 --size 640x480 --fps 30
```

Recordings appear in LocalCloud bucket `argos-video-pilot`. Events appear in
`argos-video-segments`; the inspection subscription is
`argos-video-segments-inspect`. Clips target five seconds plus processing/upload
latency. This is recording ingestion, not a low-latency browser video player.

The C publisher waits for a final adapter receipt before the helper closes its
tunnel. This confirms frame receipt, not cloud durability.

The Mac keeps closed clips in its persistent spool until both GCS upload and
Pub/Sub publication succeed. Retrying an event can duplicate it: consumers
should deduplicate by `event_id`. The prototype permits two input connections,
rejects oversized/malformed frames and repeated sequence numbers, uses bounded
queues, and applies spool/free-space limits. Frames can be dropped if the Mac
encoder falls behind. The C publisher exits on a transport failure; it is not
an always-on supervised service. Do not expose port 8091 publicly: authentication
and encryption come from the SSH tunnel, and Docker binds it only to localhost.

## Explicit legacy NATS builds

C uses real preprocessor guards:

```c
#ifdef ARGOS_ENABLE_LEGACY_NATS
/* optional Core NATS publisher */
#endif
```

Build the separate legacy-capable binary on this Pi:

```sh
make ENABLE_LEGACY_NATS=1 \
  NATS_CFLAGS='-I/home/pi/.local/share/argos-stream-test/nats.c/src' \
  NATS_LIBS='/home/pi/.local/share/argos-stream-test/nats-build/lib/libnats_static.a -lpthread'
```

`build/argos-camera-with-nats` still defaults to LocalCloud. Select
`--transport nats --nats-url nats://127.0.0.1:14223` explicitly to use Core NATS.
A matching legacy Python receiver must already be running with the same
`--run` and `--mode core`, because the C legacy publisher requests its clock.
The native C legacy adapter supports Core NATS; the original Python experiment
continues to cover JetStream modes.

The original Python implementation is preserved in `camera_nats.py`.
`camera.py` is a compatibility entry point. Both require
`ARGOS_ENABLE_LEGACY_NATS=1`. The Python NATS package is an optional extra:

```sh
uv sync --locked --extra legacy-nats
ARGOS_ENABLE_LEGACY_NATS=1 uv run --extra legacy-nats camera.py receive \
  --run legacytest --mode core --seconds 60
```

See [README-nats.md](README-nats.md) for the preserved experiment and tests.
Mac `run.py` also requires that flag; use `run-localcloud.py` for new work.
The Mac recorder's legacy adapter requires the explicit
`mac-server/localcloud/compose.legacy-nats.yaml` override. Default compose does
not join the NATS network. This change does not alter the separate GPS NATS stack.

## Load distribution

Multiple consumers of one Pub/Sub subscription can share clip-processing work.
Different subscriptions receive independent copies. Keep each camera recording
on one adapter; distribute completed clip jobs after upload. There is currently
one Mac recorder, not a load-balanced recorder cluster. LocalCloud does not
promise Google Cloud's full HTTP load-balancing/autoscaling behavior; its Cloud
Run emulator documents local container request tests and limits on traffic
splitting. Add explicit routing/workers when a pilot needs those behaviors.
