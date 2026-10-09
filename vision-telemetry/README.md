# Webcam counts from nano08 to pi0805

USB webcam → YOLOv8n TensorRT FP16 (320×320) → JSON → nanopb C encoder →
HTTP binary POST over Tailscale → nanopb C decoder → SQLite and latest JSON.

This implementation reuses the Nano's existing pinned JetPack 4 container and
TensorRT engine. It does not replace the older Darknet starter in the parent
directory. Only counts and metadata leave the Nano; camera images are not stored
or transmitted by this service.

## Count meanings

- `humans`: people currently visible (COCO class 0).
- `bikes`: bicycles (class 1) plus motorcycles (class 3).
- `cars`: cars (class 2); buses and trucks are excluded.
- `bicycles` and `motorcycles` are also retained separately for diagnostics.

These are per-frame estimates, **not unique visitors or cumulative traffic**.
Default confidence threshold: 0.35. Detection processes the latest available
camera frame; reports are sent approximately twice a second. `processing_fps`
measures the capture/inference loop since startup, excluding model warmup.
`inference_ms` is the detector's inference-only measurement. A missing camera
causes a service restart rather than false zero-count reports.

## Locations and operation

Nano: `/home/nano08/workspace08/vision/argos-telemetry`

```sh
sudo systemctl status argos-vision
sudo journalctl -u argos-vision -n 30 --no-pager
sudo systemctl restart argos-vision
sudo systemctl stop argos-vision
cat /home/nano08/workspace08/vision/argos-telemetry/state/latest.json
```

Pi: `/home/pi/argos-pi/vision-telemetry`

```sh
systemctl --user status argos-vision-receiver
systemctl --user restart argos-vision-receiver
curl -s http://100.64.10.1:8767/health
curl -s http://100.64.10.1:8767/latest
```

`/latest` includes `counts`, `age_seconds`, and `stale` (older than five seconds
or implausibly ahead of the receiver clock). It returns `counts: null` until a
real webcam report arrives. Validation images never replace live readings.
The receiver binds exclusively to Pi's Tailscale address and accepts POSTs only
from Nano's Tailscale address `100.64.10.6`, with source ID `nano08`. Tailnet
encryption protects HTTP in transit. Tailnet peers that can reach port 8767 can
read the health/latest endpoints. IPs are configurable in receiver arguments;
the sender URL is configurable via `--url`.

Both services are configured to start at boot. Pi uses its existing user-service
linger setting. The Nano service retries every ten seconds if its camera or
container is unavailable; Pi retries every five seconds until it can bind its
Tailscale address. Keep the Nano's Ethernet connected.

## Transport and storage

`POST /v1/counts`, `Content-Type: application/x-protobuf`, body = one raw
`argos.Counts` protobuf message. No JSON/base64 or delimited framing on the wire.
The detector first constructs JSON, then `codec.py` validates and maps it through
ctypes to the actual nanopb C encoder. The Pi uses nanopb to decode it.
The generated schema supports at most 237 wire bytes per message.

Pi acknowledges only after committing to `data/counts.sqlite3`. The key
`(source_id, session_id, sequence)` makes retries idempotent. Each process run has
a new UUID session. JSON and original binary payload are retained for 24 hours;
expired rows are pruned once per minute while receiving data. SQLite reuses freed
pages, so its file does not immediately shrink when rows expire.

The sender keeps a **single newest report** during an outage. It retries network
errors without blocking detection and replaces unsent older reports. This is
real-time state telemetry, not a lossless archive of every frame. A report over
60 seconds old is rejected. Both devices should keep their system clocks synced.

## Build and verify

The nanopb 0.4.9.2 runtime and license are vendored from the existing Pi GPS
project. Generated C files are included, so deployment needs only a C compiler.
No new runtime Python packages are needed beyond the existing YOLO container.

```sh
sh build.sh
python -m unittest discover -s tests -v
```

Use `uv venv --system-site-packages --python /usr/bin/python3 .venv` inside the
existing Nano container to preserve NVIDIA dependencies. On Pi, use
`uv venv --python /usr/bin/python3 .venv`. Do not copy `.venv` or `build` between
machines: compile on each target. The launcher uses `uv run` with the Nano's
container environment.

To regenerate the schema on Pi using its existing generator environment:

```sh
cd /home/pi/argos-pi/vision-telemetry/proto
/home/pi/argos-pi/gps-sensor-c/build/nanopb-tools/venv/bin/python \
  /home/pi/argos-pi/gps-sensor-c/build/nanopb-tools/source/generator/nanopb_generator.py counts.proto
```

For a bounded camera test, stop the Nano service first, then run
`sudo bash run-jetson.sh --max-frames 100`. To test the detector using the existing
sample image, add `--image /models/bus.jpg`; messages are marked `validation`.

`sudo bash run-jetson.sh --validate-model` checks positive people, bicycle, and
car detections and sends them to Pi as validation messages. It also needs the
Darknet sample image at `state/validation/dog.jpg`, available from
[the upstream fixture](https://github.com/AlexeyAB/darknet/blob/master/data/dog.jpg).
Stop the live service before this check, then start it again; the Nano does not
have enough memory for two simultaneous GPU model processes.

References: [nanopb API](https://jpa.kapsi.fi/nanopb/docs/reference.html),
[Ultralytics prediction](https://docs.ultralytics.com/modes/predict/).
