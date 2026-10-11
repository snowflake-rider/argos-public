# Pi camera ingress and JetStream recording events

The Pi uses `src/main.c` and `src/tcp_ingest.c`. FFmpeg captures native MJPEG
without re-encoding; C frames and sends JPEGs to the Mac recording adapter over
SSH on Tailscale. The adapter stores MP4 files and publishes recording references
to NATS JetStream. Raw video frames do not pass through the broker.

```text
Pi webcam -> FFmpeg -> C TCP ingress -> SSH over Tailscale -> Mac recorder
                                                           |-> MP4 files
                                                           |-> JetStream events
```

JetStream is the only supported messaging backend. The Pi client has no Google
SDK, broker library, or Python runtime dependency. The old camera experiments,
alternate transports, and their optional build flags are retired. Camera
streaming remains outside the sensor-only release package.

## Build and test

On the Pi, with a C11 compiler, make, and FFmpeg:

```sh
cd ~/argos-pi/camera-stream
make
make test
./build/argos-camera --help
```

Tests check exact frame bytes, fragmented acknowledgements, rejected handshake,
incomplete delivery acknowledgement, invalid ports, and rejected retired CLI
options. They use loopback, need no webcam, and do not publish to a live broker.
`--transport tcp` remains accepted for existing callers; there is no alternative
camera transport.

## Existing Mac recorder

The master recorder must be configured with `STORAGE_BACKEND=filesystem`,
`EVENT_TRANSPORT=jetstream`, private NATS credentials, and persistent recording
and spool volumes. In the current deployment it is
`argos-recording-video-recorder-1`, publishing through the existing NATS broker.
Do not delete or rename its volumes to clean up old naming: the spool contains
state preserved from the previous deployment. The master source was absent
from this workspace during cleanup; existing containers were not rebuilt.

The Mac tunnel described in [TAILSCALE.md](../docs/TAILSCALE.md) exposes Pi
loopback 18091 to Mac loopback 8091. Keep both listeners private. This custom
TCP ingress protocol is not an additional messaging backend. With the Mac
adapter and tunnel running:

```sh
./build/argos-camera --check
./build/argos-camera --seconds 600 --size 640x480 --fps 30
```

`--check` only validates the ingress handshake and receipt. It does not capture
video or verify MP4 storage and JetStream durability. The receiver's final
receipt confirms all frames arrived; it is not a broker acknowledgement.
Confirm newly stored clips and JetStream events separately after a real capture.

The Mac owns MP4 encoding and event retries. Consumers must deduplicate event
IDs because retrying a publication can duplicate delivery. The Pi exits on a
transport failure and is not an always-on supervised camera service.
